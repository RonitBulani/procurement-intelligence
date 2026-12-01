"""Build immutable, OFFLINE proposal to select a verified OCDS generation.

Never changes live reporting, a cloud table/view or an active pointer.
Requires valid snapshot/receipt pairs. Later generations must name the
current snapshot as their parent. An explicit separate rollback policy is
required for any backwards selection.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

from scripts.plan_ocds_incremental_warehouse import sha
from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.prepare_ocds_analytical_rows import stable_json
from scripts.record_ocds_versioned_generation import validate_receipt
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot

FORMAT = "OCDS_OFFLINE_GENERATION_SELECTION_PROPOSAL_V1"


def make_proposal(snapshot: Path, receipt_dir: Path, output: Path,
                  *, previous_snapshot: Path | None = None,
                  previous_receipt_dir: Path | None = None,
                  execute=False):
    if output.exists():
        raise ValueError("Refusing to overwrite an existing proposal")
    if (previous_snapshot is None) != (previous_receipt_dir is None):
        raise ValueError("Previous snapshot and receipt must be provided together")
    manifest, _, _ = load_snapshot(snapshot)
    plan = plan_generation(snapshot)
    receipt, receipt_hash = validate_receipt(receipt_dir, snapshot)
    previous_generation = None
    previous_hash = None
    previous_receipt_hash = None
    if previous_snapshot is not None:
        old_manifest, _, _ = load_snapshot(previous_snapshot)
        old_plan = plan_generation(previous_snapshot)
        old_receipt, previous_receipt_hash = validate_receipt(
            previous_receipt_dir, previous_snapshot)
        previous_generation = old_plan["generation"]
        previous_hash = old_plan["source_manifest_sha256"]
        if (previous_hash == plan["source_manifest_sha256"]
                or manifest["parent_manifest_sha256"] != previous_hash):
            raise ValueError("Selection must advance exactly one snapshot parent")
        if receipt["verified_at_utc"] < old_receipt["verified_at_utc"]:
            raise ValueError("New generation evidence is older than current evidence")
        if manifest["process_count"] < old_manifest["process_count"]:
            raise ValueError("Process-count decline requires separate review")
    elif manifest["parent_manifest_sha256"] is not None:
        raise ValueError("Cannot initialize selection from non-root generation")
    proposal = {
        "format": FORMAT,
        "status": "OFFLINE_GENERATION_SELECTION_PROPOSAL",
        "generation": plan["generation"],
        "snapshot_manifest_sha256": plan["source_manifest_sha256"],
        "verification_receipt_sha256": receipt_hash,
        "verification_job_id": receipt["readback_job_id"],
        "verified_at_utc": receipt["verified_at_utc"],
        "parent_manifest_sha256": manifest["parent_manifest_sha256"],
        "previous_generation": previous_generation,
        "previous_snapshot_manifest_sha256": previous_hash,
        "previous_receipt_sha256": previous_receipt_hash,
        "target_dataset": plan["proposed_dataset"],
        "table_targets": plan["table_targets"],
        "process_count": manifest["process_count"],
        "table_row_counts": manifest["table_row_counts"],
        "live_selection_changed": False,
        "cloud_changes": False,
        "reporting_publication_authorized": False,
        "requirements_before_actual_publication": [
            "Fresh bounded cloud readback immediately before selection",
            "Explicit user approval for exact reporting target and consumer",
            "Atomic consumer switch plus defined rollback and audit policy",
            "Verify downstream dbt and dashboard model compatibility",
            "Durable backups and retention plan for expiring sandbox tables",
        ],
    }
    if not execute:
        return {**proposal, "status": "OFFLINE_GENERATION_SELECTION_DRY_RUN",
                "output_dir": None}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-selection-", dir=output.parent) as tmp:
        stage = Path(tmp) / "proposal"
        stage.mkdir()
        with (stage / "proposal.json").open("xb") as handle:
            handle.write(stable_json(proposal))
            handle.flush()
            os.fsync(handle.fileno())
        if output.exists():
            raise ValueError("Output appeared during proposal creation")
        stage.rename(output)
    return {**proposal, "status": "OFFLINE_GENERATION_SELECTION_PROPOSAL_SAVED",
            "proposal_sha256": sha((output / "proposal.json").read_bytes()),
            "output_dir": str(output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    parser.add_argument("--receipt-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--previous-snapshot", type=Path)
    parser.add_argument("--previous-receipt", type=Path)
    parser.add_argument("--execute", action="store_true",
                        help="Save local-only, non-binding publication proposal")
    args = parser.parse_args()
    try:
        print(json.dumps(make_proposal(
            args.snapshot_dir, args.receipt_dir, args.output_dir,
            previous_snapshot=args.previous_snapshot,
            previous_receipt_dir=args.previous_receipt,
            execute=args.execute), indent=2))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, "Offline generation selection stopped: "
                    + str(exc) + chr(10))


if __name__ == "__main__":
    main()
