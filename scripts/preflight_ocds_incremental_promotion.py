"""Read-only first-promotion preflight for the isolated OCDS lab.

Offline by default. --check verifies the staged content with one bounded
read-only BigQuery query, then checks the eight lab tables remain empty.
This script never runs a transaction or any BigQuery write.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import (
    PROJECT, LAB, STAGE, LOCATION, actual_fields, expected_fields, inspect_metadata,
)
from scripts.plan_ocds_incremental_warehouse import generate_plan, load_candidate
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.verify_ocds_incremental_stage import run as verify_stage


def inspect_empty_lab(client, spec):
    if client.project != PROJECT:
        raise ValueError("Unexpected cloud project")
    if inspect_metadata(client, spec)["status"] != "INCREMENTAL_LAB_METADATA_READY":
        raise ValueError("Lab or stage schema not ready")
    dataset = client.get_dataset(LAB)
    if (dataset.project != PROJECT or dataset.dataset_id != LAB.split(".")[1]
            or dataset.location.lower() != LOCATION):
        raise ValueError("Wrong lab dataset identity or location")
    inventory = list(client.list_tables(dataset))
    if len(inventory) != len(TABLES) or {x.table_id for x in inventory} != set(TABLES):
        raise ValueError("Unexpected lab objects in inventory")
    for name in TABLES:
        obj = client.get_table(LAB + "." + name)
        if (obj.project != PROJECT or obj.dataset_id != dataset.dataset_id
                or obj.table_id != name or obj.table_type != "TABLE"
                or actual_fields(obj) != expected_fields(spec, name)):
            raise ValueError("Lab destination schema/identity mismatch: " + name)
        if obj.num_rows != 0 or getattr(obj, "streaming_buffer", None) is not None:
            raise ValueError("Lab destination not empty; first promotion prohibited: " + name)


def run(candidate: Path, *, check=False, client=None, bigquery=None):
    plan = generate_plan(candidate, LAB, STAGE)
    _manifest, _rows, spec = load_candidate(candidate)
    result = {
        "status": "INCREMENTAL_LAB_FIRST_PROMOTION_OFFLINE_PLAN",
        "ocid": plan["ocid"],
        "source_manifest_sha256": plan["source_manifest_sha256"],
        "staging_dataset": STAGE,
        "target_dataset": LAB,
        "expected_rows": plan["table_row_counts"],
        "transaction_tables": list(TABLES),
        "cloud_changes": False, "promotion_authorized": False,
    }
    if not check:
        return result
    if client is None or bigquery is None:
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    inspect_empty_lab(client, spec)
    stage_check = verify_stage(candidate, check=True, client=client, bigquery=bigquery)
    if stage_check["status"] != "INCREMENTAL_STAGE_CONTENT_VERIFIED":
        raise ValueError("Staging readback failed; promotion prohibited")
    inspect_empty_lab(client, spec)
    return {
        **result, "status": "INCREMENTAL_LAB_FIRST_PROMOTION_READ_ONLY_PREFLIGHT_PASS",
        "stage_verification_job_id": stage_check["job_id"],
        "stage_rows_verified": stage_check["total_rows"],
        "lab_tables_verified_empty": len(TABLES),
        "cloud_queries": 1,
        "note": "Only first promotion is covered; no transaction executed or authorized.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    parser.add_argument("--check", action="store_true",
                        help="Read-only, bounded initial lab-promotion preflight")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.candidate_dir, check=args.check), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError,
            json.JSONDecodeError, TimeoutError) as exc:
        parser.exit(1, "Incremental lab promotion preflight stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
