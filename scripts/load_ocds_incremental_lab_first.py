"""First-only batch-load publication into the EMPTY isolated OCDS lab.

Alternative to unsupported sandbox DML. Default offline; --check is read-only.
--execute requires an NEW explicit confirmation and disabled billing.
Each nonempty source table uses CREATE_NEVER + WRITE_EMPTY in an individual
BigQuery load job. There is NO multi-table atomicity or automatic cleanup.
Do not retry after partial success or unknown job outcome.
"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LAB, LOCATION, actual_fields, expected_fields
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.preflight_ocds_incremental_promotion import run as preflight, inspect_empty_lab
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.stage_ocds_incremental_delta import read_payloads
from scripts.plan_ocds_incremental_warehouse import sha

CONFIRM = "FIRST_EMPTY_LAB_BATCH_LOAD_ONLY"


def verify_lab_metadata(client, spec, counts):
    """Post-upload metadata for ALL tables, including zero-row tables."""
    dataset = client.get_dataset(LAB)
    if dataset.project != PROJECT or dataset.dataset_id != LAB.split(".")[1] or dataset.location.lower() != LOCATION:
        raise ValueError("Unexpected lab destination dataset")
    inventory = list(client.list_tables(dataset))
    if len(inventory) != len(TABLES) or {obj.table_id for obj in inventory} != set(TABLES):
        raise ValueError("Unexpected lab table inventory")
    for name in TABLES:
        table = client.get_table(LAB + "." + name)
        if (table.project != PROJECT or table.dataset_id != dataset.dataset_id
                or table.table_id != name or table.table_type != "TABLE"
                or actual_fields(table) != expected_fields(spec, name)):
            raise ValueError("Lab table identity/schema mismatch: " + name)
        if table.num_rows != counts[name] or getattr(table, "streaming_buffer", None) is not None:
            raise ValueError("Lab row count / streaming state mismatch: " + name)


def run(candidate: Path, *, check=False, execute=False, confirmation=None,
        client=None, bigquery=None, billing_checker=check_billing_disabled):
    if check and execute:
        raise ValueError("Choose --check or --execute")
    if confirmation and not execute:
        raise ValueError("Confirmation token requires --execute")
    manifest, rows, spec, payloads = read_payloads(candidate)
    counts = {name: len(rows[name]) for name in TABLES}
    base = {
        "status": "FIRST_LAB_BATCH_LOAD_OFFLINE_PLAN",
        "ocid": manifest["ocid"],
        "target": LAB,
        "manifest_sha256": sha((candidate / "manifest.json").read_bytes()),
        "expected_rows": counts,
        "load_jobs": [name for name in TABLES if counts[name]],
        "empty_tables": [name for name in TABLES if not counts[name]],
        "cloud_changes": False,
        "reporting_publication_authorized": False,
        "multi_table_atomic": False,
    }
    if not (check or execute):
        return base
    if execute:
        if confirmation != CONFIRM:
            raise ValueError("Execution requires exact --confirm-scope " + CONFIRM)
        billing_checker(PROJECT)
    if client is None or bigquery is None:
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    verified = preflight(candidate, check=True, client=client, bigquery=bigquery)
    if verified["status"] != "INCREMENTAL_LAB_FIRST_PROMOTION_READ_ONLY_PREFLIGHT_PASS":
        raise ValueError("Staging content/empty lab preflight failed")
    if check:
        return {**base, "status": "FIRST_LAB_BATCH_LOAD_READ_ONLY_PREFLIGHT_PASS",
                "preflight_job_id": verified["stage_verification_job_id"]}
    # Inspect again immediately before first upload, but concurrent writers
    # must still be prevented operationally (WRITE_EMPTY protects each table).
    inspect_empty_lab(client, spec)

    jobs = {}
    for name in TABLES:
        if counts[name] == 0:
            jobs[name] = {"status": "EMPTY_UNCHANGED", "rows": 0}
            continue
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
            autodetect=False,
            create_disposition=bigquery.CreateDisposition.CREATE_NEVER,
            write_disposition=bigquery.WriteDisposition.WRITE_EMPTY,
            max_bad_records=0,
            ignore_unknown_values=False,
        )
        raw = payloads[name]
        job = client.load_table_from_file(
            io.BytesIO(raw), LAB + "." + name,
            job_config=config, location=LOCATION,
            size=len(raw), rewind=True,
        )
        print(json.dumps({"lab_load_job_id": job.job_id, "table": name,
                          "retry_safe_without_review": False}), flush=True)
        job.result(timeout=60)
        if job.error_result or job.errors or job.output_rows != counts[name]:
            raise ValueError("BigQuery lab load job metadata mismatch: " + name)
        observed = client.get_table(LAB + "." + name)
        if (observed.num_rows != counts[name] or observed.project != PROJECT
                or observed.dataset_id != LAB.split(".")[1] or observed.table_id != name
                or actual_fields(observed) != expected_fields(spec, name)):
            raise ValueError("Post-load lab table mismatch: " + name)
        jobs[name] = {"status": "LOADED_METADATA_VERIFIED", "rows": counts[name],
                      "job_id": job.job_id, "source_sha256": sha(raw)}
    verify_lab_metadata(client, spec, counts)
    return {
        **base,
        "status": "FIRST_LAB_BATCH_LOADS_METADATA_VERIFIED",
        "cloud_changes": True,
        "jobs": jobs,
        "note": "Four independent load jobs, not an atomic transaction. Full lab row readback is a separate step.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--check", action="store_true")
    options.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.candidate_dir, check=args.check, execute=args.execute,
                             confirmation=args.confirm_scope), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError, TimeoutError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Lab batch load halted; DO NOT retry blindly: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
