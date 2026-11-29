"""Offline, fail-closed change gate for a future OCDS BigQuery sandbox pilot.

NEVER connects to Google Cloud, uses credentials, creates cloud resources,
compiles dbt or authorizes deployment. Rechecks immutable source files, the
local SQL rehearsal and protected 2025/dbt separation.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.plan_ocds_dbt_isolation import propose
from scripts.rehearse_ocds_dbt_sql_offline import rehearse

EXPECTED_TABLES = (
    "processes", "release_events", "lots", "awards", "contracts",
    "parties", "award_supplier_links", "award_lot_links",
)
EXPECTED_MARTS = (
    "fct_ocds_v1_process_observations", "fct_ocds_v1_record_quality",
)


def plan_change_gate(repo: Path, blueprint: Path, candidate: Path, snapshot: Path) -> dict:
    """Recheck local evidence, then describe UNAPPROVED cloud decisions."""
    repo = repo.resolve()
    # Both validators recheck data and blueprint fingerprints and reject
    # protected 2025 reporting references. Neither writes to cloud resources.
    design = propose(repo, candidate, snapshot)
    rehearsal = rehearse(repo, blueprint, candidate, snapshot)
    if design.get("status") != "OCDS_DBT_ISOLATION_DESIGN_PASS":
        raise ValueError("Isolated dbt design is not validated")
    if rehearsal.get("status") != "OCDS_SQLITE_LOGIC_REHEARSAL_PASS":
        raise ValueError("Offline SQL rehearsal is not validated")
    if design.get("saved") is not False or rehearsal.get("saved") is not False:
        raise ValueError("An input validation unexpectedly performed a write")
    if design.get("cloud_changes") is not False or rehearsal.get("cloud_changes") is not False:
        raise ValueError("An input validation unexpectedly changed cloud resources")
    if rehearsal.get("bigquery_sql_executed") is not False:
        raise ValueError("An input validation claims BigQuery SQL was executed")
    if design["source_compiled_sha256"] != rehearsal["source_compiled_sha256"]:
        raise ValueError("Compiled snapshot fingerprint disagreement")
    if design["candidate_manifest_sha256"] != rehearsal["candidate_manifest_sha256"]:
        raise ValueError("Analytical candidate manifest fingerprint disagreement")

    counts = rehearsal["landing_row_counts"]
    expected_counts = {x["table"]: x["row_count"] for x in design["proposed_source_tables"]}
    if set(counts) != set(EXPECTED_TABLES) or counts != expected_counts:
        raise ValueError("Eight landing tables do not reconcile to approved design")
    if design["sample_entity_rows"] != sum(counts.values()):
        raise ValueError("Source analytical entity count mismatch")
    for name in EXPECTED_MARTS:
        if rehearsal["model_row_counts"].get(name) != counts["processes"]:
            raise ValueError("Process-grain reporting model row count mismatch: " + name)
    if rehearsal["singular_sql_tests_passed"] != 11:
        raise ValueError("Offline SQL custom tests have not all passed")
    for key in ("process_observations", "record_quality"):
        value = rehearsal["rehearsed_python_equivalent_mart_sha256"].get(key)
        if (not isinstance(value, str) or len(value) != 64
                or any(c not in "0123456789abcdef" for c in value)):
            raise ValueError("Reference mart fingerprint unavailable: " + key)

    # Exact lengths of verified UTF-8 NDJSON files, NOT BigQuery billed bytes
    # or physical warehouse storage estimates.
    source_bytes = {}
    for name in EXPECTED_TABLES:
        size = (candidate / (name + ".jsonl")).stat().st_size
        if size <= 0:
            raise ValueError("Missing/empty source NDJSON file: " + name)
        source_bytes[name] = size

    landing = design["proposed_separate_landing_dataset"]
    models = design["proposed_separate_transform_dataset"]
    protected = ("procurement_raw", "procurement_analytics", "procurement_dbt_dev")
    if landing == models or landing in protected or models in protected:
        raise ValueError("Proposed cloud datasets overlap protected 2025 reporting")

    return {
        "status": "OCDS_BIGQUERY_SANDBOX_CHANGE_PLAN_PASS",
        "mode": "offline-read-only",
        "saved": False,
        "cloud_connected": False,
        "cloud_changes": False,
        "deployment_authorized": False,
        "current_phase": "planning_only_not_deployed",
        "source_compiled_sha256": design["source_compiled_sha256"],
        "candidate_manifest_sha256": design["candidate_manifest_sha256"],
        "source_rows_by_table": counts,
        "source_total_rows": sum(counts.values()),
        "source_ndjson_bytes_by_table": source_bytes,
        "source_ndjson_bytes_total": sum(source_bytes.values()),
        "local_model_views_rehearsed": len(rehearsal["model_row_counts"]),
        "local_sql_tests_passed": rehearsal["singular_sql_tests_passed"],
        "reference_mart_sha256": rehearsal["rehearsed_python_equivalent_mart_sha256"],
        "proposed_datasets_not_created": {
            "landing": landing, "transform": models,
        },
        "required_approvals_before_cloud_access": [
            "Explicit approval to access a named Google Cloud project and check billing status",
            "Confirm dataset location and compatibility with intended project",
            "Choose an isolated project or explicitly approve datasets in an existing project",
            "Verify IAM and organization permissions and current quota restrictions",
            "Verify sandbox/free-tier eligibility and expiry, or paid budget and per-query limits",
            "Approve data loading independently of read-only metadata and dry-run checks",
            "Approve live dbt compilation/build and specify reconciliation and cleanup policy",
        ],
        "future_sequence_not_executed": [
            "After approval, inspect project, datasets, location, quota and billing configuration",
            "Review explicit schemas and expected eight-table counts and hashes",
            "After separate approval, create new isolated landing/transform datasets",
            "Load into new non-overwriting tables and check types and row counts",
            "Dry-run approved queries with explicit maximum-bytes-billed limits",
            "Run dbt in an isolated project with only OCDS models and restricted permissions",
            "Compare process-level BigQuery outputs with independent 434-row Python references",
            "Document expiry, cleanup, reporting readiness and any actual cloud costs",
        ],
        "restrictions": [
            "No changes to 2025 procurement_raw, procurement_dbt_dev, procurement_analytics or Power BI",
            "Do not enable billing or assume a zero-cost deployment",
            "NDJSON bytes are not warehouse storage usage or query bytes billed",
            "Published monetary values are not paid expenditure even after SQL validation",
            "Do not merge into main before final project review",
        ],
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo-root", type=Path, default=Path("."))
    p.add_argument("--blueprint", type=Path, default=Path("blueprints/ocds_v1_dbt"))
    p.add_argument("--candidate", type=Path, default=Path(
        "local_sources/analytical_staging/p0-p1-rows-1"))
    p.add_argument("--snapshot", type=Path, default=Path(
        "local_sources/reconstructed/p0-p1-consolidated-1"))
    opts = p.parse_args()
    try:
        print(json.dumps(plan_change_gate(
            opts.repo_root, opts.blueprint, opts.candidate, opts.snapshot
        ), indent=2))
    except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as e:
        p.exit(1, "OCDS BigQuery sandbox change plan failed: " + str(e) + "\n")


if __name__ == "__main__":
    main()
