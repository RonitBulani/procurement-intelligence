"""Reconcile a completed local OCDS collection against the read-only SQLite store."""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from scripts.store_ocds_releases import canonical_release, check_pages


def reconcile(directory: Path, database: Path) -> dict:
    state, pages = check_pages(directory, allow_partial=False)
    if not database.is_file():
        raise ValueError(f"Database not found: {database}")
    source_window = directory.resolve().as_posix()

    # Read-only URI prevents accidental creation of a missing database.
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_key_violations = len(db.execute("PRAGMA foreign_key_check").fetchall())
        observed_pages = db.execute(
            "SELECT page_name, page_sha256, release_count FROM imported_pages "
            "WHERE source_window=?", (source_window,)
        ).fetchall()
        actual_pages = {name: (digest, count) for name, digest, count in observed_pages}
        expected_pages = {
            item["file"]: (item["sha256"], item["release_count"]) for item, _ in pages
        }
        missing_pages = sorted(expected_pages.keys() - actual_pages.keys())
        unexpected_pages = sorted(actual_pages.keys() - expected_pages.keys())
        differing_pages = sorted(
            name for name in expected_pages.keys() & actual_pages.keys()
            if expected_pages[name] != actual_pages[name]
        )

        observed = Counter(db.execute(
            "SELECT page_name, position, ocid, release_id, payload_sha256 "
            "FROM page_releases WHERE source_window=?", (source_window,)
        ))
        expected = Counter(
            (item["file"], position, *canonical_release(release)[:3])
            for item, releases in pages for position, release in enumerate(releases)
        )
        missing_sightings = sum((expected - observed).values())
        extra_sightings = sum((observed - expected).values())

        stored = db.execute(
            "SELECT ocid, release_id, payload_sha256, payload_json FROM release_versions"
        ).fetchall()
        corrupted_versions = 0
        for ocid, release_id, digest, payload in stored:
            try:
                actual = canonical_release(json.loads(payload))
            except (ValueError, TypeError, json.JSONDecodeError):
                corrupted_versions += 1
                continue
            if actual[:3] != (ocid, release_id, digest):
                corrupted_versions += 1

        unique_ocids = len({
            release["ocid"] for _, releases in pages for release in releases
        })
        passed = all((
            integrity == "ok",
            foreign_key_violations == 0,
            not missing_pages,
            not unexpected_pages,
            not differing_pages,
            missing_sightings == 0,
            extra_sightings == 0,
            corrupted_versions == 0,
        ))
        return {
            "status": "PASS" if passed else "FAIL",
            "window_complete": True,
            "expected_pages": len(pages),
            "expected_releases": state["total_releases"],
            "unique_ocids_in_window": unique_ocids,
            "stored_pages_for_window": len(observed_pages),
            "stored_sightings_for_window": sum(observed.values()),
            "missing_pages": missing_pages,
            "unexpected_pages": unexpected_pages,
            "differing_pages": differing_pages,
            "missing_release_sightings": missing_sightings,
            "unexpected_release_sightings": extra_sightings,
            "database_integrity": integrity,
            "foreign_key_violations": foreign_key_violations,
            "corrupted_stored_versions": corrupted_versions,
            "note": "Validates local collection and ingestion consistency; does not establish "
                    "whether the upstream API returned every applicable notice.",
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--database", type=Path,
                        default=Path("local_sources") / "ocds_releases.sqlite")
    args = parser.parse_args()
    try:
        report = reconcile(args.input_dir, args.database)
        print(json.dumps(report, indent=2))
        if report["status"] != "PASS":
            parser.exit(1, "Reconciliation failed: inspect the counts above.\n")
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError,
            json.JSONDecodeError) as exc:
        parser.exit(1, f"Reconciliation failed: {exc}\n")


if __name__ == "__main__":
    main()
