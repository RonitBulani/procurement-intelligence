"""Inventory OCDS schema versions and extensions from verified raw API windows.

Read-only by default, no network or warehouse access.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from scripts.store_ocds_releases import check_pages


def schema_inventory(directories: list[Path]) -> dict:
    if not directories:
        raise ValueError("Provide at least one collection window")
    versions = Counter()
    extensions = Counter()
    profiles = Counter()
    packages = 0
    releases = 0
    source_page_hashes = []
    for directory in sorted(directories, key=lambda path: str(path.resolve())):
        state, page_entries = check_pages(directory, allow_partial=False)
        for item, contents in page_entries:
            path = directory / item["file"]
            package = json.loads(path.read_bytes())
            version = package.get("version")
            urls = package.get("extensions", [])
            if not isinstance(version, str) or not version.strip():
                raise ValueError(f"Missing OCDS version in {path}")
            if not isinstance(urls, list) or any(
                not isinstance(url, str) or not url.startswith("https://")
                for url in urls
            ):
                raise ValueError(f"Invalid extension URLs in {path}")
            if len(urls) != len(set(urls)):
                raise ValueError(f"Duplicate extensions in {path}")
            versions[version] += 1
            profiles[(version, tuple(sorted(urls)))] += 1
            extensions.update(urls)
            packages += 1
            releases += len(contents)
            source_page_hashes.append({
                "window": str(directory.resolve()),
                "page": item["file"],
                "sha256": item["sha256"],
            })
    # Hash source identities and content hashes independently of filesystem mtimes.
    fingerprint_input = [
        {"window": entry["window"], "page": entry["page"], "sha256": entry["sha256"]}
        for entry in source_page_hashes
    ]
    digest = hashlib.sha256(json.dumps(
        fingerprint_input, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()
    return {
        "completed_windows": len(directories),
        "packages_checked": packages,
        "release_occurrences": releases,
        "ocds_versions_by_page": dict(sorted(versions.items())),
        "extensions_by_page": dict(sorted(extensions.items())),
        "distinct_schema_profiles": [
            {"version": version, "extensions": list(urls), "page_count": count}
            for (version, urls), count in sorted(profiles.items())
        ],
        "source_pages_sha256": digest,
        "note": "Inventory only: extension URLs are not fetched and schemas are not yet patched.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = schema_inventory(args.input_dir)
        payload = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        print(payload)
        if args.output:
            if args.output.exists():
                raise ValueError(f"Refusing to overwrite {args.output}")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Schema inventory failed: {exc}\n")


if __name__ == "__main__":
    main()
