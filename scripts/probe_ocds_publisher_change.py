"""Read-only Find a Tender history probe for one already-snapshotted OCID.

Default is completely offline. --check performs one bounded HTTPS GET to
the fixed UK Find a Tender release-package URL. It compares publisher
release-version identities to the pinned analytical candidate; it never
stores data, updates SQLite, builds a snapshot, or writes to BigQuery.
A changed publisher package is evidence for *manual capture and validation*,
NOT proof that absent historic releases were deleted.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.plan_ocds_incremental_warehouse import load_candidate
from scripts.retrieve_targeted_ocds_history import (
    get_release_package, inspect_release_package, resource_url, sha,
)
from scripts.store_ocds_releases import canonical_release


def probe(candidate: Path, *, check=False, fetcher=get_release_package):
    manifest, _rows, _spec = load_candidate(candidate)
    ocid = manifest["ocid"]
    url = resource_url(ocid)
    prepared = json.loads((candidate / "prepared-processes.json").read_bytes())
    if len(prepared) != 1 or prepared[0].get("ocid") != ocid:
        raise ValueError("Candidate prepared process identity mismatch")
    previous = {(canonical_release(r)[1], canonical_release(r)[2])
                for r in prepared[0]["releases"]}
    if len(previous) != len(prepared[0]["releases"]):
        raise ValueError("Candidate duplicate release-version identities")
    base = {
        "status": "OCDS_PUBLISHER_CHANGE_PROBE_OFFLINE_PLAN",
        "ocid": ocid, "publisher_url": url,
        "local_release_versions": len(previous),
        "cloud_changes": False, "local_changes": False,
        "snapshot_generation_authorized": False,
        "reporting_publication_authorized": False,
    }
    if not check:
        return base
    raw = fetcher(url)
    inspected = inspect_release_package(raw, ocid)
    published = {(canonical_release(r)[1], canonical_release(r)[2])
                 for r in json.loads(raw)["releases"]}
    if len(published) != inspected["release_count"]:
        raise ValueError("Publisher duplicate canonical release version")
    added = sorted(published - previous)
    missing = sorted(previous - published)
    changed_ids = sorted({rid for rid, _ in published} & {rid for rid, _ in previous}
                         & {rid for rid, hash_ in added
                            if any(old_rid == rid and old_hash != hash_
                                   for old_rid, old_hash in previous)})
    return {
        **base,
        "status": "OCDS_PUBLISHER_CHANGE_PROBE_READ_ONLY_COMPLETE",
        "publisher_package_sha256": sha(raw),
        "publisher_release_versions": len(published),
        "new_or_changed_release_versions": len(added),
        "previous_versions_not_returned": len(missing),
        "changed_release_ids": changed_ids,
        "publisher_change_detected": bool(added or missing),
        "next_action": ("Review publisher history, capture source immutably, "
                        "and revalidate SQLite and analytical preparation before reconciliation"
                        if added or missing else
                        "No release-version difference observed; keep existing snapshot"),
        "note": "Missing releases are not evidence of deletion; no writes performed.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", required=True, type=Path)
    parser.add_argument("--check", action="store_true",
                        help="One bounded HTTPS GET to the official Find a Tender endpoint")
    args = parser.parse_args()
    try:
        print(json.dumps(probe(args.candidate_dir, check=args.check), indent=2))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, "Publisher change probe stopped without writes: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
