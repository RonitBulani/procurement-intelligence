"""Review an eligible versioned generation for future publication.

This NEVER selects or changes a live BigQuery/dbt/Power BI version.
Validates the immutable local verification receipt against its snapshot and
prints a no-write review artifact. A live publication mechanism needs a
separate audited implementation, expiry checks and explicit authorization.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.record_ocds_versioned_generation import validate_receipt
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot


def review(snapshot: Path, receipt_folder: Path):
    plan = plan_generation(snapshot)
    manifest, _rows, _spec = load_snapshot(snapshot)
    receipt, receipt_sha256 = validate_receipt(receipt_folder, snapshot)
    return {
        "status": "VERSIONED_GENERATION_ELIGIBILITY_OFFLINE_REVIEW",
        "generation": plan["generation"],
        "snapshot_manifest_sha256": plan["source_manifest_sha256"],
        "receipt_sha256": receipt_sha256,
        "historical_readback_job_id": receipt["readback_job_id"],
        "historical_verified_at_utc": receipt["verified_at_utc"],
        "target_dataset": plan["proposed_dataset"],
        "table_targets": plan["table_targets"],
        "process_count": manifest["process_count"],
        "table_row_counts": manifest["table_row_counts"],
        "live_selection_changed": False,
        "cloud_changes": False,
        "reporting_publication_authorized": False,
        "remaining_publication_gates": [
            "Revalidate current BigQuery generation content and 60-day availability",
            "Design atomic consumer selection and rollback semantics before any live switch",
            "Verify downstream model compatibility and publish only with explicit authorization",
            "Preserve durable local snapshot and point-in-time evidence",
        ],
        "note": "Historical evidence establishes eligibility for consideration, not current liveness.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", required=True, type=Path)
    parser.add_argument("--receipt-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.snapshot_dir, args.receipt_dir), indent=2))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, "Generation eligibility review failed: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
