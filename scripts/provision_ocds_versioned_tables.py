"""Provision eight EMPTY generation tables in the isolated versions dataset.

Offline by default. --check metadata only. --execute requires a separate
confirmation; it refuses ANY pre-existing object in the generation and
never writes into the pilot lab, staging, original warehouse or dashboards.
Partial creations require inspection before a separately designed recovery.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION, actual_fields, expected_fields
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.plan_ocds_versioned_generation import VERSIONED_DATASET, plan_generation
from scripts.plan_ocds_warehouse_landing import table_schema
from scripts.provision_ocds_versioned_dataset import inspect_dataset
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot
from scripts.prepare_ocds_analytical_rows import TABLES

CONFIRM = "CREATE_EIGHT_EMPTY_VERSIONED_GENERATION_TABLES_ONLY"


def inventory(client, plan, spec):
    ds = inspect_dataset(client)
    if ds["status"] != "VERSIONED_DATASET_PRESENT":
        raise ValueError("Versions dataset not provisioned")
    names = set(ds["names"])
    targets = plan["table_targets"]
    intended = {table: ref.split(".")[-1] for table, ref in targets.items()}
    present = [table for table in TABLES if intended[table] in names]
    # Other generations may coexist, but all must follow our naming convention.
    if any(not (name.startswith(tuple(table + "__v_" for table in TABLES))
                and len(name.rsplit("__v_", 1)[-1]) == 24
                and all(char in "0123456789abcdef" for char in name.rsplit("__v_", 1)[-1]))
           for name in names):
        raise ValueError("Unexpected object in versions dataset")
    for table in present:
        obj = client.get_table(targets[table])
        if (obj.project != PROJECT or obj.dataset_id != VERSIONED_DATASET.split(".")[1]
                or obj.table_id != intended[table] or obj.table_type != "TABLE"
                or actual_fields(obj) != expected_fields(spec, table)
                or getattr(obj, "streaming_buffer", None) is not None):
            raise ValueError("Generation table identity/schema drift: " + table)
    return {"status": "GENERATION_TABLE_METADATA_PREFLIGHT",
            "existing_generation_tables": present,
            "missing_generation_tables": [table for table in TABLES if table not in present],
            "other_generation_objects": len(names) - len(present)}


def run(snapshot: Path, *, check=False, execute=False, confirmation=None,
        client=None, bigquery=None, billing_checker=check_billing_disabled):
    if check and execute:
        raise ValueError("Choose --check or --execute")
    if confirmation and not execute:
        raise ValueError("Confirmation only with --execute")
    plan = plan_generation(snapshot)
    _, _, spec = load_snapshot(snapshot)
    result = {
        "status": "VERSIONED_GENERATION_EMPTY_TABLES_OFFLINE_PLAN",
        "generation": plan["generation"],
        "target_dataset": VERSIONED_DATASET,
        "table_targets": plan["table_targets"],
        "new_tables": len(TABLES),
        "cloud_changes": False,
        "data_loaded": False,
        "reporting_publication_authorized": False,
    }
    if not (check or execute):
        return result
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
    state = inventory(client, plan, spec)
    if check:
        return {**result, "status": "VERSIONED_GENERATION_TABLES_READ_ONLY_PREFLIGHT",
                "inventory": state}
    if state["existing_generation_tables"]:
        raise ValueError("Generation already partially/fully provisioned; stop for review")
    created = []
    for table in TABLES:
        name = plan["table_targets"][table]
        fields = [bigquery.SchemaField.from_api_repr(field)
                  for field in table_schema(spec["tables"][table])]
        obj = bigquery.Table(name, schema=fields)
        verified = client.create_table(obj, exists_ok=False, timeout=30)
        if (verified.project != PROJECT
                or verified.dataset_id != VERSIONED_DATASET.split(".")[1]
                or verified.table_id != name.split(".")[-1]
                or verified.table_type != "TABLE"
                or actual_fields(verified) != expected_fields(spec, table)
                or verified.num_rows != 0):
            raise ValueError("Created generation table metadata mismatch: " + table)
        created.append(name)
    after = inventory(client, plan, spec)
    if len(after["existing_generation_tables"]) != len(TABLES):
        raise ValueError("Generation creation incomplete; review before retry")
    return {**result, "status": "VERSIONED_GENERATION_EMPTY_TABLES_CREATED",
            "created_tables": created, "cloud_changes": True,
            "note": "No rows loaded; non-atomic table creation; do not blindly retry failures."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--check", action="store_true")
    args.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope")
    opts = parser.parse_args()
    try:
        print(json.dumps(run(opts.snapshot_dir, check=opts.check,
                             execute=opts.execute, confirmation=opts.confirm_scope), indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Versioned tables provisioning stopped; do not blindly retry: "
                    + str(exc) + chr(10))


if __name__ == "__main__":
    main()
