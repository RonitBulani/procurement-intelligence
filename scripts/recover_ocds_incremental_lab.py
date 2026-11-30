"""Recover ONLY missing objects from a partially created, EMPTY incremental lab.

The original create-only script rightly refuses pre-existing datasets.
This separate recovery path verifies all existing lab objects (identity,
schema, expiration and emptiness), rejects unexpected objects, and creates
only missing objects after an explicit confirmation and billing check.

Default: no cloud connection. --check: cloud metadata reads only.
--execute: restricted dataset and empty-table CREATE calls, never DML, jobs,
deletions, billing configuration changes, or old sandbox modifications.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import (
    LAB, STAGE, PROJECT, LOCATION, actual_fields, expected_fields,
)
from scripts.create_ocds_incremental_lab import EXPIRY_MS
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.plan_ocds_incremental_warehouse import load_candidate
from scripts.plan_ocds_warehouse_landing import table_schema
from scripts.prepare_ocds_analytical_rows import TABLES

CONFIRM = "RECOVER_MISSING_EMPTY_INCREMENTAL_LAB_ONLY"
DATASETS = (LAB, STAGE)


def is_missing(exc: Exception) -> bool:
    return getattr(exc, "code", None) == 404


def inspect_for_recovery(client, spec: dict) -> dict:
    """Inspect ALL known lab objects, including extras, before any writes."""
    if client.project != PROJECT:
        raise ValueError("Unexpected authenticated project")
    found = {}
    for name in DATASETS:
        try:
            dataset = client.get_dataset(name)
        except Exception as exc:
            if is_missing(exc):
                found[name] = {"status": "NOT_PROVISIONED", "present": [], "missing": list(TABLES)}
                continue
            raise
        if (dataset.project != PROJECT or dataset.dataset_id != name.split(".")[1]
                or dataset.location.lower() != LOCATION
                or dataset.default_table_expiration_ms != EXPIRY_MS):
            raise ValueError("Existing lab dataset identity, location or expiration mismatch: " + name)

        # get_table on the eight expected names is not sufficient; unknown
        # tables/views must be detected before recovery.
        inventory = list(client.list_tables(dataset))
        actual_names = {table.table_id for table in inventory}
        if len(actual_names) != len(inventory):
            raise ValueError("Duplicate table metadata in lab inventory")
        extras = actual_names - set(TABLES)
        if extras:
            raise ValueError("Unexpected objects in isolated lab: " + ", ".join(sorted(extras)))
        present = []
        for table_name in TABLES:
            if table_name not in actual_names:
                # Double check metadata listing omission is truly absent.
                try:
                    client.get_table(name + "." + table_name)
                except Exception as exc:
                    if is_missing(exc):
                        continue
                    raise
                raise ValueError("Inconsistent cloud inventory: table exists outside listing")
            table = client.get_table(name + "." + table_name)
            if (table.project != PROJECT or table.dataset_id != dataset.dataset_id
                    or table.table_id != table_name or table.table_type != "TABLE"):
                raise ValueError("Existing lab table identity/type mismatch: " + table_name)
            if actual_fields(table) != expected_fields(spec, table_name):
                raise ValueError("Existing lab table schema mismatch: " + table_name)
            if table.num_rows != 0 or getattr(table, "streaming_buffer", None) is not None:
                raise ValueError("Existing lab table is not verifiably empty: " + table_name)
            present.append(table_name)
        found[name] = {
            "status": "EMPTY_SCHEMA_VERIFIED",
            "present": present,
            "missing": [table for table in TABLES if table not in present],
        }
    missing = {
        "datasets": [name for name in DATASETS if found[name]["status"] == "NOT_PROVISIONED"],
        "tables": {
            name: found[name]["missing"] for name in DATASETS
        },
    }
    return {
        "status": "INCREMENTAL_LAB_RECOVERY_PREFLIGHT_PASS",
        "datasets": found,
        "missing_resources": missing,
        "project": PROJECT, "location": LOCATION,
        "cloud_changes": False, "data_loaded": False,
        "publication_authorized": False,
    }


def create_missing(client, bigquery, spec: dict) -> dict:
    inspection = inspect_for_recovery(client, spec)
    created = {"datasets": [], "tables": []}
    for name in DATASETS:
        dataset_missing = inspection["datasets"][name]["status"] == "NOT_PROVISIONED"
        if dataset_missing:
            dataset = bigquery.Dataset(name)
            dataset.location = LOCATION
            dataset.default_table_expiration_ms = EXPIRY_MS
            created_dataset = client.create_dataset(dataset, exists_ok=False, timeout=30)
            if (created_dataset.project != PROJECT
                    or created_dataset.dataset_id != name.split(".")[1]
                    or created_dataset.location.lower() != LOCATION
                    or created_dataset.default_table_expiration_ms != EXPIRY_MS):
                raise ValueError("Created lab dataset identity/expiration mismatch")
            created["datasets"].append(name)
        for table_name in inspection["datasets"][name]["missing"]:
            reference = name + "." + table_name
            fields = [bigquery.SchemaField.from_api_repr(field)
                      for field in table_schema(spec["tables"][table_name])]
            table = bigquery.Table(reference, schema=fields)
            result = client.create_table(table, exists_ok=False, timeout=30)
            if (result.project != PROJECT or result.dataset_id != name.split(".")[1]
                    or result.table_id != table_name or result.table_type != "TABLE"):
                raise ValueError("Created lab table identity mismatch: " + reference)
            created["tables"].append(reference)

    verified = inspect_for_recovery(client, spec)
    if any(verified["datasets"][name]["status"] != "EMPTY_SCHEMA_VERIFIED"
           or verified["datasets"][name]["missing"] for name in DATASETS):
        raise ValueError("Recovery incomplete; stop and inspect cloud inventory")
    return {
        "status": "INCREMENTAL_LAB_RECOVERED_AND_VERIFIED",
        "created": created,
        "existing_tables_reused": sum(len(inspection["datasets"][name]["present"])
                                      for name in DATASETS),
        "total_empty_tables": 2 * len(TABLES),
        "cloud_changes": bool(created["datasets"] or created["tables"]),
        "data_loaded": False, "publication_authorized": False,
        "note": "No data loads, DML, deletion, billing changes or other datasets touched.",
    }


def run(candidate: Path, *, check=False, execute=False, confirmation=None,
        client=None, bigquery=None, billing_checker=check_billing_disabled) -> dict:
    if check and execute:
        raise ValueError("Choose either --check or --execute")
    if confirmation and not execute:
        raise ValueError("Confirmation is accepted only with --execute")
    _manifest, _rows, spec = load_candidate(candidate)
    if not (check or execute):
        return {
            "status": "INCREMENTAL_LAB_RECOVERY_OFFLINE_PLAN",
            "project": PROJECT, "location": LOCATION,
            "datasets": list(DATASETS), "expected_tables": list(TABLES),
            "cloud_changes": False, "publication_authorized": False,
            "note": "Use --check for read-only inventory; no writes by default.",
        }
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
    if check:
        return inspect_for_recovery(client, spec)
    return create_missing(client, bigquery, spec)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope")
    args = parser.parse_args()
    try:
        result = run(args.candidate_dir, check=args.check, execute=args.execute,
                     confirmation=args.confirm_scope)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Incremental lab recovery halted: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
