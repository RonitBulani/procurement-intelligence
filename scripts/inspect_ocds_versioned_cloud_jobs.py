"""Read-only cloud reconciliation for versioned OCDS load-job journals.

Queries BigQuery JOB and TABLE METADATA only; no SQL, batch submission or
automatic recovery. Unknown job outcomes remain blocked for manual review.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION, actual_fields, expected_fields
from scripts.ocds_versioned_load_journal import inspect as inspect_journal
from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.provision_ocds_versioned_tables import inventory
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot


def _job_report(client, job_id, expected_destination, expected_rows):
    try:
        job = client.get_job(job_id, project=PROJECT, location=LOCATION)
    except Exception as exc:
        # A missing job does not establish that submission never occurred.
        if getattr(exc, "code", None) == 404:
            return {"status": "JOB_NOT_FOUND_UNCERTAIN", "job_id": job_id}
        raise
    dest = getattr(job, "destination", None)
    identity = (
        job.job_id == job_id and job.project == PROJECT
        and isinstance(job.location, str) and job.location.lower() == LOCATION
        and getattr(job, "job_type", None) == "load"
        and dest is not None
        and str(dest.project) + "." + str(dest.dataset_id) + "." + str(dest.table_id)
        == expected_destination
    )
    if not identity:
        raise ValueError("BigQuery job identity/type/destination mismatch: " + job_id)
    result = {"job_id": job_id, "state": job.state,
              "destination": expected_destination}
    if job.error_result or job.errors:
        return {**result, "status": "JOB_ERROR_MANUAL_REVIEW"}
    if job.state != "DONE":
        return {**result, "status": "JOB_NOT_DONE_UNCERTAIN"}
    if job.output_rows != expected_rows:
        return {**result, "status": "JOB_OUTPUT_COUNT_MISMATCH_MANUAL_REVIEW",
                "output_rows": job.output_rows}
    return {**result, "status": "JOB_COMPLETED_METADATA_MATCH",
            "output_rows": job.output_rows}


def inspect_cloud(snapshot: Path, journal: Path, *, check=False, client=None):
    plan = plan_generation(snapshot)
    _, rows, spec = load_snapshot(snapshot)
    counts = {name: len(rows[name]) for name in TABLES}
    base = {
        "status": "VERSIONED_LOAD_CLOUD_RECOVERY_OFFLINE_PLAN",
        "generation": plan["generation"],
        "target_dataset": plan["proposed_dataset"],
        "cloud_changes": False,
        "cloud_queries": 0,
        "automatic_retry_authorized": False,
        "reporting_publication_authorized": False,
    }
    if not journal.exists():
        return {**base, "status": "LEGACY_JOURNAL_ABSENT",
                "note": "Pilot predated journaling. Do not fabricate a job history or repeat upload."}
    local = inspect_journal(journal, generation=plan["generation"],
                            source_manifest_sha256=plan["source_manifest_sha256"],
                            table_targets=plan["table_targets"], expected_rows=counts)
    if not check:
        return {**base, "states": local["states"], "job_ids": local["job_ids"],
                "status": "VERSIONED_LOAD_CLOUD_RECOVERY_OFFLINE_PLAN"}
    if client is None:
        from google.cloud import bigquery
        client = bigquery.Client(project=PROJECT)
    if client.project != PROJECT:
        raise ValueError("Wrong BigQuery project")
    observed = inventory(client, plan, spec)
    table_observations = {}
    for name in TABLES:
        if name in observed["missing_generation_tables"]:
            table_observations[name] = {"status": "TABLE_MISSING"}
            continue
        table = client.get_table(plan["table_targets"][name])
        if (table.project != PROJECT
                or table.dataset_id != plan["proposed_dataset"].split(".")[1]
                or table.table_id != plan["table_targets"][name].split(".")[-1]
                or table.table_type != "TABLE"
                or actual_fields(table) != expected_fields(spec, name)
                or getattr(table, "streaming_buffer", None) is not None):
            raise ValueError("Versioned recovery table identity/schema/streaming drift: " + name)
        table_observations[name] = {
            "status": "ROW_COUNT_MATCH" if table.num_rows == counts[name]
                      else "ROW_COUNT_MISMATCH",
            "observed_rows": table.num_rows, "expected_rows": counts[name],
        }
    reports = {name: _job_report(client, job_id, plan["table_targets"][name], counts[name])
               for name, job_id in local["job_ids"].items()}
    uncertain = [
        name for name in TABLES
        if ((local["states"][name] in ("STARTED_UNCERTAIN", "SUBMITTED_UNCERTAIN"))
            or table_observations[name]["status"] != "ROW_COUNT_MATCH"
            or (name in reports and reports[name]["status"] != "JOB_COMPLETED_METADATA_MATCH"))
    ]
    # Even all-matching job and table metadata cannot authorize a retry
    # or substitute for independent full content comparison.
    return {
        **base, "status": "VERSIONED_LOAD_CLOUD_RECOVERY_READ_ONLY_INSPECTION",
        "states": local["states"], "job_ids": local["job_ids"],
        "jobs": reports, "tables": table_observations,
        "manual_review_tables": uncertain,
        "metadata_only": True,
        "next_action": ("Manual job/inventory review; no retries" if uncertain
                        else "Run independent full-content generation verification; no retries"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", required=True, type=Path)
    parser.add_argument("--journal-dir", required=True, type=Path)
    parser.add_argument("--check", action="store_true",
                        help="Inspect BigQuery job and table metadata only")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_cloud(args.snapshot_dir, args.journal_dir,
                                       check=args.check), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Read-only recovery inspection stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
