"""Independently verify every row in an isolated BigQuery OCDS generation.

Offline plan by default. --check performs metadata reads and ONE bounded
read-only SELECT over the eight tables of the exact snapshot generation.
The current proof-of-concept limit is 100 total rows; larger generations
must use paged/hash verification designed and tested separately.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION
from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.provision_ocds_versioned_tables import inventory
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot
from scripts.verify_ocds_incremental_stage import (
    MAX_BILLED_BYTES, MAX_ROWS, compare_readback,
)

JOB_TIMEOUT_MS = 120_000
CLIENT_TIMEOUT_SECONDS = 150


def check_generation_metadata(client, plan, rows, spec):
    if client.project != PROJECT:
        raise ValueError("Wrong BigQuery project")
    observed = inventory(client, plan, spec)
    if (observed["missing_generation_tables"]
            or len(observed["existing_generation_tables"]) != len(TABLES)):
        raise ValueError("Incomplete versioned generation")
    for name in TABLES:
        table = client.get_table(plan["table_targets"][name])
        if (table.num_rows != len(rows[name])
                or getattr(table, "streaming_buffer", None) is not None):
            raise ValueError("Generation row count or streaming mismatch: " + name)


def sql_for_generation(plan):
    return "\nUNION ALL\n".join(
        "SELECT '" + name + "' AS source_table, TO_JSON_STRING(t) AS payload "
        "FROM `" + plan["table_targets"][name] + "` AS t"
        for name in TABLES
    )


def run(snapshot: Path, *, check=False, client=None, bigquery=None):
    plan = plan_generation(snapshot)
    _, rows, spec = load_snapshot(snapshot)
    count = sum(len(rows[name]) for name in TABLES)
    base = {
        "status": "VERSIONED_GENERATION_CONTENT_OFFLINE_PLAN",
        "generation": plan["generation"],
        "target": plan["proposed_dataset"],
        "source_manifest_sha256": plan["source_manifest_sha256"],
        "expected_rows": {name: len(rows[name]) for name in TABLES},
        "max_rows": MAX_ROWS,
        "max_bytes_billed": MAX_BILLED_BYTES,
        "cloud_changes": False,
        "reporting_publication_authorized": False,
    }
    if count > MAX_ROWS:
        raise ValueError("Snapshot exceeds bounded readback row limit")
    if not check:
        return base
    if client is None or bigquery is None:
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    check_generation_metadata(client, plan, rows, spec)
    config = bigquery.QueryJobConfig(
        use_legacy_sql=False,
        use_query_cache=False,
        maximum_bytes_billed=MAX_BILLED_BYTES,
        job_timeout_ms=JOB_TIMEOUT_MS,
    )
    job = client.query(sql_for_generation(plan), job_config=config, location=LOCATION)
    if (job.project != PROJECT or job.location.lower() != LOCATION):
        raise ValueError("Readback job project/location mismatch")
    results = job.result(timeout=CLIENT_TIMEOUT_SECONDS, max_results=MAX_ROWS)
    if (job.error_result or job.errors or results.total_rows != count):
        raise ValueError("Versioned readback job or result count mismatch")
    records = list(results)
    if len(records) != count:
        raise ValueError("Versioned readback was truncated")
    report = compare_readback(records, rows, spec)
    check_generation_metadata(client, plan, rows, spec)
    return {
        **base,
        "status": "VERSIONED_GENERATION_FULL_CONTENT_VERIFIED",
        "readback_job_id": job.job_id,
        "total_rows": count,
        "tables": report,
        "cloud_queries": 1,
        "note": "Generation content verified only; no reporting publication authorized.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", required=True, type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.snapshot_dir, check=args.check), indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError, TimeoutError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Read-only versioned generation verification stopped: "
                    + str(exc) + chr(10))


if __name__ == "__main__":
    main()
