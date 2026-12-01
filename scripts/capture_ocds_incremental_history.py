"""Capture a single published OCDS process release package for offline review.

Dry-run by default. On execution, validates publisher response and compares
canonical release identities with SQLite before storing original source bytes.
No SQLite modifications, BigQuery writes, or automatic report publication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from scripts.retrieve_targeted_ocds_history import (
    get_release_package, inspect_release_package, resource_url,
)
from scripts.store_ocds_releases import canonical_release


def capture(ocid: str, database: Path, output_dir: Path, *, fetcher=get_release_package) -> dict:
    url = resource_url(ocid)
    if output_dir.exists():
        raise ValueError("Refusing to overwrite an existing capture directory")
    if not database.is_file():
        raise ValueError("Local release database does not exist")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("SQLite foreign-key check failed")
        rows = db.execute(
            "SELECT release_id, payload_sha256 FROM release_versions WHERE ocid=?",
            (ocid,),
        ).fetchall()
    if not rows:
        raise ValueError("OCID is not present in local release store")
    raw = fetcher(url)
    inspected = inspect_release_package(raw, ocid)
    document = json.loads(raw)
    published = {
        (release_id, digest)
        for release_id, digest in (
            (canonical_release(item)[1], canonical_release(item)[2])
            for item in document["releases"]
        )
    }
    local = set(rows)
    missing_locally = sorted(published - local)
    absent_from_publisher = sorted(local - published)
    result = {
        "status": "TARGETED_HISTORY_CAPTURED",
        "ocid": ocid,
        "source_url": url,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "publisher_release_count": inspected["release_count"],
        "stored_release_versions": len(local),
        "published_versions_not_stored": missing_locally,
        "stored_versions_not_returned": absent_from_publisher,
        "locally_reconciled": not missing_locally and not absent_from_publisher,
        "warehouse_publication_authorized": False,
        "cloud_changes": False,
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    # Strict reconciliation for this first automation stage: do not present
    # a mismatched publisher response as ready for downstream processing.
    if not result["locally_reconciled"]:
        raise ValueError("Published release identities differ from stored versions; review first")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-capture-", dir=output_dir.parent) as tmp:
        stage = Path(tmp) / "complete"
        stage.mkdir()
        (stage / "publisher-release-package.json").write_bytes(raw)
        (stage / "capture-manifest.json").write_text(
            json.dumps(result, indent=2) + chr(10), encoding="utf-8"
        )
        if output_dir.exists():
            raise ValueError("Capture destination appeared concurrently")
        stage.rename(output_dir)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocid", required=True)
    parser.add_argument("--database", type=Path, default=Path("local_sources/ocds_releases.sqlite"))
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        url = resource_url(args.ocid)
        destination = args.output_dir or Path("local_sources/targeted_incremental") / args.ocid
        if not args.execute:
            print(json.dumps({
                "status": "DRY_RUN", "source_url": url,
                "database": str(args.database), "destination": str(destination),
                "cloud_changes": False,
            }, indent=2))
            return
        print(json.dumps(capture(args.ocid, args.database, destination), indent=2))
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, "Targeted capture stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
