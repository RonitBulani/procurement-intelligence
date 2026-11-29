"""Import saved OCDS release pages into local, version-preserving SQLite storage.

Read-only by default. Run with --execute to create/update an isolated SQLite DB.
No network access and no BigQuery writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS release_versions (
    ocid TEXT NOT NULL,
    release_id TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    release_date TEXT,
    payload_json TEXT NOT NULL,
    first_seen_utc TEXT NOT NULL,
    PRIMARY KEY (ocid, release_id, payload_sha256)
);
CREATE TABLE IF NOT EXISTS imported_pages (
    source_window TEXT NOT NULL,
    page_name TEXT NOT NULL,
    page_sha256 TEXT NOT NULL,
    release_count INTEGER NOT NULL,
    imported_utc TEXT NOT NULL,
    PRIMARY KEY (source_window, page_name)
);
CREATE TABLE IF NOT EXISTS page_releases (
    source_window TEXT NOT NULL,
    page_name TEXT NOT NULL,
    position INTEGER NOT NULL,
    ocid TEXT NOT NULL,
    release_id TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    PRIMARY KEY (source_window, page_name, position),
    FOREIGN KEY (source_window, page_name)
      REFERENCES imported_pages(source_window, page_name),
    FOREIGN KEY (ocid, release_id, payload_sha256)
      REFERENCES release_versions(ocid, release_id, payload_sha256)
);
CREATE INDEX IF NOT EXISTS idx_release_versions_ocid ON release_versions (ocid);
"""


def canonical_release(value: dict) -> tuple[str, str, str, str]:
    if not isinstance(value, dict):
        raise ValueError("Release is not an object")
    ocid, release_id = value.get("ocid"), value.get("id")
    if not isinstance(ocid, str) or not ocid.strip():
        raise ValueError("Release has no valid ocid")
    if not isinstance(release_id, str) or not release_id.strip():
        raise ValueError("Release has no valid id")
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return ocid, release_id, hashlib.sha256(payload.encode("utf-8")).hexdigest(), payload


def check_pages(directory: Path, *, allow_partial: bool = True) -> tuple[dict, list[tuple[dict, list[dict]]]]:
    checkpoint_path = directory / "checkpoint.json"
    if not checkpoint_path.is_file():
        raise ValueError(f"No checkpoint found at {checkpoint_path}")
    state = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or not isinstance(state.get("pages"), list):
        raise ValueError("Invalid checkpoint")
    if not state.get("completed") and not allow_partial:
        raise ValueError("Collection is incomplete; cannot promote it")
    pages = state["pages"]
    if state.get("total_releases") != sum(item["release_count"] for item in pages):
        raise ValueError("Checkpoint release count mismatch")

    output = []
    for index, item in enumerate(pages, start=1):
        expected_name = f"page-{index:05d}.json"
        if item.get("file") != expected_name:
            raise ValueError("Checkpoint page sequence is invalid")
        path = directory / expected_name
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != item.get("sha256"):
            raise ValueError(f"Checksum mismatch: {expected_name}")
        package = json.loads(raw)
        if not isinstance(package, dict) or not isinstance(package.get("releases"), list):
            raise ValueError(f"Invalid release package: {expected_name}")
        releases = package["releases"]
        if len(releases) != item.get("release_count"):
            raise ValueError(f"Release count mismatch: {expected_name}")
        for release in releases:
            canonical_release(release)
        output.append((item, releases))
    return state, output


def import_pages(directory: Path, database: Path, *, allow_partial: bool = True) -> dict:
    # Validate the entire input before writing any state.
    state, pages = check_pages(directory, allow_partial=allow_partial)
    if database.exists() and not database.is_file():
        raise ValueError("Database path is not a regular file")
    database.parent.mkdir(parents=True, exist_ok=True)
    source_window = directory.resolve().as_posix()
    created_versions = 0
    imported_pages = 0
    # sqlite3's transaction context manager commits/rolls back but does not close.
    # Explicitly close the handle so Windows can remove temporary DBs.
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        for item, releases in pages:
            page_name = item["file"]
            previous = connection.execute(
                "SELECT page_sha256 FROM imported_pages WHERE source_window=? AND page_name=?",
                (source_window, page_name),
            ).fetchone()
            if previous:
                if previous[0] != item["sha256"]:
                    raise ValueError(f"Saved page changed since import: {page_name}")
                continue
            with connection:
                timestamp = datetime.now(timezone.utc).isoformat()
                connection.execute(
                    "INSERT INTO imported_pages VALUES (?, ?, ?, ?, ?)",
                    (source_window, page_name, item["sha256"], len(releases), timestamp),
                )
                for position, release in enumerate(releases):
                    ocid, release_id, digest, payload = canonical_release(release)
                    before = connection.total_changes
                    connection.execute(
                        "INSERT OR IGNORE INTO release_versions VALUES (?, ?, ?, ?, ?, ?)",
                        (ocid, release_id, digest, release.get("date"), payload, timestamp),
                    )
                    created_versions += connection.total_changes - before
                    connection.execute(
                        "INSERT INTO page_releases VALUES (?, ?, ?, ?, ?, ?)",
                        (source_window, page_name, position, ocid, release_id, digest),
                    )
            imported_pages += 1

        totals = {
            "unique_release_versions": connection.execute(
                "SELECT COUNT(*) FROM release_versions"
            ).fetchone()[0],
            "unique_ocids": connection.execute(
                "SELECT COUNT(DISTINCT ocid) FROM release_versions"
            ).fetchone()[0],
            "release_ids_with_multiple_versions": connection.execute(
                """SELECT COUNT(*) FROM (
                     SELECT ocid, release_id FROM release_versions
                     GROUP BY ocid, release_id HAVING COUNT(*) > 1
                   )"""
            ).fetchone()[0],
            "recorded_sightings": connection.execute(
                "SELECT COUNT(*) FROM page_releases"
            ).fetchone()[0],
        }
    return {
        "input_pages": len(pages),
        "input_releases": state["total_releases"],
        "window_complete": bool(state.get("completed")),
        "new_pages_imported": imported_pages,
        "new_release_versions": created_versions,
        **totals,
        "database": str(database),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--database", type=Path, default=Path("local_sources") / "ocds_releases.sqlite")
    parser.add_argument("--execute", action="store_true", help="Opt in to local database writes")
    parser.add_argument("--require-complete", action="store_true",
                        help="Reject partial windows (mandatory before downstream promotion)")
    args = parser.parse_args()
    try:
        state, pages = check_pages(args.input_dir, allow_partial=not args.require_complete)
        if not args.execute:
            print(json.dumps({
                "mode": "dry-run", "verified_pages": len(pages),
                "verified_releases": state["total_releases"],
                "window_complete": bool(state.get("completed")),
                "database": str(args.database),
            }, indent=2))
            print("No database writes; add --execute to import.")
            return
        report = import_pages(
            args.input_dir, args.database, allow_partial=not args.require_complete
        )
        print(json.dumps(report, indent=2))
    except (ValueError, OSError, sqlite3.Error, json.JSONDecodeError, KeyError, TypeError) as exc:
        parser.exit(1, f"Import failed: {exc}\n")


if __name__ == "__main__":
    main()
