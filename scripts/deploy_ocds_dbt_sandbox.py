"""Guarded OCDS v1 dbt deployment for separately approved sandbox views.

Modes:
    (no flags): offline integrity check
    --check: read-only cloud metadata check
    --execute --confirm-scope DEPLOY_12_OCDS_VIEWS_AND_28_TESTS:
        approved view creation, tests, and 2 live reference comparisons.

Never enables billing, edits existing 2025 datasets, installs packages, or uses shell=True.
A dbt failure may leave partial views: STOP and inspect; never blindly rerun.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import yaml

from scripts.audit_ocds_dbt_blueprint import MODELS, TABLES
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.plan_ocds_bigquery_landing_load import PROJECT, LOCATION, LANDING, TRANSFORM
from scripts.prepare_ocds_dbt_sandbox import (
    OUTPUT, MAX_BYTES_BILLED, PROJECT_NAME, plan_standalone, sha,
)
from scripts.plan_ocds_warehouse_landing import plan as warehouse_preflight
from scripts.reconcile_ocds_dbt_marts_offline import mart_reference, read_rows, fingerprint

APPROVAL_PHRASE = "DEPLOY_12_OCDS_VIEWS_AND_28_TESTS"
DEFAULT_TABLE_EXPIRATION_MS = 5_184_000_000
EXPECTED_ROWS = {
    "processes": 434, "release_events": 554, "lots": 532,
    "awards": 439, "contracts": 238, "parties": 1137,
    "award_supplier_links": 651, "award_lot_links": 413,
}
MARTS = {
    "fct_ocds_v1_process_observations": "process_observations",
    "fct_ocds_v1_record_quality": "record_quality",
}


def verify_local(repo: Path, project_dir: Path, blueprint: Path,
                 candidate: Path, snapshot: Path) -> tuple[dict, dict, dict]:
    """Check saved artifacts byte-for-byte against the reviewed blueprint and source."""
    repo = repo.resolve()
    if project_dir.is_symlink() or (repo / OUTPUT).is_symlink():
        raise ValueError("Symlinked dbt project path is not permitted")
    project_dir = project_dir.resolve()
    if project_dir != (repo / OUTPUT).resolve():
        raise ValueError("Unexpected dbt project path: refusing execution")
    if not project_dir.is_dir():
        raise ValueError("Standalone dbt project is missing")
    if any(path.is_symlink() for path in project_dir.rglob("*")):
        raise ValueError("Unexpected symlink in prepared dbt project")

    plan, approved_files = plan_standalone(repo, blueprint, candidate, snapshot)
    saved = json.loads((project_dir / "sandbox-local-plan.json").read_bytes())
    if saved != {**plan, "saved": True, "mode": "prepared-local-only"}:
        raise ValueError("Saved plan no longer matches audited blueprint")

    permitted_generated_dirs = {"target", "logs", "dbt_packages"}
    actual_files = {
        path.relative_to(project_dir).as_posix()
        for path in project_dir.rglob("*") if path.is_file()
        and not set(path.relative_to(project_dir).parts) & permitted_generated_dirs
    }
    if actual_files != set(approved_files) | {"sandbox-local-plan.json"}:
        raise ValueError("Unexpected file added or missing in prepared dbt project")
    for name, expected in approved_files.items():
        if (project_dir / name).read_bytes() != expected:
            raise ValueError("Prepared artifact changed: " + name)
        if sha(expected) != plan["file_sha256"][name]:
            raise ValueError("Prepared artifact hash mismatch: " + name)

    profile = yaml.safe_load(approved_files["profiles.yml"])[PROJECT_NAME]["outputs"]["sandbox"]
    if (profile["type"] != "bigquery" or profile["method"] != "oauth"
            or profile["project"] != PROJECT or profile["dataset"] != TRANSFORM
            or profile["location"] != LOCATION or profile["threads"] != 1
            or profile["maximum_bytes_billed"] != 100_000_000
            or MAX_BYTES_BILLED != 100_000_000):
        raise ValueError("Unapproved dbt BigQuery destination or resource limit")

    check = warehouse_preflight(candidate, snapshot)
    if check["row_counts"] != EXPECTED_ROWS:
        raise ValueError("Landing source fingerprint/grain no longer matches approval")
    reference = mart_reference({
        name: read_rows(candidate / (name + ".jsonl"))
        for name in ("processes", "awards", "contracts")
    })
    if any(len(reference[label]) != 434 for label in MARTS.values()):
        raise ValueError("Expected 434 records in both offline reference marts")

    manifest_file = project_dir / "target" / "manifest.json"
    if not manifest_file.exists():
        raise ValueError("Missing dbt parse manifest: run dbt parse first")
    manifest = json.loads(manifest_file.read_bytes())
    if not str(manifest.get("metadata", {}).get("dbt_version", "")).startswith("1.12."):
        raise ValueError("Parsed manifest dbt version differs from approved 1.12")
    nodes = manifest.get("nodes", {})
    models = {uid: node for uid, node in nodes.items()
              if node.get("resource_type") == "model"}
    tests = {uid: node for uid, node in nodes.items()
             if node.get("resource_type") == "test"}
    sources = list(manifest.get("sources", {}).values())
    if (len(models) != 12 or {node["name"] for node in models.values()} != set(MODELS)
            or len(tests) != 28 or len(sources) != 8
            or {(s.get("source_name"), s.get("name")) for s in sources}
            != {("procurement_ocds_v1_landing", t) for t in TABLES}):
        raise ValueError("dbt manifest model/test/source inventory differs from approval")
    for node in models.values():
        if (node.get("package_name") != PROJECT_NAME
                or node.get("config", {}).get("materialized") != "view"
                or node.get("database") != PROJECT or node.get("schema") != TRANSFORM):
            raise ValueError("dbt model would write outside the approved view dataset")
    if any(s.get("database") != PROJECT or s.get("schema") != LANDING for s in sources):
        raise ValueError("dbt source would read outside the approved landing dataset")
    if any(node.get("package_name") != PROJECT_NAME for node in tests.values()):
        raise ValueError("Unapproved dbt test package")
    return manifest, reference, plan


def inspect_cloud(client) -> dict:
    """Metadata-only preflight; no SQL queries."""
    if client.project != PROJECT:
        raise ValueError("Authenticated BigQuery client points at the wrong project")
    landing, model_ds = (client.get_dataset(f"{PROJECT}.{dataset}")
                         for dataset in (LANDING, TRANSFORM))
    for ds, name in ((landing, LANDING), (model_ds, TRANSFORM)):
        if (ds.project != PROJECT or ds.dataset_id != name
                or ds.location.lower() != LOCATION
                or ds.default_table_expiration_ms != DEFAULT_TABLE_EXPIRATION_MS):
            raise ValueError("Dataset identity, region or expiration changed: " + name)
    inventory = {t.table_id: t for t in client.list_tables(landing.reference)}
    if set(inventory) != set(TABLES):
        raise ValueError("Landing table list differs from the eight approved sources")
    for name in TABLES:
        if inventory[name].table_type != "TABLE":
            raise ValueError("Non-table landing object: " + name)
        meta = client.get_table(f"{PROJECT}.{LANDING}.{name}")
        if meta.num_rows != EXPECTED_ROWS[name]:
            raise ValueError("Landing metadata row count changed: " + name)
    if list(client.list_tables(model_ds.reference)):
        raise ValueError("Models dataset is no longer empty; no replacement is authorized")
    return {"source_tables": 8, "source_rows": 4398, "destination_objects": 0}


def verify_artifact_results(project_dir: Path, manifest: dict, kind: str) -> int:
    """Do not accept dbt exit code alone: require every expected node to pass."""
    expected_ids = {
        uid for uid, node in manifest["nodes"].items()
        if node.get("resource_type") == kind
    }
    if len(expected_ids) != (12 if kind == "model" else 28):
        raise ValueError("Unexpected expected dbt node inventory")
    results = json.loads((project_dir / "target" / "run_results.json").read_bytes())
    rows = results.get("results", [])
    actual_ids = [r.get("unique_id") for r in rows]
    if len(rows) != len(expected_ids) or set(actual_ids) != expected_ids:
        raise ValueError("Not every approved dbt node was actually executed")
    successful = "success" if kind == "model" else "pass"
    for row in rows:
        if row.get("status") != successful:
            raise ValueError("dbt node failed or warned: " + str(row.get("unique_id")))
        if kind == "test" and row.get("failures") not in (0, None):
            raise ValueError("dbt test returned failures: " + str(row.get("unique_id")))
    return len(rows)


def run_dbt(project_dir: Path, action: str) -> None:
    """Fixed, parameter-free dbt invocation; never shell=True or user SQL."""
    if action not in {"run", "test"}:
        raise ValueError("Unsupported dbt action")
    executable = shutil.which("dbt")
    if not executable:
        raise ValueError("dbt is missing from current virtual environment")
    env = os.environ.copy()
    env["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
    env["DO_NOT_TRACK"] = "1"
    env["DBT_PROFILES_DIR"] = str(project_dir)
    env["DBT_PROJECT_DIR"] = str(project_dir)
    env["DBT_TARGET_PATH"] = str(project_dir / "target")
    env["DBT_LOG_PATH"] = str(project_dir / "logs")
    cmd = [executable, action, "--fail-fast", "--no-partial-parse",
           "--project-dir", str(project_dir),
           "--profiles-dir", str(project_dir)]
    completed = subprocess.run(cmd, cwd=project_dir, env=env, check=False, timeout=900)
    if completed.returncode:
        raise ValueError(f"dbt {action} failed (exit {completed.returncode}); "
                         "inspect partially created views; DO NOT rerun --execute")


def inspect_created_views(client) -> int:
    dataset = client.get_dataset(f"{PROJECT}.{TRANSFORM}")
    found = {t.table_id: t for t in client.list_tables(dataset.reference)}
    if set(found) != set(MODELS) or any(t.table_type != "VIEW" for t in found.values()):
        raise ValueError("Actual deployed objects differ from the 12 approved views")
    return len(found)


def normalize_row(row: dict) -> dict:
    normalized = {}
    for key, value in row.items():
        if isinstance(value, datetime):
            if value.tzinfo is None:
                raise ValueError("Timezone missing from warehouse timestamp")
            value = value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        normalized[key] = value
    return normalized


def verify_live_marts(client, bigquery, reference: dict) -> dict:
    verified = {}
    for view, label in MARTS.items():
        query = f"SELECT * FROM {chr(96)}{PROJECT}.{TRANSFORM}.{view}{chr(96)} ORDER BY ocid"
        dry = client.query(query, location=LOCATION, job_config=bigquery.QueryJobConfig(
            dry_run=True, use_query_cache=False,
            maximum_bytes_billed=MAX_BYTES_BILLED,
        ))
        estimate = dry.total_bytes_processed
        if estimate is None or estimate > MAX_BYTES_BILLED:
            raise ValueError("Query dry run exceeds approved byte limit: " + view)
        job = client.query(query, location=LOCATION, job_config=bigquery.QueryJobConfig(
            use_query_cache=False, maximum_bytes_billed=MAX_BYTES_BILLED,
        ))
        actual = [normalize_row(dict(r.items())) for r in job.result()]
        expected = reference[label]
        if actual != expected:
            raise ValueError("BigQuery result does not match Python reference: " + view)
        fp = fingerprint(actual)
        if fp != fingerprint(expected):
            raise ValueError("Reference fingerprint mismatch: " + view)
        verified[label] = {"rows": len(actual), "sha256": fp, "job_id": job.job_id}
        print(json.dumps({"verified_mart": {label: verified[label]}}), flush=True)
    return verified


def process(mode: str, repo: Path, blueprint: Path, candidate: Path,
            snapshot: Path, project_dir: Path, confirmation: str = "",
            *, client=None, bigquery=None) -> dict:
    manifest, reference, _ = verify_local(
        repo, project_dir, blueprint, candidate, snapshot)
    if mode == "offline":
        return {"status": "LOCAL_DBT_DEPLOYMENT_REVIEW_PASS", "cloud_changes": False}
    check_billing_disabled(PROJECT)
    if client is None:
        from google.cloud import bigquery as google_bigquery
        bigquery = google_bigquery
        client = bigquery.Client(project=PROJECT)
    inventory = inspect_cloud(client)
    if mode == "check":
        return {"status": "LIVE_DBT_PREFLIGHT_PASS", "cloud_changes": False, **inventory}
    if mode != "execute" or confirmation != APPROVAL_PHRASE:
        raise ValueError("Explicit execution scope confirmation is required")
    if bigquery is None:
        from google.cloud import bigquery as bigquery

    project_dir = project_dir.resolve()
    check_billing_disabled(PROJECT)
    inspect_cloud(client)  # narrow the non-atomic window before DDL
    run_dbt(project_dir, "run")
    verify_artifact_results(project_dir, manifest, "model")
    count = inspect_created_views(client)
    check_billing_disabled(PROJECT)
    run_dbt(project_dir, "test")
    test_count = verify_artifact_results(project_dir, manifest, "test")
    verified = verify_live_marts(client, bigquery, reference)
    return {"status": "OCDS_DBT_DEPLOYMENT_VERIFIED", "views": count,
            "tests": test_count, "marts": verified, "billing_changed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope", default="")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--blueprint", type=Path, default=Path("blueprints/ocds_v1_dbt"))
    parser.add_argument("--candidate", type=Path, default=Path("local_sources/analytical_staging/p0-p1-rows-1"))
    parser.add_argument("--snapshot", type=Path, default=Path("local_sources/reconstructed/p0-p1-consolidated-1"))
    parser.add_argument("--project-dir", type=Path, default=OUTPUT)
    args = parser.parse_args()
    mode = "execute" if args.execute else "check" if args.check else "offline"
    try:
        result = process(mode, args.repo_root, args.blueprint, args.candidate,
                         args.snapshot, args.project_dir, args.confirm_scope)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError,
            json.JSONDecodeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, "OCDS dbt deployment stopped: " + str(error) + "\n")


if __name__ == "__main__":
    main()
