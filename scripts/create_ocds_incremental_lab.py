"""Create ONLY two empty, isolated incremental BigQuery lab datasets and 16 tables.

Default offline plan never connects to cloud. Execution requires an exact
confirmation token, disabled-billing verification and zero existing objects.
No data loads, DML, dbt runs, updates, billing changes or resource deletion.
Partial failures are fail-closed and require manual inventory review.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import (
    PROJECT, LOCATION, LAB, STAGE, inspect_metadata,
)
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.plan_ocds_incremental_warehouse import load_candidate
from scripts.plan_ocds_warehouse_landing import table_schema
from scripts.prepare_ocds_analytical_rows import TABLES

CONFIRM = "CREATE_EMPTY_INCREMENTAL_LAB_ONLY"
EXPIRY_MS = 60 * 24 * 60 * 60 * 1000


def proposed_resources(candidate: Path) -> tuple[dict, dict]:
    manifest, rows, spec = load_candidate(candidate)
    plan = {
        "status": "INCREMENTAL_LAB_CREATE_ONLY_PLAN",
        "project": PROJECT, "location": LOCATION,
        "datasets": [LAB, STAGE],
        "tables_per_dataset": list(TABLES),
        "total_new_tables": 2 * len(TABLES),
        "default_table_expiration_ms": EXPIRY_MS,
        "candidate_ocid": manifest["ocid"],
        "candidate_row_counts": {name: len(rows[name]) for name in TABLES},
        "cloud_changes": False,
        "data_loaded": False,
        "publication_authorized": False,
        "execution_scope": "Create exactly two new datasets and 16 empty tables; no existing dataset may be reused",
    }
    return plan, spec


def create_empty_lab(client, bigquery, spec: dict) -> dict:
    if client.project != PROJECT:
        raise ValueError("Unexpected client project")
    observed = inspect_metadata(client, spec)
    for name in (LAB, STAGE):
        if observed["datasets"][name]["status"] != "NOT_PROVISIONED":
            raise ValueError("Refusing to create lab: dataset already exists: " + name)
    # Check the cloud inventory BEFORE any creations. Concurrent writers must
    # be excluded; create calls use exists_ok=False to fail closed on races.
    created = []
    for name in (LAB, STAGE):
        dataset = bigquery.Dataset(name)
        dataset.location = LOCATION
        dataset.default_table_expiration_ms = EXPIRY_MS
        observed_dataset = client.create_dataset(dataset, exists_ok=False, timeout=30)
        if (observed_dataset.project != PROJECT
                or observed_dataset.dataset_id != name.split(".")[-1]
                or observed_dataset.location.lower() != LOCATION
                or observed_dataset.default_table_expiration_ms != EXPIRY_MS):
            raise ValueError("New dataset metadata mismatch; stop and review")
        created.append(name)
        for table_name in TABLES:
            reference = name + "." + table_name
            schema = [
                bigquery.SchemaField.from_api_repr(row)
                for row in table_schema(spec["tables"][table_name])
            ]
            table = bigquery.Table(reference, schema=schema)
            result = client.create_table(table, exists_ok=False, timeout=30)
            if (result.project != PROJECT or result.dataset_id != name.split(".")[-1]
                    or result.table_id != table_name or result.table_type != "TABLE"):
                raise ValueError("New table identity/type mismatch: " + reference)
    verified = inspect_metadata(client, spec)
    if verified["status"] != "INCREMENTAL_LAB_METADATA_READY":
        raise ValueError("Created resources did not pass independent metadata inspection")
    return {
        "status": "EMPTY_INCREMENTAL_LAB_CREATED_AND_METADATA_VERIFIED",
        "created_datasets": created, "created_empty_tables": 2 * len(TABLES),
        "cloud_changes": True, "data_loaded": False,
        "publication_authorized": False,
        "note": "No staging uploads, DML or dashboard changes occurred.",
    }


def run(candidate: Path, *, execute: bool = False, confirmation: str | None = None,
        client=None, bigquery=None, billing_checker=check_billing_disabled) -> dict:
    plan, spec = proposed_resources(candidate)
    if not execute:
        if confirmation:
            raise ValueError("Confirmation token is valid only with --execute")
        return plan
    if confirmation != CONFIRM:
        raise ValueError("Execution requires exact --confirm-scope " + CONFIRM)
    billing_checker(PROJECT)
    if client is None or bigquery is None:
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    return create_empty_lab(client, bigquery, spec)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.candidate_dir, execute=args.execute,
                             confirmation=args.confirm_scope), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Incremental lab setup stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
