"""First-only atomic promotion from verified staging to EMPTY isolated lab.

Offline by default. --check repeats content and empty-lab preflight.
--execute needs explicit scope approval and disabled billing. Never writes
original OCDS warehouse, 2025 pipeline, model datasets, or dashboards.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION, LAB, STAGE
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.plan_ocds_incremental_warehouse import generate_plan, load_candidate
from scripts.preflight_ocds_incremental_promotion import run as preflight
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.verify_ocds_incremental_stage import (
    MAX_BILLED_BYTES, MAX_ROWS, readback_sql, compare_readback,
)

CONFIRM = "PROMOTE_VERIFIED_OCDS_TO_EMPTY_INCREMENTAL_LAB_ONLY"
JOB_TIMEOUT_MS = 120_000
CLIENT_TIMEOUT_SECONDS = 150


def transaction_sql(spec: dict) -> str:
    statements = ["BEGIN", "BEGIN TRANSACTION;"]
    # Assert emptiness within the transaction itself, not solely in preflight.
    # A nonempty destination aborts before any DELETE/INSERT is performed.
    # Concurrent writers must still be excluded operationally.
    for table in TABLES:
        target = "`" + LAB + "." + table + "`"
        statements.append(
            f"ASSERT (SELECT COUNT(*) = 0 FROM {target}) "
            f"AS 'First promotion requires empty lab table: {table}';"
        )
    for table in TABLES:
        fields = ", ".join("`" + name + "`" for name in spec["tables"][table]["columns"])
        source = "`" + STAGE + "." + table + "`"
        target = "`" + LAB + "." + table + "`"
        statements.extend([
            f"DELETE FROM {target} WHERE ocid = @affected_ocid;",
            f"INSERT INTO {target} ({fields}) "
            f"SELECT {fields} FROM {source} WHERE ocid = @affected_ocid;",
        ])
    statements.extend([
        "COMMIT TRANSACTION;",
        "EXCEPTION WHEN ERROR THEN",
        "ROLLBACK TRANSACTION;",
        "RAISE;",
        "END;",
    ])
    return "\n".join(statements) + "\n"


def readback_lab(client, bigquery, rows, spec):
    query = readback_sql().replace("`" + STAGE + ".", "`" + LAB + ".")
    config = bigquery.QueryJobConfig(
        use_legacy_sql=False, use_query_cache=False,
        maximum_bytes_billed=MAX_BILLED_BYTES,
        job_timeout_ms=JOB_TIMEOUT_MS,
    )
    job = client.query(query, job_config=config, location=LOCATION)
    results = job.result(timeout=CLIENT_TIMEOUT_SECONDS, max_results=MAX_ROWS)
    expected_total = sum(len(values) for values in rows.values())
    if (job.error_result or job.errors or results.total_rows != expected_total):
        raise ValueError("Lab readback job or result count mismatch")
    data = list(results)
    if len(data) != expected_total:
        raise ValueError("Lab readback truncated")
    return job.job_id, compare_readback(data, rows, spec)


def run(candidate: Path, *, check=False, execute=False, confirmation=None,
        client=None, bigquery=None, billing_checker=check_billing_disabled):
    if check and execute:
        raise ValueError("Choose --check or --execute")
    if confirmation and not execute:
        raise ValueError("Confirmation only valid with --execute")
    plan = generate_plan(candidate, LAB, STAGE)
    _manifest, rows, spec = load_candidate(candidate)
    result = {
        "status": "FIRST_LAB_PROMOTION_OFFLINE_PLAN",
        "ocid": plan["ocid"],
        "source": STAGE, "target": LAB,
        "source_manifest_sha256": plan["source_manifest_sha256"],
        "expected_rows": plan["table_row_counts"],
        "transaction_dml_statements": 2 * len(TABLES),
        "maximum_bytes_billed_per_job": MAX_BILLED_BYTES,
        "cloud_changes": False, "reporting_publication_authorized": False,
    }
    if not (check or execute):
        return result
    if execute:
        if confirmation != CONFIRM:
            raise ValueError("Execution requires exact --confirm-scope " + CONFIRM)
        billing_checker(PROJECT)
    if client is None or bigquery is None:
        from google.cloud import bigquery as bq
        client = client or bq.Client(project=PROJECT)
        bigquery = bigquery or bq
    checked = preflight(candidate, check=True, client=client, bigquery=bigquery)
    if checked["status"] != "INCREMENTAL_LAB_FIRST_PROMOTION_READ_ONLY_PREFLIGHT_PASS":
        raise ValueError("First-promotion preflight failed")
    if check:
        return {**result, "status": "FIRST_LAB_PROMOTION_PREFLIGHT_PASS",
                "preflight_job_id": checked["stage_verification_job_id"]}

    config = bigquery.QueryJobConfig(
        use_legacy_sql=False, use_query_cache=False,
        query_parameters=[bigquery.ScalarQueryParameter(
            "affected_ocid", "STRING", plan["ocid"])],
        maximum_bytes_billed=MAX_BILLED_BYTES,
        job_timeout_ms=JOB_TIMEOUT_MS,
    )
    job = client.query(transaction_sql(spec), job_config=config, location=LOCATION)
    print(json.dumps({
        "transaction_job_id": job.job_id,
        "location": LOCATION,
        "retry_safe_without_inspection": False,
    }), flush=True)
    job.result(timeout=CLIENT_TIMEOUT_SECONDS)
    if job.error_result or job.errors:
        raise ValueError("Transaction job failed; inspect job state before retry")
    readback_id, verified = readback_lab(client, bigquery, rows, spec)
    return {
        **result,
        "status": "FIRST_LAB_PROMOTION_CONTENT_VERIFIED",
        "cloud_changes": True,
        "transaction_job_id": job.job_id,
        "readback_job_id": readback_id,
        "lab_content": verified,
        "note": "Only isolated incremental lab changed; reporting publication not authorized.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/incremental_analytical/ocds-h6vhtk-07c63d"))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.candidate_dir, check=args.check, execute=args.execute,
                             confirmation=args.confirm_scope), indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError, TimeoutError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "First lab promotion stopped; DO NOT retry blindly: "
                    + str(exc) + chr(10))


if __name__ == "__main__":
    main()
