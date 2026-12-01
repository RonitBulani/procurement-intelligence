"""Independently verify all staged OCDS values against immutable local rows.

One bounded, READ-ONLY BigQuery query across the eight isolated staging tables.
Offline by default. Does not mutate anything or authorize lab publication.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION, STAGE
from scripts.plan_ocds_incremental_warehouse import load_candidate, sha
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.stage_ocds_incremental_delta import check_empty_stage, read_payloads

MAX_BILLED_BYTES = 100_000_000
JOB_TIMEOUT_MS = 30_000
MAX_ROWS = 100


def readback_sql():
    queries = [
        f"SELECT '{table}' AS source_table, TO_JSON_STRING(t) AS payload "
        f"FROM `{STAGE}.{table}` AS t"
        for table in TABLES
    ]
    return "\nUNION ALL\n".join(queries)


def normalize_row(row: dict, columns: dict) -> dict:
    if set(row) != set(columns):
        raise ValueError("BigQuery row columns differ from source")
    normalized = {}
    for name, kind in columns.items():
        value = row[name]
        if kind in ("timestamp_utc", "timestamp_utc_nullable") and value is not None:
            if not isinstance(value, str):
                raise ValueError("Invalid BigQuery timestamp JSON: " + name)
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("Naive BigQuery timestamp: " + name)
            value = parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")
        elif kind == "integer":
            if type(value) is not int:
                raise ValueError("BigQuery integer mismatch: " + name)
        elif kind == "boolean":
            if type(value) is not bool:
                raise ValueError("BigQuery boolean mismatch: " + name)
        elif kind == "array_string":
            if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
                raise ValueError("BigQuery array mismatch: " + name)
        elif kind in ("string", "string_nullable", "decimal_string_nullable"):
            if value is not None and not isinstance(value, str):
                raise ValueError("BigQuery string mismatch: " + name)
        normalized[name] = value
    return normalized


def canonical_rows(rows, columns):
    return Counter(
        json.dumps(normalize_row(row, columns), sort_keys=True, ensure_ascii=False,
                   separators=(",", ":"), allow_nan=False)
        for row in rows
    )


def compare_readback(observed, source_rows, spec):
    actual = {t: [] for t in TABLES}
    if len(observed) > MAX_ROWS:
        raise ValueError("BigQuery returned too many rows")
    for result in observed:
        table = result["source_table"]
        if table not in actual:
            raise ValueError("Unknown BigQuery source table")
        payload = json.loads(result["payload"])
        if not isinstance(payload, dict):
            raise ValueError("Unexpected BigQuery row payload")
        actual[table].append(payload)
    report = {}
    for table in TABLES:
        columns = spec["tables"][table]["columns"]
        expected = canonical_rows(source_rows[table], columns)
        received = canonical_rows(actual[table], columns)
        if expected != received:
            raise ValueError(
                f"Staging row-content mismatch: {table} "
                f"(expected {len(source_rows[table])}, observed {len(actual[table])})"
            )
        report[table] = {"rows": len(actual[table]), "exact_content_match": True}
    return report


def check_stage_inventory(client, spec, source_rows):
    """Cloud metadata only: fail closed on missing or extra staging objects."""
    from scripts.check_ocds_incremental_cloud import (
        inspect_metadata, expected_fields, actual_fields,
    )
    if inspect_metadata(client, spec)["status"] != "INCREMENTAL_LAB_METADATA_READY":
        raise ValueError("Isolated lab and stage schemas not ready")
    dataset = client.get_dataset(STAGE)
    inventory = list(client.list_tables(dataset))
    if len(inventory) != len(TABLES) or {t.table_id for t in inventory} != set(TABLES):
        raise ValueError("Unexpected staging inventory")
    for name in TABLES:
        obj = client.get_table(STAGE + "." + name)
        if (obj.project != PROJECT or obj.dataset_id != STAGE.split(".")[1]
                or obj.table_id != name or obj.table_type != "TABLE"
                or actual_fields(obj) != expected_fields(spec, name)):
            raise ValueError("Staging table identity/schema drift: " + name)
        if obj.num_rows != len(source_rows[name]) or getattr(obj, "streaming_buffer", None):
            raise ValueError("Staging row count or streaming state mismatch: " + name)


def run(candidate: Path, *, check=False, client=None, bigquery=None):
    manifest, source_rows, spec, _ = read_payloads(candidate)
    initial = {
        "status": "INCREMENTAL_STAGE_CONTENT_VERIFICATION_OFFLINE_PLAN",
        "ocid": manifest["ocid"],
        "manifest_sha256": sha((candidate / "manifest.json").read_bytes()),
        "staging_dataset": STAGE,
        "expected_rows": {t: len(source_rows[t]) for t in TABLES},
        "max_bytes_billed": MAX_BILLED_BYTES,
        "job_timeout_ms": JOB_TIMEOUT_MS,
        "cloud_changes": False, "publication_authorized": False,
    }
    if not check:
        return initial
    if client is None or bigquery is None:
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    if client.project != PROJECT:
        raise ValueError("Wrong BigQuery project")
    check_stage_inventory(client, spec, source_rows)
    config = bigquery.QueryJobConfig(
        use_legacy_sql=False, maximum_bytes_billed=MAX_BILLED_BYTES,
        job_timeout_ms=JOB_TIMEOUT_MS, use_query_cache=False,
    )
    job = client.query(readback_sql(), job_config=config, location=LOCATION)
    if job.location.lower() != LOCATION or job.project != PROJECT:
        raise ValueError("Unexpected BigQuery query job identity/location")
    results = job.result(timeout=60, max_results=MAX_ROWS)
    if job.error_result or job.errors:
        raise ValueError("BigQuery staging readback job failed")
    total = results.total_rows
    expected_total = sum(len(rows) for rows in source_rows.values())
    if total != expected_total or total > MAX_ROWS:
        raise ValueError("Staging readback result count mismatch")
    records = list(results)
    if len(records) != expected_total:
        raise ValueError("Staging readback truncated")
    per_table = compare_readback(records, source_rows, spec)
    return {
        **initial, "status": "INCREMENTAL_STAGE_CONTENT_VERIFIED",
        "job_id": job.job_id,
        "total_rows": expected_total,
        "tables": per_table,
        "cloud_queries": 1, "publication_authorized": False,
        "note": "Stage content verified; lab transactional publication remains unapproved.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    parser.add_argument("--check", action="store_true", help="One bounded read-only BigQuery query")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.candidate_dir, check=args.check), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError,
            json.JSONDecodeError, TimeoutError) as exc:
        parser.exit(1, "Staging content verification stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
