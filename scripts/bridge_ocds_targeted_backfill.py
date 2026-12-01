"""Bridge an immutable targeted-backfill capture to isolated incremental inputs.

Dry-run by default. --execute-local-only creates a NEW local capture and
SQLite release store in one output folder. Never changes the shared release
database, source backfill, BigQuery, billing, dbt or reporting.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from scripts.prepare_ocds_analytical_rows import stable_json
from scripts.retrieve_targeted_ocds_history import inspect_release_package, resource_url
from scripts.store_ocds_releases import SCHEMA, canonical_release


def validate_batch(source: Path):
    raw_manifest = (source / "manifest.json").read_bytes()
    manifest = json.loads(raw_manifest)
    if (manifest.get("status") != "TARGETED_BACKFILL_CAPTURED"
            or manifest.get("mode") != "execute" or manifest.get("saved") is not True
            or manifest.get("max_processes") != 1
            or not isinstance(manifest.get("targets"), list)
            or len(manifest["targets"]) != 1):
        raise ValueError("Expected completed single-process targeted capture")
    target = manifest["targets"][0]
    ocid = target["ocid"]
    if target.get("url") != resource_url(ocid):
        raise ValueError("Capture publisher URL mismatch")
    expected_name = ocid + ".json"
    files = manifest.get("file_sha256")
    if not isinstance(files, dict) or set(files) != {expected_name}:
        raise ValueError("Targeted capture file inventory mismatch")
    source_bytes = (source / expected_name).read_bytes()
    digest = hashlib.sha256(source_bytes).hexdigest()
    if (digest != files[expected_name]
            or target.get("response_sha256") != digest
            or target.get("response_bytes") != len(source_bytes)):
        raise ValueError("Targeted capture source hash or byte count mismatch")
    details = inspect_release_package(source_bytes, ocid)
    if (target.get("returned_release_count") != details["release_count"]
            or target.get("returned_release_ids") != details["release_ids"]):
        raise ValueError("Targeted capture publisher release inventory mismatch")
    observed = target.get("observed_release_ids")
    if (not isinstance(observed, list) or len(set(observed)) != len(observed)
            or sorted(set(details["release_ids"]) - set(observed))
            != target.get("new_release_ids")
            or sorted(set(observed) - set(details["release_ids"]))
            != target.get("observed_ids_not_returned")):
        raise ValueError("Targeted capture observed-history comparison mismatch")
    if target["observed_ids_not_returned"]:
        raise ValueError("Cannot automatically reconcile missing observed historical releases")
    releases = json.loads(source_bytes)["releases"]
    unique = {(canonical_release(r)[1], canonical_release(r)[2]) for r in releases}
    if len(unique) != len(releases):
        raise ValueError("Duplicate canonical release versions")
    return manifest, raw_manifest, ocid, source_bytes, releases, digest


def bridge(source: Path, output: Path, *, execute_local_only=False):
    if output.exists():
        raise ValueError("Refusing to overwrite existing bridge folder")
    original, raw_manifest, ocid, payload, releases, digest = validate_batch(source)
    capture = {
        "status": "TARGETED_HISTORY_CAPTURED",
        "ocid": ocid,
        "source_url": resource_url(ocid),
        "source_sha256": digest,
        "publisher_release_count": len(releases),
        "source_targeted_manifest_sha256": hashlib.sha256(raw_manifest).hexdigest(),
        "locally_reconciled": True,
        "warehouse_publication_authorized": False,
        "cloud_changes": False,
        "note": "All source releases reconciled with a new isolated SQLite store; not proof of lifetime completeness.",
    }
    report = {
        "status": "OCDS_TARGETED_CAPTURE_BRIDGE_OFFLINE_PLAN",
        "ocid": ocid,
        "release_count": len(releases),
        "source_sha256": digest,
        "output_dir": str(output),
        "local_changes": False,
        "cloud_changes": False,
        "shared_database_changed": False,
        "reporting_publication_authorized": False,
    }
    if not execute_local_only:
        return report
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-targeted-bridge-", dir=output.parent) as temporary:
        stage = Path(temporary) / "bridged"
        stage.mkdir()
        with (stage / "publisher-release-package.json").open("xb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        database = stage / "releases.sqlite"
        with closing(sqlite3.connect(database)) as conn:
            conn.executescript(SCHEMA)
            now = datetime.now(timezone.utc).isoformat()
            with conn:
                for release in releases:
                    rid_ocid, rid, content_hash, encoded = canonical_release(release)
                    conn.execute(
                        "INSERT INTO release_versions "
                        "(ocid,release_id,payload_sha256,release_date,payload_json,first_seen_utc) "
                        "VALUES (?,?,?,?,?,?)",
                        (rid_ocid, rid, content_hash, release.get("date"), encoded, now),
                    )
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Isolated SQLite integrity check failed")
            if conn.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Isolated SQLite foreign key check failed")
            actual = set(conn.execute(
                "SELECT release_id,payload_sha256 FROM release_versions WHERE ocid=?",
                (ocid,)).fetchall())
            expected = {(canonical_release(r)[1], canonical_release(r)[2]) for r in releases}
            if actual != expected or len(actual) != len(releases):
                raise ValueError("Isolated SQLite release reconciliation failed")
        with (stage / "capture-manifest.json").open("xb") as handle:
            handle.write(stable_json(capture))
            handle.flush()
            os.fsync(handle.fileno())
        if output.exists():
            raise ValueError("Bridge destination appeared during execution")
        stage.rename(output)
    return {**report, "status": "OCDS_TARGETED_CAPTURE_BRIDGE_LOCAL_SAVED",
            "local_changes": True,
            "capture_dir": str(output), "isolated_database": str(output / "releases.sqlite"),
            "capture_manifest_sha256": hashlib.sha256(
                (output / "capture-manifest.json").read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targeted-batch-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--execute-local-only", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(bridge(args.targeted_batch_dir, args.output_dir,
                                execute_local_only=args.execute_local_only), indent=2))
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Targeted capture bridge stopped without cloud writes: "
                    + str(exc) + chr(10))


if __name__ == "__main__":
    main()
