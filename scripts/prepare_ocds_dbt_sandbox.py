"""Prepare a standalone, offline-only OCDS dbt project targeting approved sandbox datasets.

Never connects to BigQuery, builds views, enables billing, or modifies the 2025
project. --prepare creates one new, non-overwriting, gitignored local directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

from scripts.audit_ocds_dbt_blueprint import audit, MODELS, TABLES
from scripts.plan_ocds_bigquery_landing_load import (
    PROJECT, LOCATION, LANDING, TRANSFORM,
)

OUTPUT = Path("local_sources/dbt_live_sandbox/ocds-v1-1")
PROJECT_NAME = "ocds_v1_sandbox_only"
MAX_BYTES_BILLED = 100_000_000
SOURCE_PLACEHOLDER = "database: \"{{ env_var('OCDS_SANDBOX_PROJECT', target.project) }}\""


def canonical_json(value: dict) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plan_standalone(repo: Path, blueprint: Path, candidate: Path, snapshot: Path):
    """Audit immutable model blueprint and generate only an isolated local project."""
    repo = repo.resolve()
    result = audit(repo, blueprint, candidate, snapshot)
    if (result["status"] != "OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS"
            or result["dbt_deployed"] is not False
            or result["models"] != 12 or result["landing_sources"] != 8
            or result["custom_sql_tests"] != 11):
        raise ValueError("Source dbt blueprint validation failed")
    folder = (repo / blueprint).resolve()
    files = {}
    for path in sorted((folder / "models").glob("*.sql")):
        if path.stem not in MODELS:
            raise ValueError("Unapproved model name: " + path.name)
        files["models/" + path.name] = path.read_bytes()
    for path in sorted((folder / "tests").glob("*.sql")):
        files["tests/" + path.name] = path.read_bytes()
    if len([p for p in files if p.startswith("models/")]) != 12:
        raise ValueError("Expected twelve isolated dbt views")
    if len([p for p in files if p.startswith("tests/")]) != 11:
        raise ValueError("Expected eleven singular dbt tests")
    files["models/models.yml"] = (folder / "models.yml").read_bytes()

    original_source = (folder / "sources.yml").read_text(encoding="utf-8")
    if original_source.count(SOURCE_PLACEHOLDER) != 1:
        raise ValueError("Unexpected source project routing; refusing unsafe dbt project")
    source = original_source.replace(
        SOURCE_PLACEHOLDER, f'database: "{PROJECT}"',
    )
    if f"schema: {LANDING}" not in source:
        raise ValueError("Unexpected landing dataset routing")
    files["models/sources.yml"] = source.encode("utf-8")

    files["dbt_project.yml"] = (
        f"name: {PROJECT_NAME}\n"
        "version: '1.0.0'\nconfig-version: 2\n"
        f"profile: {PROJECT_NAME}\n"
        "model-paths: ['models']\ntest-paths: ['tests']\n"
        f"models:\n  {PROJECT_NAME}:\n    +materialized: view\n"
    ).encode("utf-8")
    files["profiles.yml"] = (
        f"{PROJECT_NAME}:\n  target: sandbox\n  outputs:\n    sandbox:\n"
        "      type: bigquery\n      method: oauth\n"
        f"      project: {PROJECT}\n      dataset: {TRANSFORM}\n"
        f"      location: {LOCATION}\n      threads: 1\n"
        f"      maximum_bytes_billed: {MAX_BYTES_BILLED}\n"
    ).encode("utf-8")
    inventory = {name: sha(raw) for name, raw in sorted(files.items())}
    plan = {
        "status": "OCDS_ISOLATED_DBT_SANDBOX_PLAN_PASS",
        "mode": "offline-only",
        "project": PROJECT,
        "landing_dataset": LANDING,
        "models_dataset": TRANSFORM,
        "location": LOCATION,
        "models": len(MODELS),
        "landing_sources": len(TABLES),
        "singular_tests": 11,
        "materialization": "view",
        "max_bytes_billed_per_query": MAX_BYTES_BILLED,
        "source_compiled_sha256": result["source_compiled_sha256"],
        "file_sha256": inventory,
        "saved": False,
        "cloud_connected": False,
        "dbt_build_authorized": False,
        "cloud_changes": False,
    }
    return plan, files


def save_standalone(plan: dict, files: dict[str, bytes], output: Path, repo: Path):
    """Only create a new directory inside local_sources; never overwrite."""
    output = output.resolve()
    permitted = (repo.resolve() / "local_sources" / "dbt_live_sandbox").resolve()
    if not output.is_relative_to(permitted) or output == permitted:
        raise ValueError("Output must be a child of local_sources/dbt_live_sandbox")
    if output.exists():
        raise ValueError("Refusing to overwrite existing local dbt project: " + str(output))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-standalone-", dir=output.parent) as temp:
        root = Path(temp)
        for name, payload in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        saved = {**plan, "saved": True, "mode": "prepared-local-only"}
        (root / "sandbox-local-plan.json").write_bytes(canonical_json(saved))
        if output.exists():
            raise ValueError("Destination appeared concurrently: " + str(output))
        os.rename(root, output)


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
                   help="Create standalone gitignored project locally, without cloud access")
    opts = p.parse_args()
    try:
        plan, files = plan_standalone(opts.repo_root, opts.blueprint,
                                      opts.candidate, opts.snapshot)
        if opts.prepare:
            save_standalone(plan, files, opts.output, opts.repo_root)
            plan = {**plan, "saved": True, "mode": "prepared-local-only",
                    "output_dir": str(opts.output)}
        print(json.dumps(plan, indent=2))
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as err:
        p.exit(1, "OCDS standalone dbt preparation failed: " + str(err) + "\n")


if __name__ == "__main__":
    main()
