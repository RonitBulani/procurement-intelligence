"""Offline schema plan for later *separately approved* BigQuery OCDS landing loads.

NO cloud calls, credentials, BigQuery datasets/tables or uploads. Dry-run by
default; --prepare only saves a NEW local directory with eight explicit
BigQuery JSON schemas and a traceable plan. Never changes source snapshots.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from scripts.plan_ocds_bigquery_sandbox_gate import plan_change_gate
from scripts.plan_ocds_warehouse_landing import EXPECTED, table_schema

PROJECT = "ecommerce-growth-intelligence"
LOCATION = "europe-west2"
LANDING = "procurement_ocds_landing_sandbox"
TRANSFORM = "procurement_ocds_models_sandbox"
OUTPUT = Path("local_sources/bigquery_load_plans/ocds-v1-landing-1")
IDENT = re.compile(r"^[a-z][a-z0-9_]*$")
FINANCIAL_TABLES = ("processes", "lots", "awards", "contracts")


def stable_json(value):
    return (json.dumps(value, indent=2, ensure_ascii=False,
                       sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def build_load_plan(repo: Path, blueprint: Path, candidate: Path,
                    snapshot: Path) -> tuple[dict, dict[str, bytes]]:
    """Use all existing safety gates before deriving unambiguous schemas."""
    verified = plan_change_gate(repo, blueprint, candidate, snapshot)
    if (verified.get("status") != "OCDS_BIGQUERY_SANDBOX_CHANGE_PLAN_PASS"
            or verified.get("cloud_connected") is not False
            or verified.get("deployment_authorized") is not False):
        raise ValueError("Offline change gate not approved or unexpectedly changed")
    if verified.get("proposed_datasets_not_created") != {
        "landing": LANDING, "transform": TRANSFORM
    }:
        raise ValueError("Proposed dataset names disagree with isolated design")
    if set(verified["source_rows_by_table"]) != set(EXPECTED):
        raise ValueError("Expected exactly eight OCDS entity tables")
    if verified["source_total_rows"] != sum(verified["source_rows_by_table"].values()):
        raise ValueError("Incorrect total entity row count")
    schema_contract = json.loads((candidate / "logical-schema.json").read_bytes())
    if schema_contract.get("schema_version") != 1:
        raise ValueError("Unsupported logical schema version")
    logical_tables = schema_contract.get("tables")
    if not isinstance(logical_tables, dict) or set(logical_tables) != set(EXPECTED):
        raise ValueError("Logical schema has unexpected table inventory")

    schemas = {}
    inventory = {}
    for table in EXPECTED:
        if not IDENT.fullmatch(table):
            raise ValueError("Unsafe BigQuery table identifier")
        logical = logical_tables[table]
        columns = logical["columns"]
        key = logical["key"]
        if not isinstance(columns, dict) or not isinstance(key, list):
            raise ValueError(f"Invalid schema contract for {table}")
        if (not key or len(set(key)) != len(key)
                or any(k not in columns or columns[k] != "string" for k in key)):
            raise ValueError(f"Composite key must be composed of required STRINGs: {table}")
        if not {"source_file", "source_json_pointer"}.issubset(columns):
            raise ValueError(f"Missing derived-source trace fields: {table}")
        if any(not IDENT.fullmatch(field) for field in columns):
            raise ValueError(f"Invalid BigQuery field identifier in {table}")
        schema = table_schema(logical)
        if len(schema) != len(columns) or [x["name"] for x in schema] != list(columns):
            raise ValueError(f"BigQuery field mapping disagrees with source: {table}")
        if any(x["mode"] != "REQUIRED" for x in schema if x["name"] in key):
            raise ValueError(f"Nonrequired composite key in {table}")
        if any(x["type"] != "STRING" for x in schema if x["name"] in key):
            raise ValueError(f"Nonstring composite key in {table}")
        if table in FINANCIAL_TABLES:
            for name in ("amount_decimal", "amount_gross_decimal"):
                matches = [field for field in schema if field["name"] == name]
                if len(matches) != 1 or matches[0]["type"] != "STRING" or matches[0]["mode"] != "NULLABLE":
                    raise ValueError(f"Financial source values must remain nullable STRING: {table}.{name}")
        if table == "release_events" and not any(
            x == {"name": "tags", "type": "STRING", "mode": "REPEATED"}
            for x in schema
        ):
            raise ValueError("Release tags must remain repeated strings")
        if table == "parties" and not any(
            x == {"name": "roles", "type": "STRING", "mode": "REPEATED"}
            for x in schema
        ):
            raise ValueError("Party roles must remain repeated strings")
        filename = table + ".schema.json"
        payload = stable_json(schema)
        schemas[filename] = payload
        data_file = candidate / (table + ".jsonl")
        actual_size = data_file.stat().st_size
        if actual_size != verified["source_ndjson_bytes_by_table"][table]:
            raise ValueError("Source NDJSON length changed after verification: " + table)
        inventory[table] = {
            "destination_table": PROJECT + ":" + LANDING + "." + table,
            "local_source_ndjson": str(data_file),
            "source_row_count": verified["source_rows_by_table"][table],
            "source_file_bytes": actual_size,
            "schema_filename": filename,
            "schema_sha256": sha(payload),
            "composite_key": key,
            "field_count": len(schema),
        }

    plan = {
        "status": "OCDS_BIGQUERY_LANDING_SCHEMAS_VALIDATED",
        "mode": "offline-only",
        "saved": False,
        "cloud_connected": False,
        "data_uploaded": False,
        "load_authorized": False,
        "project": PROJECT,
        "location": LOCATION,
        "landing_dataset": LANDING,
        "transform_dataset": TRANSFORM,
        "source_compiled_sha256": verified["source_compiled_sha256"],
        "candidate_manifest_sha256": verified["candidate_manifest_sha256"],
        "source_total_rows": verified["source_total_rows"],
        "source_ndjson_bytes_total": verified["source_ndjson_bytes_total"],
        "tables": inventory,
        "future_load_config_not_executed": {
            "source_format": "NEWLINE_DELIMITED_JSON",
            "autodetect": False,
            "max_bad_records": 0,
            "ignore_unknown_values": False,
            "create_disposition": "CREATE_IF_NEEDED",
            "write_disposition": "WRITE_EMPTY",
            "job_location": LOCATION,
            "expected_destination": PROJECT + ":" + LANDING,
        },
        "deployment_requirements": [
            "The actual two dataset locations and sandbox billing state must be independently rechecked.",
            "List destination tables and refuse any existing table, including empty tables.",
            "Use API-level WRITE_EMPTY for each future load; bq CLI default append is not a create-only safeguard.",
            "Revalidate source bytes, schema hashes, job success, loaded counts and column types.",
            "No original 2025 table or dataset may be modified.",
            "Obtain separate explicit approval before any file upload or BigQuery load job.",
        ],
    }
    return plan, schemas


def prepare_local_schemas(plan: dict, schemas: dict[str, bytes], output: Path) -> Path:
    """Create non-overwriting local schema artefacts only; never upload."""
    if output.exists():
        raise ValueError("Refusing to overwrite existing schema directory: " + str(output))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-bq-schemas-", dir=output.parent) as tmp:
        directory = Path(tmp)
        for name, raw in schemas.items():
            (directory / name).write_bytes(raw)
        saved_plan = {**plan, "saved": True, "mode": "local-schema-preparation-only",
                      "output_dir": str(output)}
        (directory / "landing-load-plan.json").write_bytes(stable_json(saved_plan))
        if output.exists():
            raise ValueError("Destination was created concurrently: " + str(output))
        os.rename(directory, output)
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo-root", type=Path, default=Path("."))
    p.add_argument("--blueprint", type=Path, default=Path("blueprints/ocds_v1_dbt"))
    p.add_argument("--candidate", type=Path, default=Path(
        "local_sources/analytical_staging/p0-p1-rows-1"))
    p.add_argument("--snapshot", type=Path, default=Path(
        "local_sources/reconstructed/p0-p1-consolidated-1"))
    p.add_argument("--output", type=Path, default=OUTPUT)
    p.add_argument("--prepare", action="store_true",
                   help="Save new LOCAL schema files only; never contact BigQuery")
    args = p.parse_args()
    try:
        plan, schemas = build_load_plan(args.repo_root, args.blueprint,
                                        args.candidate, args.snapshot)
        if args.prepare:
            path = prepare_local_schemas(plan, schemas, args.output)
            plan = {**plan, "saved": True, "mode": "local-schema-preparation-only",
                    "output_dir": str(path)}
        print(json.dumps(plan, indent=2))
    except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as err:
        p.exit(1, "OCDS BigQuery landing schema plan failed: " + str(err) + "\n")


if __name__ == "__main__":
    main()
