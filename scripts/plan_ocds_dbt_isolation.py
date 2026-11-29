"""Propose an isolated OCDS v1 dbt interface without deploying dbt or BigQuery.

Verifies the local 2026 OCDS staged candidate and its immutable parent,
checks that the original 2025 dbt models still have their own sources,
then prints a separated, review-only design. This script never writes files,
runs dbt or contacts a cloud service.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.plan_ocds_warehouse_landing import EXPECTED, plan as preflight_plan


LANDING_DATASET = "procurement_ocds_landing_sandbox"
TRANSFORM_DATASET = "procurement_ocds_models_sandbox"
SOURCE_NAME = "procurement_ocds_v1_landing"
MODEL_PREFIX = "ocds_v1_"
LEGACY_DATASETS = frozenset({
    "procurement_raw", "procurement_dbt_dev", "procurement_analytics"
})
LEGACY_MODEL_FILES = (
    "models/staging/stg_procurement_main.sql",
    "models/intermediate/int_procurement_award_counts.sql",
    "models/marts/fact_procurement.sql",
    "models/marts/dim_buyer.sql",
)
LEGACY_SOURCE_FILE = "models/staging/_sources.yml"
SOURCE_TABLES = tuple(EXPECTED)


def validate_names(landing: str, transform: str, source: str) -> None:
    for label, name in (("landing", landing), ("transform", transform),
                        ("source", source)):
        if not name or not all(c.isalnum() or c == "_" for c in name):
            raise ValueError(f"Invalid {label} identifier: {name!r}")
    if landing == transform:
        raise ValueError("Landing and transformation datasets must be separate")
    if (landing in LEGACY_DATASETS or transform in LEGACY_DATASETS
            or source == "procurement_raw"):
        raise ValueError("Proposed OCDS identifiers overlap protected 2025 reporting")


def verify_legacy_boundary(repo: Path) -> dict:
    project = (repo / "dbt_project.yml").read_text(encoding="utf-8")
    sources = (repo / LEGACY_SOURCE_FILE).read_text(encoding="utf-8")
    if ('model-paths: ["models"]' not in project
            or "name: procurement_raw" not in sources
            or "main_2025" not in sources
            or "awards_2025" not in sources):
        raise ValueError("Original 2025 dbt model/source contract unexpectedly changed")
    for filename in LEGACY_MODEL_FILES:
        content = (repo / filename).read_text(encoding="utf-8")
        if not content.strip():
            raise ValueError(f"Existing 2025 model is empty: {filename}")
        if "ocds_v1" in content:
            raise ValueError(f"Legacy model unexpectedly references OCDS v1: {filename}")
    fact = (repo / "models/marts/fact_procurement.sql").read_text(encoding="utf-8")
    if "int_procurement_award_counts" not in fact:
        raise ValueError("Original fact model no longer follows 2025 award counting")
    if (repo / "models" / "ocds_v1").exists():
        raise ValueError("Found deployable OCDS models; review them separately")
    return {
        "existing_source_name": "procurement_raw",
        "original_source_tables": ["main_2025", "awards_2025"],
        "original_models_preserved": list(LEGACY_MODEL_FILES),
        "ocds_models_currently_in_dbt_model_path": False,
    }


def propose(repo: Path, candidate: Path, snapshot: Path) -> dict:
    """Return a validated proposed design; never materialize or deploy it."""
    validate_names(LANDING_DATASET, TRANSFORM_DATASET, SOURCE_NAME)
    preflight = preflight_plan(candidate, snapshot)
    if preflight.get("status") != "OCDS_WAREHOUSE_LANDING_PREFLIGHT_PASS":
        raise ValueError("Underlying 2026 landing preflight did not pass")
    legacy = verify_legacy_boundary(repo)
    source_tables = [
        {"source_name": SOURCE_NAME,
         "table": table,
         "dataset": LANDING_DATASET,
         "row_count": preflight["row_counts"][table],
         "primary_key": {
             "processes": ["ocid"],
             "release_events": ["ocid", "release_id"],
             "lots": ["ocid", "lot_id"],
             "awards": ["ocid", "award_id"],
             "contracts": ["ocid", "contract_id"],
             "parties": ["ocid", "party_id"],
             "award_supplier_links": ["ocid", "award_id", "supplier_id"],
             "award_lot_links": ["ocid", "award_id", "lot_id"],
         }[table],
         "amount_storage": "STRING" if table in
             ("processes", "lots", "awards", "contracts") else None}
        for table in SOURCE_TABLES
    ]
    model_names = [
        *(f"stg_{MODEL_PREFIX}{name}" for name in SOURCE_TABLES),
        "int_ocds_v1_award_coverage_by_process",
        "int_ocds_v1_contract_coverage_by_process",
        "fct_ocds_v1_process_observations",
        "fct_ocds_v1_record_quality",
    ]
    if len(model_names) != len(set(model_names)):
        raise ValueError("Duplicate proposed dbt model name")
    if any(name in ("fact_procurement", "dim_buyer",
                    "stg_procurement_main", "int_procurement_award_counts")
           for name in model_names):
        raise ValueError("Proposed model conflicts with existing 2025 dbt model")
    return {
        "status": "OCDS_DBT_ISOLATION_DESIGN_PASS",
        "mode": "offline-read-only",
        "saved": False,
        "cloud_changes": False,
        "source_compiled_sha256": preflight["source_compiled_sha256"],
        "candidate_manifest_sha256": preflight["candidate_manifest_sha256"],
        "sample_processes": preflight["row_counts"]["processes"],
        "sample_release_versions": preflight["row_counts"]["release_events"],
        "sample_entity_rows": preflight["total_rows"],
        "published_monetary_cells": preflight["non_null_published_monetary_values"],
        "numeric_cast_exceptions": preflight[
            "numeric_values_requiring_rounding_or_out_of_range"],
        "protected_2025_reporting": legacy,
        "proposed_separate_landing_dataset": LANDING_DATASET,
        "proposed_separate_transform_dataset": TRANSFORM_DATASET,
        "proposed_dbt_source_name": SOURCE_NAME,
        "proposed_source_tables": source_tables,
        "proposed_dbt_model_names": model_names,
        "deployment_status": "DESIGN_ONLY_NOT_DEPLOYED",
        "safe_first_metrics": [
            "distinct procurement processes by latest available tender status",
            "award and contract record counts at their own composite-key grains",
            "published amount presence and omission percentages by status",
            "distinct buyer count using latest compiled buyer identifier with caveats",
            "source-currency distribution and semantic quality flag counts",
        ],
        "prohibited_metric_assumptions": [
            "Do not call sums of published values actual paid spend",
            "Do not add tender estimates to lot estimates or contract amounts",
            "Do not add historical release versions as separate procurements",
            "Do not assume pending award means signed contract",
            "Do not coerce missing, withheld or nominal award amounts to zero",
            "Do not compare or sum different currencies without validated conversion",
            "Do not treat 434 sampled processes as the entire UK procurement market",
        ],
        "next_action": (
            "Design non-deployed dbt SQL and source definitions in a blueprint directory; "
            "do not activate dbt models or load BigQuery until a separate approved check."
        ),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo-root", type=Path, default=Path("."))
    p.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/analytical_staging/p0-p1-rows-1"))
    p.add_argument("--snapshot-dir", type=Path, default=Path(
        "local_sources/reconstructed/p0-p1-consolidated-1"))
    args = p.parse_args()
    try:
        print(json.dumps(propose(args.repo_root, args.candidate_dir,
                                 args.snapshot_dir), indent=2))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        p.exit(1, f"OCDS dbt isolation design failed: {exc}\n")


if __name__ == "__main__":
    main()
