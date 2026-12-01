"""Stage verified single-OCID OCDS rows into an empty, isolated BigQuery dataset.

Offline by default. --check reads metadata only. --execute requires a new,
exact confirmation token and disabled billing. Never modifies the lab target,
original OCDS sandbox, 2025 data, dbt, dashboards, or billing configuration.
A partial upload requires review rather than a blind retry.
"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import (
    PROJECT, LOCATION, LAB, STAGE, actual_fields, expected_fields, inspect_metadata,
)
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.plan_ocds_incremental_warehouse import load_candidate, sha
from scripts.prepare_ocds_analytical_rows import TABLES

CONFIRM = "LOAD_VERIFIED_INCREMENTAL_STAGE_ONLY"


def read_payloads(candidate: Path):
    manifest, rows, spec = load_candidate(candidate)
    payloads = {}
    for table in TABLES:
        raw = (candidate / (table + ".jsonl")).read_bytes()
        if sha(raw) != manifest["file_sha256"][table + ".jsonl"]:
            raise ValueError("Candidate NDJSON fingerprint changed: " + table)
        if len(raw.splitlines()) != len(rows[table]):
            raise ValueError("Candidate NDJSON count changed: " + table)
        payloads[table] = raw
    return manifest, rows, spec, payloads


def check_empty_stage(client, spec):
    if inspect_metadata(client, spec)["status"] != "INCREMENTAL_LAB_METADATA_READY":
        raise ValueError("Incremental staging and lab schemas not ready")
    dataset = client.get_dataset(STAGE)
    if dataset.project != PROJECT or dataset.dataset_id != STAGE.split(".")[1]:
        raise ValueError("Wrong staging dataset")
    found = list(client.list_tables(dataset))
    if len(found) != len(TABLES) or {x.table_id for x in found} != set(TABLES):
        raise ValueError("Unexpected staging inventory")
    for name in TABLES:
        table = client.get_table(STAGE + "." + name)
        if (table.project != PROJECT or table.dataset_id != dataset.dataset_id
                or table.table_id != name or table.table_type != "TABLE"
                or actual_fields(table) != expected_fields(spec, name)):
            raise ValueError("Staging identity/schema mismatch: " + name)
        if table.num_rows != 0 or getattr(table, "streaming_buffer", None) is not None:
            raise ValueError("Staging table not empty: " + name)


def run(candidate: Path, *, check=False, execute=False, confirmation=None,
        client=None, bigquery=None, billing_checker=check_billing_disabled):
    if check and execute:
        raise ValueError("Choose --check or --execute")
    if confirmation and not execute:
        raise ValueError("Confirmation requires --execute")
    manifest, rows, spec, payloads = read_payloads(candidate)
    result = {
        "status": "INCREMENTAL_STAGE_OFFLINE_PLAN",
        "ocid": manifest["ocid"],
        "target": STAGE,
        "manifest_sha256": sha((candidate / "manifest.json").read_bytes()),
        "table_row_counts": {t: len(rows[t]) for t in TABLES},
        "upload_tables": [t for t in TABLES if rows[t]],
        "empty_tables": [t for t in TABLES if not rows[t]],
        "cloud_changes": False,
        "publication_authorized": False,
    }
    if not (check or execute):
        return result
    if execute:
        if confirmation != CONFIRM:
            raise ValueError("Execution requires exact --confirm-scope " + CONFIRM)
        billing_checker(PROJECT)
    if client is None or (execute and bigquery is None):
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    check_empty_stage(client, spec)
    if check:
        return {**result, "status": "INCREMENTAL_STAGE_EMPTY_PREFLIGHT_PASS"}

    loaded = {}
    for name in TABLES:
        if not rows[name]:
            loaded[name] = {"status": "EMPTY_UNCHANGED", "rows": 0}
            continue
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
            autodetect=False,
            create_disposition=bigquery.CreateDisposition.CREATE_NEVER,
            write_disposition=bigquery.WriteDisposition.WRITE_EMPTY,
            max_bad_records=0, ignore_unknown_values=False,
        )
        raw = payloads[name]
        job = client.load_table_from_file(
            io.BytesIO(raw), STAGE + "." + name, job_config=config,
            location=LOCATION, size=len(raw), rewind=True,
        )
        job.result(timeout=60)
        if job.error_result or job.errors or job.output_rows != len(rows[name]):
            raise ValueError("Staging load job failed validation: " + name)
        table = client.get_table(STAGE + "." + name)
        if (table.num_rows != len(rows[name]) or table.project != PROJECT
                or table.dataset_id != STAGE.split(".")[1] or table.table_id != name
                or actual_fields(table) != expected_fields(spec, name)):
            raise ValueError("Staged table metadata differs from candidate: " + name)
        loaded[name] = {
            "status": "LOADED_METADATA_VERIFIED", "rows": len(rows[name]),
            "job_id": job.job_id, "source_sha256": sha(raw),
        }
    return {
        **result, "status": "INCREMENTAL_STAGE_LOADS_METADATA_VERIFIED",
        "cloud_changes": True, "loaded": loaded,
        "note": "Staging metadata checks are not independent row-content verification.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.candidate_dir, check=args.check, execute=args.execute,
                             confirmation=args.confirm_scope), indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError,
            json.JSONDecodeError, TimeoutError) as exc:
        parser.exit(1, "Incremental staging stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
