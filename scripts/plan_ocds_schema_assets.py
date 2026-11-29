"""Audit an OCDS schema snapshot and plan missing dependencies and patches.

Offline only: verifies retained file checksums. Does not download, patch, or
compile schemas. Use a NEW snapshot directory for dependency acquisition.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin, urlparse


ALLOWED_HOSTS = {"raw.githubusercontent.com", "standard.open-contracting.org"}


def trusted_url(url: str) -> str:
    if not isinstance(url, str):
        raise ValueError("Expected URL string")
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS
            or parsed.username or parsed.password or parsed.port
            or parsed.fragment or not parsed.path.endswith(".json")):
        raise ValueError(f"Untrusted or invalid schema URL: {url}")
    return url


def plan_schema_assets(directory: Path) -> dict:
    manifest_file = directory / "manifest.json"
    manifest_bytes = manifest_file.read_bytes()
    manifest = json.loads(manifest_bytes)
    records = manifest.get("files")
    if not isinstance(records, list) or not records:
        raise ValueError("Missing manifest file entries")

    declared_urls = set()
    extension_data = []
    assets = []
    for entry in records:
        filename = entry["file"]
        if (Path(filename).name != filename or filename in {".", ".."}
                or not filename.endswith(".json")):
            raise ValueError(f"Invalid local filename: {filename}")
        url = trusted_url(entry["source_url"])
        if url in declared_urls:
            raise ValueError(f"Duplicate source URL: {url}")
        declared_urls.add(url)
        raw = (directory / filename).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != entry["sha256"] or len(raw) != entry["bytes"]:
            raise ValueError(f"Snapshot checksum or size mismatch: {filename}")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object: {filename}")
        assets.append({"file": filename, "source_url": url, "sha256": digest})
        if filename != "core-release-schema.json":
            extension_data.append((url, data))

    dependencies = set()
    patch_urls = set()
    package_patches = set()
    for url, data in extension_data:
        names = data.get("schemas", [])
        deps = data.get("dependencies", [])
        if (not isinstance(names, list) or not all(
                isinstance(n, str) and n in {
                    "release-schema.json", "release-package-schema.json",
                    "record-package-schema.json",
                } for n in names)):
            raise ValueError(f"Unexpected schema filenames in {url}")
        if not isinstance(deps, list):
            raise ValueError(f"Invalid dependencies in {url}")
        for name in names:
            patch = trusted_url(urljoin(url, name))
            if name == "release-schema.json":
                patch_urls.add(patch)
            else:
                package_patches.add(patch)
        for dep in deps:
            dependencies.add(trusted_url(dep))

    metadata_urls = {url for url, _ in extension_data}
    missing = sorted(dependencies - metadata_urls)
    return {
        "mode": "offline-plan",
        "snapshot_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "verified_files": len(assets),
        "extension_metadata_files": len(extension_data),
        "direct_dependencies_declared": len(dependencies),
        "dependencies_already_snapshotted": len(dependencies & metadata_urls),
        "additional_dependency_metadata_urls": missing,
        "release_schema_patch_urls_from_known_extensions": sorted(patch_urls),
        "package_schema_patch_urls_from_known_extensions": sorted(package_patches),
        "dependencies_remaining_to_resolve": len(missing),
        "warning": (
            "Only direct dependencies of existing metadata were inspected. New dependencies "
            "can declare further dependencies and additional patches. These URLs are "
            "not pinned and NO patch files have been downloaded or applied."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-1")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        plan = plan_schema_assets(args.snapshot_dir)
        content = json.dumps(plan, indent=2, ensure_ascii=False) + "\n"
        print(content)
        if args.output:
            if args.output.exists():
                raise ValueError(f"Refusing to overwrite existing report: {args.output}")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(content, encoding="utf-8")
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Schema dependency audit failed: {exc}\n")


if __name__ == "__main__":
    main()
