"""Validate an inactive OCDS dbt blueprint with a real, disposable dbt parse.

No cloud access: dbt parse uses a synthetic local profile and cannot build
or execute SQL. Only temporary filesystem artifacts are created/deleted.
"""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from scripts.audit_ocds_dbt_blueprint import audit, MODELS, TABLES

TESTS = {f"assert_stg_ocds_v1_{x}_composite_key" for x in
         ("release_events", "lots", "awards", "contracts", "parties",
          "award_supplier_links", "award_lot_links")}
TESTS |= {"assert_ocds_v1_award_lot_fk", "assert_ocds_v1_award_supplier_fk",
          "assert_ocds_v1_contract_award_fk", "assert_ocds_v1_numeric_cast_coverage"}


def validate_manifest(document):
    if not str(document.get("metadata", {}).get("dbt_version", "")).startswith("1.12."):
        raise ValueError("Unpinned dbt version in parsed manifest")
    nodes = list(document.get("nodes", {}).values())
    models = [n for n in nodes if n.get("resource_type") == "model"]
    tests = [n for n in nodes if n.get("resource_type") == "test"]
    sources = list(document.get("sources", {}).values())
    if len(models) != 12 or {n["name"] for n in models} != set(MODELS):
        raise ValueError("Parsed model inventory differs from approved blueprint")
    if len(sources) != 8 or {(n["source_name"], n["name"]) for n in sources} != {
        ("procurement_ocds_v1_landing", t) for t in TABLES
    }:
        raise ValueError("Parsed source inventory differs from isolated landing")
    singular = [n for n in tests if str(n.get("original_file_path", ""))
                .replace("\\", "/").startswith("tests/")]
    if len(singular) != 11 or {n["name"] for n in singular} != TESTS:
        raise ValueError("dbt did not register all singular SQL tests")
    if any(n.get("package_name") != "ocds_v1_parse_only" for n in models + tests):
        raise ValueError("Unapproved parsed package")
    if any(n.get("config", {}).get("materialized") != "view" for n in models):
        raise ValueError("Unexpected model materialization")
    return {"dbt_version": document["metadata"]["dbt_version"],
            "models": len(models), "landing_sources": len(sources),
            "singular_sql_tests": len(singular),
            "generic_tests": len(tests) - len(singular)}


def make_scratch(blueprint, folder):
    (folder / "models").mkdir()
    (folder / "tests").mkdir()
    for file in (blueprint / "models").glob("*.sql"):
        shutil.copyfile(file, folder / "models" / file.name)
    for file in (blueprint / "tests").glob("*.sql"):
        shutil.copyfile(file, folder / "tests" / file.name)
    for name in ("models.yml", "sources.yml"):
        shutil.copyfile(blueprint / name, folder / "models" / name)
    (folder / "dbt_project.yml").write_text(
        "name: ocds_v1_parse_only\nversion: '1.0.0'\nconfig-version: 2\n"
        "profile: ocds_v1_parse_only\nmodel-paths: ['models']\n"
        "test-paths: ['tests']\n", encoding="utf-8")
    (folder / "profiles.yml").write_text(
        "ocds_v1_parse_only:\n  target: dummy\n  outputs:\n"
        "    dummy:\n      type: bigquery\n      method: oauth\n"
        "      project: syntax-only-no-live-project\n"
        "      dataset: syntax_only\n      threads: 1\n"
        "      location: EU\n", encoding="utf-8")


def run_parse(repo, blueprint, candidate, snapshot, *, command=None, runner=None):
    repo = repo.resolve()
    report = audit(repo, blueprint, candidate, snapshot)
    if report["status"] != "OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS":
        raise ValueError("Required static blueprint audit failed")
    command = command or shutil.which("dbt")
    if not command:
        raise ValueError("dbt executable not found in the active virtual environment")
    runner = subprocess.run if runner is None else runner
    with tempfile.TemporaryDirectory(prefix="ocds-blueprint-parse-") as temp_dir:
        folder = Path(temp_dir)
        make_scratch((repo / blueprint).resolve(), folder)
        env = os.environ.copy()
        env.update({
            "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
            "DO_NOT_TRACK": "1",
            "OCDS_SANDBOX_PROJECT": "syntax-only-no-live-project",
            "DBT_TARGET_PATH": str(folder / "target"),
            "DBT_LOG_PATH": str(folder / "logs"),
        })
        result = runner(
            [command, "parse", "--no-partial-parse",
             "--project-dir", str(folder), "--profiles-dir", str(folder)],
            cwd=folder, env=env, text=True, capture_output=True,
            timeout=120, check=False
        )
        if result.returncode:
            raise ValueError("dbt parse failed: " +
                             (result.stdout + "\n" + result.stderr)[-4000:])
        path = folder / "target" / "manifest.json"
        if not path.exists():
            raise ValueError("dbt parse did not create a manifest")
        summary = validate_manifest(json.loads(path.read_bytes()))
    return {
        "status": "OCDS_DISPOSABLE_DBT_PARSE_PASS",
        "mode": "offline-disposable-parse",
        "saved": False,
        "cloud_changes": False,
        "source_compiled_sha256": report["source_compiled_sha256"],
        "candidate_rows_reconciled": report["candidate_rows_reconciled"],
        **summary,
        "caveat": "dbt parsed project structure but did not execute or compile BigQuery SQL."
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--blueprint", type=Path, default=Path("blueprints/ocds_v1_dbt"))
    parser.add_argument("--candidate", type=Path, default=Path(
        "local_sources/analytical_staging/p0-p1-rows-1"))
    parser.add_argument("--snapshot", type=Path, default=Path(
        "local_sources/reconstructed/p0-p1-consolidated-1"))
    args = parser.parse_args()
    try:
        print(json.dumps(run_parse(args.repo_root, args.blueprint, args.candidate,
                                   args.snapshot), indent=2))
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError,
            subprocess.TimeoutExpired) as e:
        parser.exit(1, f"Disposable dbt parse failed: {e}\n")


if __name__ == "__main__":
    main()
