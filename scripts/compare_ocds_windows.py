"""Compare two completed imported OCDS API windows without changing SQLite."""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from scripts.store_ocds_releases import check_pages


def window_versions(connection: sqlite3.Connection, folder: Path) -> dict:
    key = folder.resolve().as_posix()
    rows = connection.execute(
        """SELECT r.ocid, r.release_id, r.payload_sha256
           FROM page_releases AS r
           WHERE r.source_window = ?""", (key,)
    ).fetchall()
    groups = defaultdict(set)
    for ocid, release_id, digest in rows:
        groups[(ocid, release_id)].add(digest)
    page_count = connection.execute(
        "SELECT COUNT(*) FROM imported_pages WHERE source_window = ?", (key,)
    ).fetchone()[0]
    return {"versions": dict(groups), "occurrences": len(rows), "pages": page_count}


def compare_windows(first: Path, second: Path, database: Path) -> dict:
    if first.resolve() == second.resolve():
        raise ValueError("Provide two distinct source window directories")
    if not database.is_file():
        raise ValueError(f"Database not found: {database}")

    first_checkpoint, first_pages = check_pages(first, allow_partial=False)
    second_checkpoint, second_pages = check_pages(second, allow_partial=False)
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        left = window_versions(connection, first)
        right = window_versions(connection, second)
        if (left["pages"] != len(first_pages)
                or right["pages"] != len(second_pages)
                or left["occurrences"] != first_checkpoint["total_releases"]
                or right["occurrences"] != second_checkpoint["total_releases"]):
            raise ValueError(
                "A window has not been fully imported; reconcile both before comparison"
            )
        a, b = left["versions"], right["versions"]
        left_keys, right_keys = set(a), set(b)
        shared = left_keys & right_keys
        same = sorted(key for key in shared if a[key] == b[key])
        differing = sorted(key for key in shared if a[key] != b[key])
        shared_versions = sum(len(a[key] & b[key]) for key in shared)
        new_versions_on_existing_keys = sum(len(b[key] - a[key]) for key in shared)
        return {
            "first_window": str(first),
            "second_window": str(second),
            "first_release_occurrences": left["occurrences"],
            "second_release_occurrences": right["occurrences"],
            "first_unique_release_keys": len(left_keys),
            "second_unique_release_keys": len(right_keys),
            "release_keys_in_both": len(shared),
            "release_keys_with_same_payload_versions": len(same),
            "release_keys_with_different_payload_versions": len(differing),
            "identical_payload_versions_in_both": shared_versions,
            "new_keys_in_second_window": len(right_keys - left_keys),
            "keys_only_in_first_window": len(left_keys - right_keys),
            "new_payload_versions_for_shared_keys_in_second": new_versions_on_existing_keys,
            "changed_keys": [
                {"ocid": ocid, "release_id": release_id}
                for ocid, release_id in differing
            ],
            "note": (
                "Different payload hashes for an OCID/release ID indicate observed content "
                "differences, not necessarily later publication or correction. Absence from "
                "a window does not imply deletion or cancellation."
            ),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first-window", required=True, type=Path)
    parser.add_argument("--second-window", required=True, type=Path)
    parser.add_argument("--database", type=Path,
                        default=Path("local_sources") / "ocds_releases.sqlite")
    args = parser.parse_args()
    try:
        report = compare_windows(args.first_window, args.second_window, args.database)
        print(json.dumps(report, indent=2))
    except (ValueError, OSError, sqlite3.Error, json.JSONDecodeError,
            KeyError, TypeError) as exc:
        parser.exit(1, f"Window comparison failed: {exc}\n")


if __name__ == "__main__":
    main()
