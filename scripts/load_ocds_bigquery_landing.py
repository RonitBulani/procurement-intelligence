"""Execute only the eight separately approved OCDS BigQuery landing load jobs.

Dry run (no BigQuery) by default. --check performs read-only cloud preflight;
--execute performs the same checks and eight write-empty batch loads. Never
edits existing tables, legacy datasets, dbt models or billing configuration.
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
from pathlib import Path

from scripts.plan_ocds_bigquery_landing_load import (
    PROJECT, LOCATION, LANDING, TRANSFORM, OUTPUT, build_load_plan, sha,
)
from scripts.plan_ocds_warehouse_landing import EXPECTED

EXPIRY_MS = 5_184_000_000


def verify_saved_plan(plan, schema_bytes, output: Path):
    """Reconstruct exact schema inputs; do not trust prepared files blindly."""
    saved = json.loads((output / "landing-load-plan.json").read_bytes())
    expected = {**plan, "saved": True, "mode": "local-schema-preparation-only",
                "output_dir": str(output)}
    if saved != expected:
        raise ValueError("Saved loading plan differs from revalidated source")
    for filename, raw in schema_bytes.items():
        disk = (output / filename).read_bytes()
        if disk != raw or sha(disk) != plan["tables"][filename.removesuffix(".schema.json")]["schema_sha256"]:
            raise ValueError("Saved BigQuery schema differs from verified source: " + filename)


def verified_payloads(plan, candidate: Path):
    """Freeze exact already verified bytes before uploading; never read source twice."""
    payloads = {}
    manifest = json.loads((candidate / "manifest.json").read_bytes())
    for table in EXPECTED:
        raw = (candidate / (table + ".jsonl")).read_bytes()
        if len(raw) != plan["tables"][table]["source_file_bytes"]:
            raise ValueError("NDJSON size drift: " + table)
        if sha(raw) != manifest["file_sha256"][table + ".jsonl"]:
            raise ValueError("NDJSON fingerprint drift: " + table)
        if len(raw.splitlines()) != plan["tables"][table]["source_row_count"]:
            raise ValueError("NDJSON row count drift: " + table)
        payloads[table] = raw
    return payloads


def check_billing_disabled(project: str):
    cli = shutil.which("gcloud")
    if cli is None:
        raise ValueError("gcloud unavailable: cannot independently confirm billing disabled")
    run = subprocess.run(
        [cli, "billing", "projects", "describe", project,
         "--format=value(billingEnabled)"],
        check=False, capture_output=True, text=True, timeout=45,
    )
    if run.returncode or run.stdout.strip().lower() != "false":
        raise ValueError("Billing must be independently confirmed disabled; refusing cloud load")


def inspect_cloud(client):
    """Fail closed unless both sandbox datasets and all destinations are empty."""
    if client.project != PROJECT:
        raise ValueError("Authenticated BigQuery client targets wrong project")
    for dataset_id in (LANDING, TRANSFORM):
        dataset = client.get_dataset(PROJECT + "." + dataset_id)
        if dataset.project != PROJECT or dataset.dataset_id != dataset_id:
            raise ValueError("Unexpected BigQuery dataset identity")
        if dataset.location.lower() != LOCATION:
            raise ValueError("Unexpected BigQuery dataset location: " + dataset_id)
        if dataset.default_table_expiration_ms != EXPIRY_MS:
            raise ValueError("Unexpected 60-day sandbox table expiry: " + dataset_id)
        tables = list(client.list_tables(dataset.reference))
        if tables:
            raise ValueError("Dataset is not empty; refusing to load: " + dataset_id)
    return True


def normalized_fields(fields):
    aliases = {"INTEGER": "INT64", "BOOLEAN": "BOOL", "FLOAT": "FLOAT64"}
    return [(field.name, aliases.get(field.field_type.upper(), field.field_type.upper()),
             field.mode.upper()) for field in fields]


def execute_loads(client, bigquery, plan, schemas, payloads):
    """Only new table names, WRITE_EMPTY, fixed location, no cleanup."""
    results = {}
    for table in EXPECTED:
        target = f"{PROJECT}.{LANDING}.{table}"
        if plan["tables"][table]["destination_table"] != f"{PROJECT}:{LANDING}.{table}":
            raise ValueError("Unapproved destination: " + table)
        fields = [bigquery.SchemaField.from_api_repr(field)
                  for field in json.loads(schemas[table + ".schema.json"])]
        config = bigquery.LoadJobConfig(
            schema=fields,
            source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
            autodetect=False,
            create_disposition=bigquery.CreateDisposition.CREATE_IF_NEEDED,
            write_disposition=bigquery.WriteDisposition.WRITE_EMPTY,
            max_bad_records=0,
            ignore_unknown_values=False,
        )
        job = client.load_table_from_file(
            io.BytesIO(payloads[table]), target, job_config=config,
            location=LOCATION, size=len(payloads[table]), rewind=True,
        )
        job.result()
        if job.error_result or job.errors:
            raise ValueError("BigQuery load job returned errors: " + table)
        observed = client.get_table(target)
        expected_rows = plan["tables"][table]["source_row_count"]
        if (job.output_rows != expected_rows or observed.num_rows != expected_rows):
            raise ValueError("Post-load row count mismatch: " + table)
        if normalized_fields(observed.schema) != normalized_fields(fields):
            raise ValueError("Post-load column schema mismatch: " + table)
        if observed.project != PROJECT or observed.dataset_id != LANDING:
            raise ValueError("Post-load table identity mismatch: " + table)
        results[table] = {"status": "loaded_and_metadata_verified", "job_id": job.job_id,
                          "rows": observed.num_rows, "source_sha256": sha(payloads[table])}
        print(json.dumps({"table_result": {table: results[table]}}), flush=True)
    return results


def run(mode: str, repo: Path, blueprint: Path, candidate: Path,
        snapshot: Path, output: Path, *, client=None, bigquery=None):
    plan, schema_bytes = build_load_plan(repo, blueprint, candidate, snapshot)
    verify_saved_plan(plan, schema_bytes, output)
    payloads = verified_payloads(plan, candidate)
    report = {"project": PROJECT, "location": LOCATION, "source_rows": plan["source_total_rows"],
              "tables": list(EXPECTED), "mode": mode, "billing_changed": False}
    if mode == "offline":
        return {**report, "status": "OCDS_LANDING_UPLOAD_OFFLINE_PASS", "data_uploaded": False}
    check_billing_disabled(PROJECT)
    if client is None:
        from google.cloud import bigquery as google_bigquery
        bigquery = google_bigquery
        client = bigquery.Client(project=PROJECT)
    if bigquery is None:
        from google.cloud import bigquery as bigquery
    inspect_cloud(client)
    if mode == "check":
        return {**report, "status": "OCDS_LANDING_CLOUD_PREFLIGHT_PASS", "data_uploaded": False}
    if mode != "execute":
        raise ValueError("Unknown execution mode")
    results = execute_loads(client, bigquery, plan, schema_bytes, payloads)
    return {**report, "status": "OCDS_LANDING_EIGHT_LOADS_VERIFIED", "data_uploaded": True,
            "loaded": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Read-only live metadata preflight")
    mode.add_argument("--execute", action="store_true", help="Load eight new tables (separately approved)")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--blueprint", type=Path, default=Path("blueprints/ocds_v1_dbt"))
    parser.add_argument("--candidate", type=Path, default=Path("local_sources/analytical_staging/p0-p1-rows-1"))
    parser.add_argument("--snapshot", type=Path, default=Path("local_sources/reconstructed/p0-p1-consolidated-1"))
    parser.add_argument("--plan-dir", type=Path, default=OUTPUT)
    args = parser.parse_args()
    selected = "execute" if args.execute else "check" if args.check else "offline"
    try:
        report = run(selected, args.repo_root, args.blueprint,
                     args.candidate, args.snapshot, args.plan_dir)
        print(json.dumps(report, indent=2))
    except (ValueError, OSError, KeyError, TypeError, ImportError, subprocess.TimeoutExpired) as e:
        parser.exit(1, "OCDS BigQuery landing load halted: " + str(e) + "\n")


if __name__ == "__main__":
    main()
