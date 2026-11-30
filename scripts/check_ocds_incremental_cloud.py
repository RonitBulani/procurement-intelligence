"""Read-only metadata preflight for dedicated OCDS incremental BigQuery lab datasets.

Default: offline validation of the local candidate. --check: only BigQuery
dataset/table METADATA calls (no SQL queries, DML, uploads, billing changes).
Missing lab resources are reported, not created. Existing production, original
OCDS and 2025 datasets are never targets.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.plan_ocds_incremental_warehouse import generate_plan, load_candidate
from scripts.plan_ocds_warehouse_landing import table_schema
from scripts.prepare_ocds_analytical_rows import TABLES

PROJECT = "ecommerce-growth-intelligence"
LOCATION = "europe-west2"
LAB = PROJECT + ".procurement_ocds_incremental_lab"
STAGE = PROJECT + ".procurement_ocds_incremental_stage"


def expected_fields(spec: dict, table: str) -> list[tuple[str, str, str]]:
    return [(col["name"], col["type"], col["mode"])
            for col in table_schema(spec["tables"][table])]


def actual_fields(table) -> list[tuple[str, str, str]]:
    aliases = {"INTEGER": "INT64", "BOOLEAN": "BOOL", "FLOAT": "FLOAT64"}
    return [(field.name,
             aliases.get(field.field_type.upper(), field.field_type.upper()),
             field.mode.upper())
            for field in table.schema]


def inspect_metadata(client, spec: dict) -> dict:
    if client.project != PROJECT:
        raise ValueError("Unexpected authenticated Google Cloud project")
    results = {}
    for dataset_name in (LAB, STAGE):
        try:
            dataset = client.get_dataset(dataset_name)
        except Exception as exc:
            # Only missing-resource errors are an expected provisioning state.
            if getattr(exc, "code", None) == 404:
                results[dataset_name] = {"status": "NOT_PROVISIONED", "tables": {}}
                continue
            raise
        if (dataset.project != PROJECT
                or PROJECT + "." + dataset.dataset_id != dataset_name
                or dataset.location.lower() != LOCATION):
            raise ValueError("Dataset identity or location mismatch: " + dataset_name)
        table_results = {}
        for name in TABLES:
            qualified = dataset_name + "." + name
            try:
                table = client.get_table(qualified)
            except Exception as exc:
                if getattr(exc, "code", None) == 404:
                    table_results[name] = "MISSING"
                    continue
                raise
            if (table.project != PROJECT or table.dataset_id != dataset.dataset_id
                    or table.table_id != name or table.table_type != "TABLE"):
                raise ValueError("Unexpected destination table identity/type: " + qualified)
            if actual_fields(table) != expected_fields(spec, name):
                raise ValueError("BigQuery schema differs from candidate: " + qualified)
            table_results[name] = "PRESENT_SCHEMA_MATCH"
        results[dataset_name] = {
            "status": ("SCHEMA_READY" if all(v == "PRESENT_SCHEMA_MATCH"
                                           for v in table_results.values())
                       else "MISSING_TABLES"),
            "tables": table_results,
        }
    ready = all(results[dataset]["status"] == "SCHEMA_READY"
                for dataset in (LAB, STAGE))
    return {
        "status": "INCREMENTAL_LAB_METADATA_READY" if ready else "INCREMENTAL_LAB_NOT_READY",
        "project": PROJECT, "location": LOCATION,
        "datasets": results,
        "cloud_changes": False, "cloud_queries": 0,
        "publication_authorized": False,
        "note": "Schema checks are not row-content checks; no mutation is authorized.",
    }


def run(candidate: Path, *, check: bool = False, client=None) -> dict:
    plan = generate_plan(candidate, LAB, STAGE)
    _manifest, _rows, spec = load_candidate(candidate)
    if not check:
        return {
            "status": "INCREMENTAL_LAB_OFFLINE_PREFLIGHT",
            "ocid": plan["ocid"],
            "source_manifest_sha256": plan["source_manifest_sha256"],
            "tables": plan["table_row_counts"],
            "target_dataset": LAB, "staging_dataset": STAGE,
            "cloud_changes": False, "cloud_queries": 0,
            "publication_authorized": False,
            "next_action": "Optional --check reads lab/staging metadata only",
        }
    if client is None:
        from google.cloud import bigquery
        client = bigquery.Client(project=PROJECT)
    return {"ocid": plan["ocid"],
            "source_manifest_sha256": plan["source_manifest_sha256"],
            **inspect_metadata(client, spec)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    parser.add_argument("--check", action="store_true",
                        help="Read BigQuery metadata; no queries or writes")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.candidate_dir, check=args.check), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Incremental lab preflight halted: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
