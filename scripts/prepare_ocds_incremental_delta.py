"""Prepare one publisher-reconciled OCDS process for a future isolated warehouse delta.

Reuses the pinned-schema merger and the existing grain-safe analytical projector.
Dry-run by default; --execute creates an immutable local output, never cloud writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from scripts.prepare_ocds_processes import compile_groups, release_order, stable_json
from scripts.prepare_ocds_analytical_rows import (
    TABLES, logical_schema, project_rows, verify_row_contract,
)
from scripts.store_ocds_releases import canonical_release
from scripts.retrieve_targeted_ocds_history import inspect_release_package, resource_url


def prepare_delta(capture_dir: Path, database: Path, schema: Path,
                  output_dir: Path, *, execute: bool = False,
                  compiler=compile_groups) -> dict:
    if output_dir.exists():
        raise ValueError("Output already exists; refusing to overwrite")
    manifest_bytes = (capture_dir / "capture-manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    if (manifest.get("status") != "TARGETED_HISTORY_CAPTURED"
            or manifest.get("locally_reconciled") is not True
            or manifest.get("warehouse_publication_authorized") is not False
            or manifest.get("cloud_changes") is not False):
        raise ValueError("Capture manifest is not verified for local preparation")
    ocid = manifest["ocid"]
    if manifest.get("source_url") != resource_url(ocid):
        raise ValueError("Unexpected publisher URL in capture manifest")
    raw = (capture_dir / "publisher-release-package.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest.get("source_sha256"):
        raise ValueError("Captured publisher bytes differ from source checksum")
    inspected = inspect_release_package(raw, ocid)
    releases = json.loads(raw)["releases"]
    if inspected["release_count"] != manifest.get("publisher_release_count"):
        raise ValueError("Publisher release count differs from manifest")
    if not database.is_file():
        raise ValueError("SQLite release store is missing")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("SQLite foreign key check failed")
        stored = set(db.execute(
            "SELECT release_id, payload_sha256 FROM release_versions WHERE ocid=?", (ocid,)
        ).fetchall())
    captured = {(canonical_release(r)[1], canonical_release(r)[2]) for r in releases}
    if captured != stored or len(captured) != len(releases):
        raise ValueError("Captured and stored release identities disagree")
    if not schema.is_file():
        raise ValueError("Pinned local release schema is missing")
    ordered = sorted(releases, key=release_order)
    compiled = compiler({ocid: ordered}, schema)
    prepared = [{"ocid": ocid, "releases": ordered}]
    rows, profile = project_rows(prepared, compiled)
    verify_row_contract(rows)
    result = {
        "status": "INCREMENTAL_ANALYTICAL_DELTA_VALIDATED",
        "ocid": ocid,
        "capture_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "publisher_sha256": hashlib.sha256(raw).hexdigest(),
        "schema_sha256": hashlib.sha256(schema.read_bytes()).hexdigest(),
        "prepared_sha256": hashlib.sha256(stable_json(prepared)).hexdigest(),
        "compiled_sha256": hashlib.sha256(stable_json(compiled)).hexdigest(),
        "table_row_counts": {name: len(rows[name]) for name in TABLES},
        "structural_profile": profile,
        "warehouse_publication_authorized": False,
        "cloud_changes": False,
        "mode": "local-save" if execute else "dry-run",
        "limitations": [
            "Observed publisher release history is not proven lifetime-complete",
            "Published monetary amounts are not actual payments or additive spending",
            "Analytical rows are not automatically published to BigQuery",
        ],
    }
    if execute:
        files = {
            "prepared-processes.json": stable_json(prepared),
            "compiled-processes.json": stable_json(compiled),
            "logical-schema.json": stable_json(logical_schema()),
        }
        for name in TABLES:
            files[name + ".jsonl"] = b"".join(stable_json(row) for row in rows[name])
        result["file_sha256"] = {
            name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())
        }
        files["manifest.json"] = stable_json(result)
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".ocds-incremental-", dir=output_dir.parent) as tmp:
            stage = Path(tmp) / "validated"
            stage.mkdir()
            for name, data in files.items():
                with (stage / name).open("xb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
            if output_dir.exists():
                raise ValueError("Destination appeared concurrently")
            stage.rename(output_dir)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocid", required=True)
    parser.add_argument("--capture-dir", type=Path)
    parser.add_argument("--database", type=Path, default=Path("local_sources/ocds_releases.sqlite"))
    parser.add_argument("--schema", type=Path, default=Path(
        "local_sources/schemas/verified-release-schema-1/release-schema.json"))
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        resource_url(args.ocid)
        capture_dir = args.capture_dir or Path("local_sources/targeted_incremental") / args.ocid
        output_dir = args.output_dir or Path("local_sources/incremental_analytical") / args.ocid
        result = prepare_delta(capture_dir, args.database, args.schema, output_dir,
                               execute=args.execute)
        if result["ocid"] != args.ocid:
            raise ValueError("Requested OCID differs from captured process")
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError, json.JSONDecodeError,
            ImportError) as error:
        parser.exit(1, "Incremental projection stopped: " + str(error) + chr(10))


if __name__ == "__main__":
    main()
