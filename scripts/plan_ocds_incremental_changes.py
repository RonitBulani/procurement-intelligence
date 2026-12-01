"""Read-only delta plan for a completed OCDS collection window.

Compare verified saved release identities with the existing SQLite store before
import. Never infers lifetime completeness or authorizes warehouse updates.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from scripts.store_ocds_releases import canonical_release, check_pages


def plan_changes(directory: Path, database: Path) -> dict:
    _, pages = check_pages(directory, allow_partial=False)
    candidate = set()
    for _, releases in pages:
        for release in releases:
            ocid, release_id, digest, _ = canonical_release(release)
            candidate.add((ocid, release_id, digest))

    prior = set()
    if database.exists():
        if not database.is_file():
            raise ValueError("Store path is not a regular file")
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Store failed integrity check")
            if db.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Store failed foreign key check")
            prior = set(db.execute(
                "SELECT ocid, release_id, payload_sha256 FROM release_versions"
            ).fetchall())
    new = candidate - prior
    prior_by_id = {}
    for ocid, release_id, digest in prior:
        prior_by_id.setdefault((ocid, release_id), set()).add(digest)
    all_by_id = {key: set(hashes) for key, hashes in prior_by_id.items()}
    for ocid, release_id, digest in candidate:
        all_by_id.setdefault((ocid, release_id), set()).add(digest)
    conflicting = sorted({
        ocid for (ocid, _), hashes in all_by_id.items() if len(hashes) > 1
    })
    return {
        "status": "LOCAL_DELTA_PLAN",
        "candidate_release_versions": len(candidate),
        "new_release_versions": len(new),
        "affected_ocids": sorted({ocid for ocid, _, _ in new}),
        "conflicted_ocids": conflicting,
        "reporting_promotion_authorized": False,
        "cloud_changes": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=Path("local_sources/ocds_releases.sqlite"))
    args = parser.parse_args()
    try:
        print(json.dumps(plan_changes(args.input_dir, args.database), indent=2))
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, "Delta planning stopped: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
