"""Unified fail-closed controller for the versioned OCDS generation lifecycle.

Offline by default. --check performs read-only BigQuery checks ONLY when a
complete local receipt and proposal already exist or a journal exists.
Never creates/loads tables, retries jobs, writes receipts, selects an active
generation, modifies billing, or publishes reports.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.audit_ocds_generation_checkpoints import audit as audit_local
from scripts.inspect_ocds_versioned_cloud_jobs import inspect_cloud
from scripts.ocds_versioned_load_journal import inspect as inspect_local_journal
from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot
from scripts.verify_ocds_versioned_generation import run as verify_content


def run(snapshot: Path, receipt_dir: Path, proposal_dir: Path, journal_dir: Path,
        *, check=False, client=None, bigquery=None):
    plan = plan_generation(snapshot)
    _, rows, _ = load_snapshot(snapshot)
    counts = {name: len(rows[name]) for name in TABLES}
    audit = audit_local(snapshot, receipt_dir, proposal_dir)
    checks = audit["checkpoints"]
    full_local = (len(checks) == 3
                  and all(item["status"] == "VALIDATED" for item in checks))
    base = {
        "status": "OCDS_VERSIONED_LIFECYCLE_OFFLINE_AUDIT",
        "generation": plan["generation"],
        "source_manifest_sha256": plan["source_manifest_sha256"],
        "target_dataset": plan["proposed_dataset"],
        "expected_rows": counts,
        "local_checkpoints": checks,
        "journal_present": journal_dir.exists(),
        "cloud_changes": False,
        "automatic_retry_authorized": False,
        "live_selection_changed": False,
        "reporting_publication_authorized": False,
    }
    if journal_dir.exists():
        local = inspect_local_journal(
            journal_dir, generation=plan["generation"],
            source_manifest_sha256=plan["source_manifest_sha256"],
            table_targets=plan["table_targets"], expected_rows=counts)
        base["journal_states"] = local["states"]
        if local["manual_review_required"]:
            if not check:
                return {**base, "status": "OCDS_VERSIONED_LIFECYCLE_MANUAL_RECOVERY_REQUIRED",
                        "next_action": "Inspect uncertain cloud job outcomes; no automatic retry"}
            recovery = inspect_cloud(snapshot, journal_dir, check=True, client=client)
            return {**base, "status": "OCDS_VERSIONED_LIFECYCLE_MANUAL_RECOVERY_REQUIRED",
                    "recovery": recovery,
                    "next_action": "Review uncertain jobs and cloud inventory; no automatic retry"}
    else:
        base["journal_status"] = "ABSENT_OR_LEGACY"
    if not check:
        return {**base,
                "next_action": (audit["next_action"] if full_local
                                else "Review incomplete local checkpoints and cloud state; no automatic writes")}
    if not full_local:
        if not journal_dir.exists():
            return {**base, "status": "OCDS_VERSIONED_LIFECYCLE_INCOMPLETE",
                    "next_action": "No complete receipt/proposal; inspect cloud inventory before any upload"}
        recovery = inspect_cloud(snapshot, journal_dir, check=True, client=client)
        return {**base, "status": "OCDS_VERSIONED_LIFECYCLE_RECOVERY_METADATA_CHECKED",
                "recovery": recovery, "next_action": recovery["next_action"]}
    # Current data is re-read before we can claim it still matches the
    # historically receipted version; history alone proves no current liveness.
    if sum(counts.values()) > 100:
        return {**base, "status": "OCDS_VERSIONED_LIFECYCLE_SCALABLE_VERIFIER_REQUIRED",
                "next_action": "Implement and validate scalable readback for >100 rows"}
    verified = verify_content(snapshot, check=True, client=client, bigquery=bigquery)
    if verified["status"] != "VERSIONED_GENERATION_FULL_CONTENT_VERIFIED":
        raise ValueError("Cloud content re-verification did not pass")
    return {**base, "status": "OCDS_VERSIONED_LIFECYCLE_READ_ONLY_READY_FOR_REVIEW",
            "fresh_readback_job_id": verified["readback_job_id"],
            "fresh_verified_rows": verified["total_rows"],
            "currently_live_or_published": False,
            "next_action": "Separate approval and safety design needed for any consumer publication"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", required=True, type=Path)
    parser.add_argument("--receipt-dir", required=True, type=Path)
    parser.add_argument("--proposal-dir", required=True, type=Path)
    parser.add_argument("--journal-dir", required=True, type=Path)
    parser.add_argument("--check", action="store_true", help="Allow read-only cloud inspection")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.snapshot_dir, args.receipt_dir, args.proposal_dir,
                             args.journal_dir, check=args.check), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError, TimeoutError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Unified versioned lifecycle audit stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
