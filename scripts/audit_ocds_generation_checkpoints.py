"""Inspect local OCDS generation lifecycle checkpoints without cloud writes.

Audits immutable local snapshot, historical readback receipt, and offline
selection proposal. Does not assume a historical proof implies current cloud
availability. Missing or invalid steps stop progress; no automated retry.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.plan_ocds_incremental_warehouse import sha
from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.record_ocds_versioned_generation import validate_receipt
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot
from scripts.propose_ocds_generation_selection import FORMAT as PROPOSAL_FORMAT


def audit(snapshot: Path, receipt_dir: Path, proposal_dir: Path):
    manifest, rows, _ = load_snapshot(snapshot)
    plan = plan_generation(snapshot)
    checkpoints = [
        {"stage": "local_snapshot", "status": "VALIDATED",
         "manifest_sha256": plan["source_manifest_sha256"],
         "processes": manifest["process_count"],
         "total_rows": sum(len(rows[t]) for t in TABLES)}
    ]
    result = {
        "status": "OCDS_GENERATION_LOCAL_CHECKPOINT_AUDIT",
        "generation": plan["generation"],
        "target_dataset": plan["proposed_dataset"],
        "checkpoints": checkpoints,
        "cloud_changes": False,
        "live_selection_changed": False,
        "reporting_publication_authorized": False,
    }
    receipt_path = receipt_dir / "receipt.json"
    if not receipt_path.is_file():
        checkpoints.append({"stage": "historical_cloud_verification_receipt",
                            "status": "MISSING"})
        result["next_action"] = "Run fresh read-only verification, then record a new local receipt"
        return result
    receipt, receipt_hash = validate_receipt(receipt_dir, snapshot)
    checkpoints.append({"stage": "historical_cloud_verification_receipt",
                        "status": "VALIDATED",
                        "receipt_sha256": receipt_hash,
                        "readback_job_id": receipt["readback_job_id"],
                        "verified_at_utc": receipt["verified_at_utc"]})
    proposal_path = proposal_dir / "proposal.json"
    if not proposal_path.is_file():
        checkpoints.append({"stage": "offline_selection_proposal",
                            "status": "MISSING"})
        result["next_action"] = "Prepare and review offline selection proposal"
        return result
    proposed_bytes = proposal_path.read_bytes()
    proposed = json.loads(proposed_bytes)
    if (proposed.get("format") != PROPOSAL_FORMAT
            or proposed.get("status") != "OFFLINE_GENERATION_SELECTION_PROPOSAL"
            or proposed.get("generation") != plan["generation"]
            or proposed.get("snapshot_manifest_sha256") != plan["source_manifest_sha256"]
            or proposed.get("verification_receipt_sha256") != receipt_hash
            or proposed.get("verification_job_id") != receipt["readback_job_id"]
            or proposed.get("verified_at_utc") != receipt["verified_at_utc"]
            or proposed.get("parent_manifest_sha256") != manifest["parent_manifest_sha256"]
            or proposed.get("target_dataset") != plan["proposed_dataset"]
            or proposed.get("table_targets") != plan["table_targets"]
            or proposed.get("process_count") != manifest["process_count"]
            or proposed.get("table_row_counts") != manifest["table_row_counts"]
            or proposed.get("cloud_changes") is not False
            or proposed.get("live_selection_changed") is not False
            or proposed.get("reporting_publication_authorized") is not False):
        raise ValueError("Offline selection proposal lineage or scope drift")
    if manifest["parent_manifest_sha256"] is None:
        if (proposed.get("previous_generation") is not None
                or proposed.get("previous_snapshot_manifest_sha256") is not None
                or proposed.get("previous_receipt_sha256") is not None):
            raise ValueError("Root proposal falsely claims predecessor")
    else:
        if proposed.get("previous_snapshot_manifest_sha256") != manifest["parent_manifest_sha256"]:
            raise ValueError("Nonroot proposal predecessor mismatch")
        if not proposed.get("previous_generation") or not proposed.get("previous_receipt_sha256"):
            raise ValueError("Incomplete predecessor evidence")
    checkpoints.append({"stage": "offline_selection_proposal", "status": "VALIDATED",
                        "proposal_sha256": sha(proposed_bytes)})
    result["next_action"] = (
        "Prepare recovery-aware orchestration plan; perform fresh cloud verification "
        "before any separately approved live publication")
    result["historical_generation_proven"] = True
    result["currently_live_or_published"] = False
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", required=True, type=Path)
    parser.add_argument("--receipt-dir", required=True, type=Path)
    parser.add_argument("--proposal-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.snapshot_dir, args.receipt_dir, args.proposal_dir), indent=2))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, "Checkpoint audit stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
