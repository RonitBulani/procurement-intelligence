"""Audit real observed OCDS histories without writing compiled procurement records.

Reads the existing SQLite file in read-only mode, verifies the local schema
artifact and pinned compiler, then compiles twice using independent mergers.
A PASS means local compilation and repeatability, NOT complete source history.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from collections import Counter
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from scripts.prepare_ocds_processes import load_processes, prepare_manifest, stable_json
from scripts.smoke_test_ocds_compiler import verify_schema_artifact


def content_hash(value) -> str:
    return hashlib.sha256(stable_json(value)).hexdigest()


def ordering_problem(releases: list[dict]) -> str | None:
    """Detect time-zone offsets for which lexical order is not chronological."""
    dates = []
    for release in releases:
        raw = release.get("date")
        if not isinstance(raw, str):
            return "Missing or non-string release date"
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return "Unparseable release date"
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return "Release date lacks timezone information"
        dates.append(parsed)
    if dates != sorted(dates):
        return "Lexical release ordering differs from chronological ordering"
    return None


def check_compiled_process(compiled: object, ocid: str) -> None:
    if not isinstance(compiled, dict) or compiled.get("ocid") != ocid:
        raise ValueError("Compiler returned a non-object or mismatched OCID")
    if compiled.get("tag") != ["compiled"]:
        raise ValueError("Compiler returned unexpected tag, not a compiled release")
    for section in ("awards", "contracts", "parties"):
        if section not in compiled:
            continue
        items = compiled[section]
        if not isinstance(items, list):
            raise ValueError(f"Compiled {section} is not an array")
        keys = [json.dumps(item.get("id"), sort_keys=True) for item in items
                if isinstance(item, dict) and item.get("id") is not None]
        if any(not isinstance(item, dict) for item in items):
            raise ValueError(f"Compiled {section} has a non-object element")
        if len(keys) != len(set(keys)):
            raise ValueError(f"Compiled {section} contains duplicate stable IDs")


def audit_real_compilation(database: Path, schema: Path, compiler_factory=None) -> dict:
    provenance = verify_schema_artifact(schema)
    groups, conflicts = load_processes(database)
    prepared = prepare_manifest(groups, conflicts)
    try:
        installed = version("ocdsmerge")
    except PackageNotFoundError as exc:
        raise ValueError("Install compiler: python -m pip install ocdsmerge==0.8.0") from exc
    if installed != "0.8.0":
        raise ValueError(f"Unexpected compiler version: {installed}")

    if compiler_factory is None:
        import ocdsmerge
        compiler_factory = lambda: ocdsmerge.Merger(schema=str(schema.resolve()))

    ordering_warnings = [
        {"ocid": ocid, "reason": issue}
        for ocid, releases in groups.items()
        if (issue := ordering_problem(releases)) is not None
    ]
    # Not safe to reconstruct processes whose release order might be wrong.
    excluded = {entry["ocid"] for entry in ordering_warnings}
    observed = {ocid: releases for ocid, releases in groups.items()
                if ocid not in excluded}
    results_by_run = []
    errors = []
    for run in (1, 2):
        compiler = compiler_factory()
        result = []
        for ocid, releases in observed.items():
            original_sha = content_hash(releases)
            try:
                compiled = compiler.create_compiled_release(copy.deepcopy(releases))
                check_compiled_process(compiled, ocid)
                if content_hash(releases) != original_sha:
                    raise ValueError("Input releases were unexpectedly modified")
                result.append({"ocid": ocid, "compiled_release": compiled})
            except Exception as exc:
                errors.append({
                    "run": run, "ocid": ocid,
                    "exception": type(exc).__name__,
                    "message": str(exc)[:240],
                })
        results_by_run.append(result)
    hashes = [content_hash(result) for result in results_by_run]
    same_processes = (
        [item["ocid"] for item in results_by_run[0]]
        == [item["ocid"] for item in results_by_run[1]]
    )
    stable = hashes[0] == hashes[1] and same_processes
    status = "PASS" if not conflicts and not ordering_warnings and not errors and stable else "REVIEW_REQUIRED"
    return {
        "status": status, "mode": "read-only-real-data-audit",
        "compiler": f"ocdsmerge=={installed}",
        **provenance,
        **prepared,
        "histories_with_one_release": sum(len(v) == 1 for v in groups.values()),
        "histories_with_multiple_releases": sum(len(v) > 1 for v in groups.values()),
        "ordering_warnings": len(ordering_warnings),
        "ordering_samples": ordering_warnings[:10],
        "processes_compiled_run_1": len(results_by_run[0]),
        "processes_compiled_run_2": len(results_by_run[1]),
        "compilation_errors": len(errors),
        "error_samples": errors[:20],
        "compiled_sha256_run_1": hashes[0],
        "compiled_sha256_run_2": hashes[1],
        "repeatable": stable,
        "note": "No reconstructed data saved. PASS confirms only in-memory merge success "
                "and repeatability of these observed histories. Prior releases may be missing.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path,
                        default=Path("local_sources") / "ocds_releases.sqlite")
    parser.add_argument("--schema", type=Path,
                        default=Path("local_sources") / "schemas"
                        / "verified-release-schema-1" / "release-schema.json")
    args = parser.parse_args()
    try:
        report = audit_real_compilation(args.database, args.schema)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report["status"] != "PASS":
            parser.exit(1, "Real process audit requires review; no outputs written.\n")
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Real process audit failed: {exc}\n")


if __name__ == "__main__":
    main()
