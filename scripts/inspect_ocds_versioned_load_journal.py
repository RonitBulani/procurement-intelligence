"""Read-only inspection of a versioned BigQuery load-job journal.

Never uses BigQuery or submits jobs. For the earlier completed pilot whose
loader predated journaling, report LEGACY_JOURNAL_ABSENT rather than pretending
that events existed or suggesting an upload retry.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.ocds_versioned_load_journal import inspect
from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot
from scripts.prepare_ocds_analytical_rows import TABLES


def run(snapshot: Path, journal: Path):
    plan = plan_generation(snapshot)
    _, rows, _ = load_snapshot(snapshot)
    result = {
        "status": "OCDS_VERSIONED_LOAD_JOURNAL_READ_ONLY_REVIEW",
        "generation": plan["generation"],
        "target_dataset": plan["proposed_dataset"],
        "journal_dir": str(journal),
        "cloud_changes": False,
        "automatic_retry_authorized": False,
        "reporting_publication_authorized": False,
    }
    if not journal.exists():
        return {**result, "journal_status": "LEGACY_JOURNAL_ABSENT",
                "note": "Earlier pilot load predated journaling. Do not rerun upload; rely on separately verified snapshot and receipt."}
    observed = inspect(journal, generation=plan["generation"],
                       source_manifest_sha256=plan["source_manifest_sha256"],
                       table_targets=plan["table_targets"],
                       expected_rows={name: len(rows[name]) for name in TABLES})
    if observed["manual_review_required"]:
        action = "Inspect cloud job ID and destination read-only; never automatically retry"
    elif all(state in ("METADATA_VERIFIED", "EMPTY_NO_JOB")
             for state in observed["states"].values()):
        action = "Run independent full-content verification; do not rerun uploads"
    else:
        action = "Inspect generation inventory and history before any future job submission"
    return {**result, "journal_status": observed["status"],
            "states": observed["states"], "job_ids": observed["job_ids"],
            "event_count": observed["event_count"],
            "manual_review_required": observed["manual_review_required"],
            "next_action": action}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", required=True, type=Path)
    parser.add_argument("--journal-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.snapshot_dir, args.journal_dir), indent=2))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, "Versioned job journal inspection failed closed: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
