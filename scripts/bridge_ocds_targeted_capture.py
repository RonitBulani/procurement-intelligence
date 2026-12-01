"""Adapt a verified one-OCID targeted backfill to isolated local delta inputs.

Dry-run by default. --execute-local-only copies verified publisher bytes
into a NEW immutable capture folder and builds a separate SQLite release
store containing exactly those publisher versions. Never modifies the
existing global SQLite store or connects to BigQuery.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from scripts.prepare_ocds_analytical_rows import stable_json
from scripts.retrieve_targeted_ocds_history import (
    inspect_release_package, resource_url, sha, verified_selection,
)
from scripts.store_ocds_releases import canonical_release, SCHEMA


def bridge(batch: Path, plan_file: Path, export_dir: Path, output_dir: Path,
           *, expected_ocid: str, execute_local_only: bool = False):
    resource_url(expected_ocid)
    if output_dir.exists():
        raise ValueError("Refusing to overwrite a local bridge output")
    captured = json.loads((batch / "manifest.json").read_bytes())
    if (captured.get("status") != "TARGETED_BACKFILL_CAPTURED"
            or captured.get("mode") != "execute"
            or captured.get("saved") is not True
            or captured.get("priority") not in ("P0", "P1")
            or captured.get("max_processes") != 1
            or not isinstance(captured.get("start_index"), int)):
        raise ValueError("Targeted capture manifest is not eligible for single-process bridge")
    provenance, selected = verified_selection(
        plan_file, export_dir, captured["priority"], captured["start_index"], 1)
    if (len(selected) != 1 or selected[0]["ocid"] != expected_ocid
            or any(captured.get(key) != value for key, value in provenance.items())
            or len(captured.get("targets", [])) != 1):
        raise ValueError("Captured batch identity or verified source provenance drift")
    target = captured["targets"][0]
    raw = (batch / (expected_ocid + ".json")).read_bytes()
    result = inspect_release_package(raw, expected_ocid)
    digest = sha(raw)
    known = set(selected[0]["observed_release_ids"])
    returned = set(result["release_ids"])
    if (target.get("ocid") != expected_ocid
            or target.get("url") != resource_url(expected_ocid)
            or target.get("observed_release_ids") != selected[0]["observed_release_ids"]
            or target.get("reasons") != selected[0]["reasons"]
            or target.get("response_sha256") != digest
            or target.get("response_bytes") != len(raw)
            or target.get("returned_release_count") != result["release_count"]
            or target.get("returned_release_ids") != result["release_ids"]
            or target.get("new_release_ids") != sorted(returned - known)
            or target.get("observed_ids_not_returned") != sorted(known - returned)
            or captured.get("file_sha256") != {expected_ocid + ".json": digest}):
        raise ValueError("Captured release package manifest / contents drift")
    releases = json.loads(raw)["releases"]
    identities = [canonical_release(release) for release in releases]
    if len({(v[1], v[2]) for v in identities}) != len(identities):
        raise ValueError("Duplicated canonical release versions")
    receipt = {
        "status": "TARGETED_HISTORY_CAPTURED",
        "ocid": expected_ocid,
        "source_url": resource_url(expected_ocid),
        "source_sha256": digest,
        "publisher_release_count": len(identities),
        "locally_reconciled": True,
        "warehouse_publication_authorized": False,
        "cloud_changes": False,
        "targeted_batch_manifest_sha256": sha((batch / "manifest.json").read_bytes()),
        "source_export_manifest_sha256": provenance["source_export_manifest_sha256"],
        "note": "Isolated SQLite copies exactly observed publisher release versions; lifetime coverage not proven.",
    }
    base = {
        "status": "OCDS_TARGETED_HISTORY_BRIDGE_OFFLINE_PLAN",
        "ocid": expected_ocid,
        "release_count": len(releases),
        "publisher_package_sha256": digest,
        "output_dir": str(output_dir),
        "local_changes": False,
        "cloud_changes": False,
        "reporting_publication_authorized": False,
    }
    if not execute_local_only:
        return base
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-targeted-bridge-", dir=output_dir.parent) as tmp:
        stage = Path(tmp) / "capture"
        stage.mkdir()
        (stage / "publisher-release-package.json").write_bytes(raw)
        (stage / "capture-manifest.json").write_bytes(stable_json(receipt))
        db_path = stage / "release-store.sqlite"
        with closing(sqlite3.connect(db_path)) as db:
            db.executescript(SCHEMA)
            with db:
                now = datetime.now(timezone.utc).isoformat()
                for ocid, release_id, payload_sha, payload in identities:
                    release = json.loads(payload)
                    db.execute(
                        "INSERT INTO release_versions VALUES (?, ?, ?, ?, ?, ?)",
                        (ocid, release_id, payload_sha, release.get("date"), payload, now))
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Isolated SQLite failed integrity check")
            actual = set(db.execute(
                "SELECT release_id, payload_sha256 FROM release_versions WHERE ocid=?",
                (expected_ocid,)).fetchall())
            if actual != {(x[1], x[2]) for x in identities}:
                raise ValueError("Isolated SQLite release identity mismatch")
        if output_dir.exists():
            raise ValueError("Bridge output appeared during local save")
        stage.rename(output_dir)
    return {
        **base, "status": "OCDS_TARGETED_HISTORY_BRIDGE_LOCAL_SAVED",
        "local_changes": True,
        "capture_dir": str(output_dir),
        "isolated_database": str(output_dir / "release-store.sqlite"),
        "capture_manifest_sha256": sha((output_dir / "capture-manifest.json").read_bytes()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targeted-batch", required=True, type=Path)
    parser.add_argument("--plan-file", required=True, type=Path)
    parser.add_argument("--export-dir", required=True, type=Path)
    parser.add_argument("--ocid", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--execute-local-only", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(bridge(
            args.targeted_batch, args.plan_file, args.export_dir, args.output_dir,
            expected_ocid=args.ocid, execute_local_only=args.execute_local_only),
            indent=2))
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Targeted history local bridge stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
