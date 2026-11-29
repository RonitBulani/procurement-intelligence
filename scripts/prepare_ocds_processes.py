"""Deterministically prepare OCDS process histories; optionally compile using ocdsmerge.

No network access. Reads existing SQLite in read-only mode. Dry-run by default.
Reference schema must be a local file for offline reproducibility.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path


def stable_json(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def release_order(release: dict) -> tuple[str, str]:
    return (str(release.get("date") or ""), release["id"])


def load_processes(database: Path) -> tuple[dict[str, list[dict]], list[dict]]:
    if not database.is_file():
        raise ValueError(f"SQLite database not found: {database}")
    groups = defaultdict(list)
    conflicts = []
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("SQLite foreign-key check failed")
        rows = db.execute(
            "SELECT ocid, release_id, payload_sha256, payload_json "
            "FROM release_versions ORDER BY ocid, release_id, payload_sha256"
        )
        by_identity = defaultdict(list)
        for ocid, release_id, digest, payload in rows:
            value = json.loads(payload)
            canonical = json.dumps(value, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":")).encode("utf-8")
            if (not isinstance(value, dict)
                    or value.get("ocid") != ocid or value.get("id") != release_id
                    or hashlib.sha256(canonical).hexdigest() != digest):
                raise ValueError(f"Release payload identity/hash mismatch: {ocid}/{release_id}")
            by_identity[(ocid, release_id)].append((digest, value))
    conflict_ocids = set()
    for (ocid, release_id), versions in by_identity.items():
        if len(versions) > 1:
            conflict_ocids.add(ocid)
            conflicts.append({"ocid": ocid, "release_id": release_id,
                              "payload_hashes": sorted(digest for digest, _ in versions)})
        else:
            groups[ocid].append(versions[0][1])
    for ocid in conflict_ocids:
        groups.pop(ocid, None)
    return {ocid: sorted(releases, key=release_order)
            for ocid, releases in sorted(groups.items())}, conflicts


def prepare_manifest(groups: dict[str, list[dict]], conflicts: list[dict]) -> dict:
    packages = [{"ocid": ocid, "releases": releases}
                for ocid, releases in sorted(groups.items())]
    digest = hashlib.sha256(stable_json(packages)).hexdigest()
    return {
        "processes_ready": len(packages),
        "releases_ready": sum(len(package["releases"]) for package in packages),
        "processes_quarantined": len({item["ocid"] for item in conflicts}),
        "conflicting_release_identities": len(conflicts),
        "prepared_sha256": digest,
        "note": "An observed release history is not necessarily a complete lifetime "
                "history. Conflicting versions are quarantined rather than silently resolved.",
    }


def compile_groups(groups: dict[str, list[dict]], schema_path: Path) -> list[dict]:
    if not schema_path.is_file():
        raise ValueError("Compilation requires a local, version-controlled OCDS schema")
    try:
        import ocdsmerge
    except ImportError as exc:
        raise ValueError("Install pinned dependency: pip install ocdsmerge==0.8.0") from exc
    merger = ocdsmerge.Merger(schema=str(schema_path.resolve()))
    result = []
    for ocid, releases in sorted(groups.items()):
        compiled = merger.create_compiled_release(releases)
        if not isinstance(compiled, dict) or compiled.get("ocid") != ocid:
            raise ValueError(f"Compiled process has unexpected OCID: {ocid}")
        result.append({"ocid": ocid, "release_count": len(releases),
                       "compiled_release": compiled})
    return result


def prepare(database: Path, output_dir: Path | None = None,
            schema: Path | None = None, execute: bool = False) -> dict:
    groups, conflicts = load_processes(database)
    report = prepare_manifest(groups, conflicts)
    report["mode"] = "dry-run" if not execute else "execute"
    if not execute:
        return report
    if output_dir is None:
        raise ValueError("Provide --output-dir with --execute")
    if schema is None:
        raise ValueError("Provide --schema with --execute for standards-based compilation")
    # Compile before creating any output directory, avoiding half-written results.
    compiled = compile_groups(groups, schema)
    prepared = [{"ocid": ocid, "releases": releases}
                for ocid, releases in sorted(groups.items())]
    schema_hash = hashlib.sha256(schema.read_bytes()).hexdigest()
    report["schema_sha256"] = schema_hash
    report["compiler"] = "ocdsmerge==0.8.0"
    report["compiled_processes"] = len(compiled)
    report["compiled_sha256"] = hashlib.sha256(stable_json(compiled)).hexdigest()
    output_dir.mkdir(parents=True, exist_ok=False)
    files = {
        "prepared-processes.json": prepared,
        "compiled-processes.json": compiled,
        "quarantined-conflicts.json": conflicts,
        "manifest.json": report,
    }
    for filename, content in files.items():
        with (output_dir / filename).open("xb") as handle:
            handle.write(stable_json(content))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path,
                        default=Path("local_sources") / "ocds_releases.sqlite")
    parser.add_argument("--schema", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        report = prepare(args.database, args.output_dir, args.schema, args.execute)
        print(json.dumps(report, indent=2))
    except (ValueError, OSError, sqlite3.Error, TypeError,
            json.JSONDecodeError) as exc:
        parser.exit(1, f"Process reconstruction failed: {exc}\n")


if __name__ == "__main__":
    main()
