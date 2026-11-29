"""Fetch a bounded batch of priority OCDS histories into new local snapshots.

Default is a read-only preview. --execute fetches up to 3 selected OCIDs
from Find a Tender and saves raw release packages with SHA-256 provenance.
Never writes source SQLite, warehouse, dashboards, or existing snapshots.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from scripts.collect_ocds_updates import MAX_PAGE_BYTES
from scripts.plan_ocds_history_backfill import plan_backfill
from scripts.prepare_ocds_processes import stable_json

ENDPOINT = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
OCID = re.compile(r"^ocds-[a-z0-9]+-[a-z0-9-]+$", re.ASCII)
MAX_PROCESSES = 3


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def resource_url(ocid: str) -> str:
    if not isinstance(ocid, str) or not OCID.fullmatch(ocid):
        raise ValueError(f"Invalid OCID for targeted URL: {ocid!r}")
    return ENDPOINT + "/" + ocid


def get_release_package(url: str) -> bytes:
    # Only one exact, fixed HTTPS endpoint shape is permitted. Reject
    # untrusted redirect targets even if urllib automatically follows them.
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.netloc != "www.find-tender.service.gov.uk"
            or not parsed.path.startswith("/api/1.0/ocdsReleasePackages/")
            or parsed.query or parsed.fragment
            or resource_url(parsed.path.rsplit("/", 1)[-1]) != url):
        raise ValueError("Target URL is not a trusted OCDS OCID resource")
    request = Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "ProcurementIntelligence/1.0",
    })
    with urlopen(request, timeout=30) as response:
        if response.geturl() != url:
            raise ValueError("Endpoint redirected to a different URL")
        data = response.read(MAX_PAGE_BYTES + 1)
        if len(data) > MAX_PAGE_BYTES:
            raise ValueError("Targeted OCDS package exceeds 6 MiB size limit")
        return data


def inspect_release_package(raw: bytes, expected_ocid: str) -> dict:
    if not raw or len(raw) > MAX_PAGE_BYTES:
        raise ValueError("Empty or oversized OCDS package")
    try:
        document = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Targeted endpoint did not return JSON") from exc
    if not isinstance(document, dict):
        raise ValueError("Targeted endpoint did not return a release-package object")
    if document.get("version") not in (None, "1.1"):
        raise ValueError("Unexpected OCDS version in targeted package")
    releases = document.get("releases")
    if not isinstance(releases, list) or not releases:
        raise ValueError("Targeted endpoint did not return a nonempty releases array")
    links = document.get("links") or {}
    if not isinstance(links, dict) or links.get("next"):
        raise ValueError("Targeted response has pagination or malformed links; stop and review")
    identifiers = []
    hashes_by_id = {}
    for item in releases:
        if (not isinstance(item, dict) or item.get("ocid") != expected_ocid
                or not isinstance(item.get("id"), str) or not item["id"].strip()
                or not isinstance(item.get("date"), str)):
            raise ValueError("Targeted package includes a release with invalid identity/date")
        rid = item["id"]
        digest = sha(stable_json(item))
        if rid in hashes_by_id:
            if hashes_by_id[rid] != digest:
                raise ValueError("Same OCID/release ID has two payload versions; quarantine")
            raise ValueError("Targeted package repeats the same release identity")
        hashes_by_id[rid] = digest
        identifiers.append(rid)
    return {"release_count": len(releases), "release_ids": sorted(identifiers)}


def verified_selection(plan_path: Path, export_dir: Path, priority: str,
                       start_index: int, max_processes: int) -> tuple[dict, list[dict]]:
    if priority not in ("P0", "P1"):
        raise ValueError("Only P0/P1 are enabled for the initial targeted backfill")
    if not (1 <= max_processes <= MAX_PROCESSES):
        raise ValueError(f"max-processes must be between 1 and {MAX_PROCESSES}")
    if start_index < 0:
        raise ValueError("start-index must not be negative")
    original = plan_path.read_bytes()
    plan = json.loads(original)
    reference = plan_backfill(export_dir)  # reverify all source export files
    if (plan.get("status") != "VERIFIED_BACKFILL_PLAN"
            or plan.get("items_sha256") != reference["items_sha256"]
            or plan.get("source_export_manifest_sha256")
            != reference["source_export_manifest_sha256"]
            or plan.get("priority_counts") != reference["priority_counts"]
            or plan.get("items") != reference["items"]):
        raise ValueError("Saved backfill plan differs from the verified source export")
    candidates = [item for item in reference["items"]
                  if item["priority"] == priority]
    selected = candidates[start_index:start_index + max_processes]
    if not selected or len(selected) != max_processes:
        raise ValueError("Requested batch exceeds available priority targets")
    return {"plan_sha256": sha(original),
            "source_export_manifest_sha256":
                reference["source_export_manifest_sha256"],
            "items_sha256": reference["items_sha256"]}, selected


def retrieve_batch(plan_path: Path, export_dir: Path, target_dir: Path, *,
                   priority: str = "P0", start_index: int = 0,
                   max_processes: int = 1, execute: bool = False,
                   fetcher=get_release_package) -> dict:
    provenance, selection = verified_selection(
        plan_path, export_dir, priority, start_index, max_processes)
    if target_dir.exists():
        raise ValueError(f"Refusing to overwrite existing batch: {target_dir}")
    preview = {
        "status": "TARGETED_BACKFILL_PREVIEW" if not execute
                  else "TARGETED_BACKFILL_CAPTURED",
        "mode": "execute" if execute else "dry-run",
        "saved": bool(execute),
        "priority": priority,
        "start_index": start_index,
        "max_processes": max_processes,
        **provenance,
        "targets": [
            {
                "ocid": item["ocid"],
                "url": resource_url(item["ocid"]),
                "observed_release_ids": item["observed_release_ids"],
                "reasons": item["reasons"],
            } for item in selection
        ],
    }
    if not execute:
        return preview
    # Complete all bounded network reads and content checks *before* writing.
    downloaded = {}
    for item in selection:
        ocid = item["ocid"]
        raw = fetcher(resource_url(ocid))
        result = inspect_release_package(raw, ocid)
        known = set(item["observed_release_ids"])
        downloaded[ocid] = (raw, result)
        preview["targets"][
            next(i for i, row in enumerate(preview["targets"]) if row["ocid"] == ocid)
        ].update({
            "response_sha256": sha(raw),
            "response_bytes": len(raw),
            "returned_release_count": result["release_count"],
            "returned_release_ids": result["release_ids"],
            "new_release_ids": sorted(set(result["release_ids"]) - known),
            "observed_ids_not_returned": sorted(known - set(result["release_ids"])),
        })

    # No existing batch can be replaced. Preserve raw service bytes exactly.
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-targeted-", dir=target_dir.parent) as name:
        stage = Path(name) / "complete"
        stage.mkdir()
        files = {}
        for ocid, (raw, _) in downloaded.items():
            filename = f"{ocid}.json"
            (stage / filename).write_bytes(raw)
            files[filename] = sha(raw)
        preview["file_sha256"] = files
        preview["limitations"] = [
            "Response availability and full historical coverage must be verified.",
            "Unreturned observed releases are not proof of publisher deletion.",
            "Neither existing SQLite nor previous compiled exports were changed.",
        ]
        (stage / "manifest.json").write_bytes(stable_json(preview))
        for filename, digest in files.items():
            if sha((stage / filename).read_bytes()) != digest:
                raise ValueError(f"Staged backfill checksum mismatch: {filename}")
        if target_dir.exists():
            raise ValueError(f"Refusing to overwrite existing batch: {target_dir}")
        stage.rename(target_dir)
    return preview


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan-file", type=Path,
                        default=Path("local_sources") / "backfill_plans"
                        / "observed-2026-11-27-28.json")
    parser.add_argument("--export-dir", type=Path,
                        default=Path("local_sources") / "reconstructed"
                        / "observed-processes-1")
    parser.add_argument("--priority", choices=("P0", "P1"), default="P0")
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--max-processes", type=int, default=1)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    target = args.output_dir or (
        Path("local_sources") / "targeted_backfill"
        / f"{args.priority.lower()}-start-{args.start_index:03d}-count-{args.max_processes:03d}"
    )
    try:
        print(json.dumps(retrieve_batch(
            args.plan_file, args.export_dir, target, priority=args.priority,
            start_index=args.start_index, max_processes=args.max_processes,
            execute=args.execute
        ), indent=2))
    except (ValueError, TypeError, KeyError, OSError, HTTPError,
            URLError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Targeted backfill failed: {exc}\n")


if __name__ == "__main__":
    main()
