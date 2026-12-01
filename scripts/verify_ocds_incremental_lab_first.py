"""Read-only, exact-content check of the first OCDS incremental lab batch load.

Uses a bounded SELECT across all eight isolated lab tables; never loads,
rewrites, deletes, or approves the earlier 2025/OCDS reporting datasets.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import (
    PROJECT, LAB, LOCATION, actual_fields, expected_fields, inspect_metadata,
)
from scripts.plan_ocds_incremental_warehouse import sha
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.stage_ocds_incremental_delta import read_payloads
from scripts.promote_ocds_incremental_first import readback_lab
from scripts.verify_ocds_incremental_stage import MAX_BILLED_BYTES


def check_lab_inventory(client, spec, rows):
    if client.project != PROJECT:
        raise ValueError("Unexpected BigQuery project")
    metadata = inspect_metadata(client, spec)
    if metadata["status"] != "INCREMENTAL_LAB_METADATA_READY":
        raise ValueError("Lab or staging schema metadata does not match")
    ds = client.get_dataset(LAB)
    if (ds.project != PROJECT or ds.dataset_id != LAB.split(".")[1]
            or ds.location.lower() != LOCATION):
        raise ValueError("Unexpected lab dataset")
    inventory = list(client.list_tables(ds))
    if len(inventory) != len(TABLES) or {table.table_id for table in inventory} != set(TABLES):
        raise ValueError("Unexpected lab table inventory")
    for name in TABLES:
        table = client.get_table(LAB + "." + name)
        if (table.project != PROJECT or table.dataset_id != ds.dataset_id
                or table.table_id != name or table.table_type != "TABLE"
                or actual_fields(table) != expected_fields(spec, name)):
            raise ValueError("Lab table identity/schema drift: " + name)
        if table.num_rows != len(rows[name]) or getattr(table, "streaming_buffer", None) is not None:
            raise ValueError("Lab row count/streaming state mismatch: " + name)


def run(candidate: Path, *, check=False, client=None, bigquery=None):
    manifest, rows, spec, _ = read_payloads(candidate)
    initial = {
        "status": "FIRST_LAB_CONTENT_VERIFICATION_OFFLINE_PLAN",
        "ocid": manifest["ocid"],
        "target": LAB,
        "manifest_sha256": sha((candidate / "manifest.json").read_bytes()),
        "expected_rows": {t: len(rows[t]) for t in TABLES},
        "max_bytes_billed": MAX_BILLED_BYTES,
        "cloud_changes": False,
        "reporting_publication_authorized": False,
    }
    if not check:
        return initial
    if client is None or bigquery is None:
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    check_lab_inventory(client, spec, rows)
    job_id, report = readback_lab(client, bigquery, rows, spec)
    check_lab_inventory(client, spec, rows)
    return {
        **initial,
        "status": "FIRST_LAB_BATCH_CONTENT_VERIFIED",
        "job_id": job_id,
        "total_rows": sum(len(values) for values in rows.values()),
        "tables": report,
        "cloud_queries": 1,
        "note": "Read-only pilot lab verification; no general incremental publication authorized.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    parser.add_argument("--check", action="store_true",
                        help="One bounded, read-only lab content comparison")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.candidate_dir, check=args.check), indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError, TimeoutError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Read-only lab verification stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
