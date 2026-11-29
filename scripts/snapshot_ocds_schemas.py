"""Capture a fixed, hash-verified local snapshot of declared OCDS schema metadata.

This first step saves the core release schema and extension metadata only.
It DOES NOT patch extension schemas or run procurement compilation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

CORE_SCHEMA_URL = "https://standard.open-contracting.org/schema/1__1__5/release-schema.json"
ALLOWED_HOSTS = {"raw.githubusercontent.com", "standard.open-contracting.org"}
MAX_BYTES = 2 * 1024 * 1024


def source_urls(inventory: dict) -> list[str]:
    profiles = inventory.get("distinct_schema_profiles")
    if not isinstance(profiles, list) or len(profiles) != 1:
        raise ValueError("Expected exactly one declared schema profile")
    profile = profiles[0]
    if profile.get("version") != "1.1":
        raise ValueError("This candidate core schema is only for OCDS 1.1")
    extensions = profile.get("extensions")
    if (not isinstance(extensions, list) or len(extensions) != len(set(extensions))
            or not all(isinstance(url, str) for url in extensions)):
        raise ValueError("Malformed declared extension list")
    urls = [CORE_SCHEMA_URL, *sorted(extensions)]
    for url in urls:
        parsed = urlparse(url)
        if (parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS
                or parsed.username or parsed.password or parsed.port
                or parsed.fragment):
            raise ValueError(f"Untrusted schema source: {url}")
    return urls


def fetch_json(url: str) -> bytes:
    request = Request(url, headers={"Accept": "application/json",
                                    "User-Agent": "ProcurementIntelligence/1.0"})
    with urlopen(request, timeout=30) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Schema response exceeds size limit")
    return data


def snapshot(inventory_file: Path, output: Path, fetcher=fetch_json) -> dict:
    inventory_bytes = inventory_file.read_bytes()
    inventory = json.loads(inventory_bytes)
    urls = source_urls(inventory)
    if output.exists():
        raise FileExistsError(f"Output exists; refusing overwrite: {output}")
    # Fetch and validate EVERYTHING before creating the output folder.
    downloads = []
    for index, url in enumerate(urls):
        raw = fetcher(url)
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object from {url}")
        if index == 0 and ("properties" not in data or "definitions" not in data):
            raise ValueError("Core release schema is missing expected structure")
        filename = "core-release-schema.json" if index == 0 else f"extension-{index:02d}.json"
        downloads.append((filename, url, raw))
    manifest = {
        "inventory_sha256": hashlib.sha256(inventory_bytes).hexdigest(),
        "source_pages_sha256": inventory.get("source_pages_sha256"),
        "candidate_core_schema": CORE_SCHEMA_URL,
        "files": [
            {"file": name, "source_url": url,
             "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
            for name, url, raw in downloads
        ],
        "warning": (
            "Only core schema and extension metadata are captured; extension patch files "
            "are not yet resolved. This is NOT a patched schema or validated compiler input."
        ),
    }
    output.mkdir(parents=True, exist_ok=False)
    for name, _, raw in downloads:
        with (output / name).open("xb") as stream:
            stream.write(raw)
    with (output / "manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path,
                        default=Path("local_audits") / "ocds-schema-inventory.json")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-1")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
        urls = source_urls(inventory)
        if not args.execute:
            print(json.dumps({"mode": "dry-run", "requests_planned": len(urls),
                              "output_dir": str(args.output_dir),
                              "urls": urls}, indent=2))
            print("No network access or files written; add --execute to snapshot.")
            return
        manifest = snapshot(args.inventory, args.output_dir)
        print(json.dumps(manifest, indent=2))
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Schema snapshot failed: {exc}\n")


if __name__ == "__main__":
    main()
