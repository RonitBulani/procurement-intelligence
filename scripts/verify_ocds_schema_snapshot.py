"""Validate an offline OCDS schema snapshot before any schema patching.

Verifies all checksums, runtime dependency closure, and declared patch presence.
Read-only; no network, database writes or schema compilation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin

from scripts.plan_ocds_schema_assets import trusted_url

ALLOWED_SCHEMAS = {
    "release-schema.json", "record-package-schema.json",
    "release-package-schema.json",
}


def audit_snapshot(directory: Path) -> dict:
    raw_manifest = (directory / "manifest.json").read_bytes()
    manifest = json.loads(raw_manifest)
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Missing schema snapshot files in manifest")

    by_url = {}
    for entry in entries:
        filename = entry.get("file")
        if (not isinstance(filename, str) or Path(filename).name != filename
                or filename in (".", "..") or not filename.endswith(".json")):
            raise ValueError(f"Unsafe filename: {filename}")
        url = trusted_url(entry.get("source_url"))
        if url in by_url:
            raise ValueError(f"Duplicate source URL: {url}")
        raw = (directory / filename).read_bytes()
        if (len(raw) != entry.get("bytes")
                or hashlib.sha256(raw).hexdigest() != entry.get("sha256")):
            raise ValueError(f"Checksum or length mismatch for {filename}")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError(f"Not a JSON object: {filename}")
        kind = entry.get("kind")
        if kind not in ("core", "metadata", "patch"):
            raise ValueError(f"Unexpected asset kind: {kind}")
        by_url[url] = (kind, payload)

    cores = [url for url, (kind, _) in by_url.items() if kind == "core"]
    metadata = {url for url, (kind, _) in by_url.items() if kind == "metadata"}
    patches = {url for url, (kind, _) in by_url.items() if kind == "patch"}
    if len(cores) != 1:
        raise ValueError("Exactly one core release schema is required")
    core = by_url[cores[0]][1]
    if "properties" not in core or "definitions" not in core:
        raise ValueError("Core release schema is missing key definitions")

    declared_patches = set()
    declared_dependencies = set()
    release_patch_urls = set()
    package_patch_urls = set()
    for url in sorted(metadata):
        doc = by_url[url][1]
        deps = doc.get("dependencies", [])
        names = doc.get("schemas", [])
        if (not isinstance(deps, list) or not isinstance(names, list)
                or not all(isinstance(name, str) and name in ALLOWED_SCHEMAS
                           for name in names)):
            raise ValueError(f"Invalid schema patch declaration in {url}")
        for dependency in deps:
            declared_dependencies.add(trusted_url(dependency))
        for name in names:
            target = trusted_url(urljoin(url, name))
            declared_patches.add(target)
            if name == "release-schema.json":
                release_patch_urls.add(target)
            else:
                package_patch_urls.add(target)

    missing_dependencies = sorted(declared_dependencies - metadata)
    missing_patches = sorted(declared_patches - patches)
    unexpected_patches = sorted(patches - declared_patches)
    if missing_dependencies or missing_patches or unexpected_patches:
        raise ValueError(
            f"Snapshot closure failed: missing_metadata={missing_dependencies}, "
            f"missing_patches={missing_patches}, extra_patches={unexpected_patches}"
        )

    return {
        "status": "PASS",
        "manifest_sha256": hashlib.sha256(raw_manifest).hexdigest(),
        "verified_assets": len(by_url),
        "extension_metadata": len(metadata),
        "runtime_dependency_edges": len(declared_dependencies),
        "release_schema_patches": len(release_patch_urls),
        "package_schema_patches": len(package_patch_urls),
        "source_asset_hashes": hashlib.sha256(json.dumps(
            sorted((url, hashlib.sha256(json.dumps(payload, sort_keys=True,
                                                  separators=(",", ":")).encode()).hexdigest())
                   for url, (_, payload) in by_url.items()),
            separators=(",", ":")
        ).encode()).hexdigest(),
        "note": "All declared runtime dependencies and patch files are present. "
                "No patch ordering, combination, or compiled schema is validated yet.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-2")
    args = parser.parse_args()
    try:
        print(json.dumps(audit_snapshot(args.snapshot_dir), indent=2))
    except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Schema snapshot audit failed: {exc}\n")


if __name__ == "__main__":
    main()
