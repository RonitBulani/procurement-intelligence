"""Guarded first batch-load of an immutable OCDS versioned generation.

Offline by default; --check metadata-only. Execution requires a new approval
token, disabled billing and eight empty schema-matched destination tables.
Four separate WRITE_EMPTY/CREATE_NEVER loads; no group atomicity or auto-retry.
No dbt or reporting publication.
"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION, actual_fields, expected_fields
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.plan_ocds_incremental_warehouse import sha
from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.provision_ocds_versioned_tables import inventory
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot
from scripts.ocds_versioned_load_journal import initialize as initialize_journal, append as append_journal

CONFIRM = "LOAD_EMPTY_VERIFIED_OCDS_VERSIONED_GENERATION_ONLY"


def inspect_empty_generation(client, plan, spec):
    state = inventory(client, plan, spec)
    if state["missing_generation_tables"] or len(state["existing_generation_tables"]) != len(TABLES):
        raise ValueError("Generation must have eight existing schema-matched tables")
    for name in TABLES:
        table = client.get_table(plan["table_targets"][name])
        if table.num_rows != 0 or getattr(table, "streaming_buffer", None) is not None:
            raise ValueError("Generation already has rows or streaming data: " + name)
    return state


def inspect_loaded_generation(client, plan, spec, counts):
    state = inventory(client, plan, spec)
    if state["missing_generation_tables"] or len(state["existing_generation_tables"]) != len(TABLES):
        raise ValueError("Post-load generation incomplete")
    for name in TABLES:
        table = client.get_table(plan["table_targets"][name])
        if (table.num_rows != counts[name]
                or table.project != PROJECT
                or table.dataset_id != plan["proposed_dataset"].split(".")[1]
                or table.table_id != plan["table_targets"][name].split(".")[-1]
                or table.table_type != "TABLE"
                or actual_fields(table) != expected_fields(spec, name)
                or getattr(table, "streaming_buffer", None) is not None):
            raise ValueError("Post-load generation metadata drift: " + name)


def run(snapshot: Path, *, check=False, execute=False, confirmation=None,
        client=None, bigquery=None, billing_checker=check_billing_disabled,
        journal_dir: Path | None = None):
    if check and execute:
        raise ValueError("Choose --check or --execute")
    if confirmation and not execute:
        raise ValueError("Confirmation requires --execute")
    plan = plan_generation(snapshot)
    _, rows, spec = load_snapshot(snapshot)
    counts = {name: len(rows[name]) for name in TABLES}
    payloads = {name: (snapshot / (name + ".jsonl")).read_bytes() for name in TABLES}
    for name in TABLES:
        if len(payloads[name].splitlines()) != counts[name]:
            raise ValueError("Snapshot payload count drift: " + name)
    base = {
        "status": "VERSIONED_GENERATION_BATCH_LOAD_OFFLINE_PLAN",
        "generation": plan["generation"],
        "target": plan["proposed_dataset"],
        "source_manifest_sha256": plan["source_manifest_sha256"],
        "expected_rows": counts,
        "upload_tables": [name for name in TABLES if counts[name]],
        "empty_tables": [name for name in TABLES if not counts[name]],
        "cloud_changes": False,
        "reporting_publication_authorized": False,
        "multi_table_atomic": False,
    }
    if not (check or execute):
        return base
    if execute:
        if confirmation != CONFIRM:
            raise ValueError("Requires exact --confirm-scope " + CONFIRM)
        billing_checker(PROJECT)
    if client is None or (execute and bigquery is None):
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    inspect_empty_generation(client, plan, spec)
    if check:
        return {**base, "status": "VERSIONED_GENERATION_BATCH_LOAD_READ_ONLY_PREFLIGHT_PASS"}
    if journal_dir is not None:
        initialize_journal(journal_dir)
    def record(name, event, job_id=None):
        if journal_dir is not None:
            append_journal(journal_dir, generation=plan["generation"],
                           source_manifest_sha256=plan["source_manifest_sha256"],
                           table_targets=plan["table_targets"], expected_rows=counts,
                           table=name, event=event, job_id=job_id)
    jobs = {}
    for name in TABLES:
        if counts[name] == 0:
            jobs[name] = {"status": "EMPTY_UNCHANGED", "rows": 0}
            continue
        raw = payloads[name]
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
            autodetect=False, create_disposition=bigquery.CreateDisposition.CREATE_NEVER,
            write_disposition=bigquery.WriteDisposition.WRITE_EMPTY,
            max_bad_records=0, ignore_unknown_values=False,
        )
        record(name, "START_INTENT")
        job = client.load_table_from_file(
            io.BytesIO(raw), plan["table_targets"][name], job_config=config,
            location=LOCATION, size=len(raw), rewind=True,
        )
        record(name, "JOB_SUBMITTED", job.job_id)
        print(json.dumps({"versioned_load_job_id": job.job_id, "table": name,
                          "retry_safe_without_review": False}), flush=True)
        job.result(timeout=60)
        if (job.error_result or job.errors or job.output_rows != counts[name]
                or job.location.lower() != LOCATION or job.project != PROJECT):
            raise ValueError("Versioned load job metadata mismatch: " + name)
        table = client.get_table(plan["table_targets"][name])
        if (table.num_rows != counts[name] or table.project != PROJECT
                or table.dataset_id != plan["proposed_dataset"].split(".")[1]
                or table.table_id != plan["table_targets"][name].split(".")[-1]
                or actual_fields(table) != expected_fields(spec, name)):
            raise ValueError("Versioned table metadata mismatch: " + name)
        record(name, "METADATA_VERIFIED", job.job_id)
        jobs[name] = {"status": "LOADED_METADATA_VERIFIED",
                      "rows": counts[name], "job_id": job.job_id,
                      "source_sha256": sha(raw)}
    inspect_loaded_generation(client, plan, spec, counts)
    return {**base, "status": "VERSIONED_GENERATION_BATCH_LOADS_METADATA_VERIFIED",
            "cloud_changes": True, "jobs": jobs,
            "note": "Four independent jobs, not atomic. Full content readback must follow."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope")
    parser.add_argument("--journal-dir", type=Path, help="New local journal folder, execution only")
    args = parser.parse_args()
    if args.journal_dir and not args.execute:
        parser.error("--journal-dir is only valid with --execute")
    try:
        print(json.dumps(run(args.snapshot_dir, check=args.check, execute=args.execute,
                             confirmation=args.confirm_scope, journal_dir=args.journal_dir), indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError, TimeoutError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Versioned generation batch load halted; DO NOT blindly retry: "
                    + str(exc) + chr(10))


if __name__ == "__main__":
    main()
