"""Validate an immutable OCDS delta and generate a non-executing BigQuery reconciliation plan.

This is OFFLINE ONLY. No BigQuery connection or mutation. The generated SQL
is a review artifact, not an authorized production migration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from scripts.plan_ocds_warehouse_landing import check_value, check_bq_numeric
from scripts.prepare_ocds_analytical_rows import KEYS, TABLES, logical_schema

IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dataset_name(value: str) -> str:
    parts = value.split(".")
    if len(parts) != 2:
        raise ValueError("Dataset must be project.dataset")
    project, dataset = parts
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,61}[a-z0-9]", project):
        raise ValueError("Invalid project identifier")
    if not IDENTIFIER.fullmatch(dataset):
        raise ValueError("Invalid dataset identifier")
    return value


def load_candidate(folder: Path) -> tuple[dict, dict[str, list[dict]], dict]:
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if (manifest.get("status") != "INCREMENTAL_ANALYTICAL_DELTA_VALIDATED"
            or manifest.get("mode") != "local-save"
            or manifest.get("cloud_changes") is not False
            or manifest.get("warehouse_publication_authorized") is not False):
        raise ValueError("Not an approved local immutable analytical candidate")
    allowed_files = {
        "prepared-processes.json", "compiled-processes.json", "logical-schema.json",
        *(name + ".jsonl" for name in TABLES),
    }
    hashes = manifest.get("file_sha256")
    if not isinstance(hashes, dict) or set(hashes) != allowed_files:
        raise ValueError("Unexpected candidate file inventory")
    blobs = {}
    for name, expected in hashes.items():
        data = (folder / name).read_bytes()
        if sha(data) != expected:
            raise ValueError("Candidate hash mismatch: " + name)
        blobs[name] = data
    if sha(blobs["prepared-processes.json"]) != manifest.get("prepared_sha256"):
        raise ValueError("Prepared process hash mismatch")
    if sha(blobs["compiled-processes.json"]) != manifest.get("compiled_sha256"):
        raise ValueError("Compiled process hash mismatch")
    spec = json.loads(blobs["logical-schema.json"])
    if spec != logical_schema():
        raise ValueError("Candidate logical schema drift")
    prepared = json.loads(blobs["prepared-processes.json"])
    compiled = json.loads(blobs["compiled-processes.json"])
    if (len(prepared) != 1 or len(compiled) != 1
            or prepared[0]["ocid"] != manifest.get("ocid")
            or compiled[0]["ocid"] != manifest.get("ocid")):
        raise ValueError("Candidate process identity drift")
    ocid = manifest["ocid"]
    rows = {}
    for name in TABLES:
        records = [json.loads(line) for line in blobs[name + ".jsonl"].splitlines()]
        if len(records) != manifest.get("table_row_counts", {}).get(name):
            raise ValueError("Candidate row count mismatch: " + name)
        columns = spec["tables"][name]["columns"]
        keys = set()
        for row in records:
            if set(row) != set(columns) or row.get("ocid") != ocid:
                raise ValueError("Candidate field inventory or OCID mismatch: " + name)
            for field, typ in columns.items():
                if not check_value(row[field], typ):
                    raise ValueError("Invalid field type: " + name + "." + field)
                if typ == "decimal_string_nullable" and not check_bq_numeric(row[field]):
                    raise ValueError("Value incompatible with BigQuery NUMERIC: " + name)
            key = tuple(row[x] for x in KEYS[name])
            if not all(key) or key in keys:
                raise ValueError("Duplicate or empty composite key: " + name)
            keys.add(key)
        rows[name] = records
    if len(rows["processes"]) != 1:
        raise ValueError("Delta must contain exactly one process")
    released = {(r["ocid"], r["release_id"]) for r in rows["release_events"]}
    originals = {(r["ocid"], r["id"]) for p in prepared for r in p["releases"]}
    if released != originals:
        raise ValueError("Analytical release rows disagree with prepared history")
    lots = {(r["ocid"], r["lot_id"]) for r in rows["lots"]}
    parties = {(r["ocid"], r["party_id"]) for r in rows["parties"]}
    awards = {(r["ocid"], r["award_id"]) for r in rows["awards"]}
    if any((r["ocid"], r["lot_id"]) not in lots for r in rows["award_lot_links"]):
        raise ValueError("Orphan award-lot link")
    if any((r["ocid"], r["supplier_id"]) not in parties for r in rows["award_supplier_links"]):
        raise ValueError("Orphan award-supplier link")
    if any((r["ocid"], r["award_id"]) not in awards
           for t in ("award_supplier_links", "award_lot_links") for r in rows[t]):
        raise ValueError("Orphan award reference")
    if any(r["award_id"] and (r["ocid"], r["award_id"]) not in awards
           for r in rows["contracts"]):
        raise ValueError("Orphan contract award reference")
    return manifest, rows, spec


def generate_plan(candidate: Path, target_dataset: str, staging_dataset: str) -> dict:
    target = dataset_name(target_dataset)
    staging = dataset_name(staging_dataset)
    if target == staging:
        raise ValueError("Staging and target datasets must be distinct")
    if not target.endswith("_incremental_lab") or not staging.endswith("_incremental_stage"):
        raise ValueError("Only dedicated incremental lab/stage datasets are allowed")
    if target.split(".")[0] != staging.split(".")[0]:
        raise ValueError("Cross-project reconciliation is disabled")
    manifest, rows, spec = load_candidate(candidate)
    ocid = manifest["ocid"]
    # Parameterized identifier value: use DECLARE / quoted string literal.
    quoted_ocid = "'" + ocid.replace("'", "''") + "'"
    sql = [
        "-- OFFLINE REVIEW ARTIFACT. DO NOT EXECUTE WITHOUT STAGING AND METADATA CHECKS.",
        "-- Both datasets and all eight staging/target tables must exist with matching schema.",
        "-- Staging must contain ONLY the verified affected OCID; validate independently.",
        "DECLARE affected_ocid STRING DEFAULT " + quoted_ocid + ";",
        "BEGIN TRANSACTION;",
    ]
    for name in TABLES:
        cols = list(spec["tables"][name]["columns"])
        fields = ", ".join("`" + col + "`" for col in cols)
        source = "`" + staging + "." + name + "`"
        dest = "`" + target + "." + name + "`"
        sql.extend([
            f"DELETE FROM {dest} WHERE ocid = affected_ocid;",
            f"INSERT INTO {dest} ({fields})",
            f"SELECT {fields} FROM {source} WHERE ocid = affected_ocid;",
        ])
    sql.append("COMMIT TRANSACTION;")
    return {
        "status": "INCREMENTAL_WAREHOUSE_OFFLINE_PLAN",
        "ocid": ocid,
        "project": target.split(".")[0],
        "target_dataset": target,
        "staging_dataset": staging,
        "source_manifest_sha256": sha((candidate / "manifest.json").read_bytes()),
        "table_row_counts": {name: len(rows[name]) for name in TABLES},
        "sql_preview": "\n".join(sql) + "\n",
        "cloud_changes": False,
        "execution_authorized": False,
        "requirements_before_execution": [
            "Create isolated datasets and stage all eight tables; no existing warehouse destination",
            "Compare actual staging row counts, hashes, OCID scope and schema to this manifest",
            "Independently inspect target existence, table types, location and current OCID state",
            "Enforce job timeout and maximum billed bytes and test rollback/retry semantics",
            "Verify post-transaction tables and dbt results before any promotion acknowledgment",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    parser.add_argument("--target-dataset", default="ecommerce-growth-intelligence.procurement_ocds_incremental_lab")
    parser.add_argument("--staging-dataset", default="ecommerce-growth-intelligence.procurement_ocds_incremental_stage")
    args = parser.parse_args()
    try:
        print(json.dumps(generate_plan(args.candidate_dir, args.target_dataset,
                                       args.staging_dataset), indent=2))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, "Warehouse plan stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
