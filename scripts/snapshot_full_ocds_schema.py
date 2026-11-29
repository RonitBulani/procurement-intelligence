"""Snapshot all runtime OCDS extension dependencies and schema patches.

Fetches complete inputs into a NEW self-contained directory. Does not apply
patches or compile releases. No BigQuery/database writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import deque
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from scripts.plan_ocds_schema_assets import trusted_url

MAX_ASSETS = 120
MAX_BYTES = 2 * 1024 * 1024
SCHEMA_NAMES = {
    "release-schema.json", "release-package-schema.json",
    "record-package-schema.json",
}


def fetch_json_bytes(url: str) -> bytes:
    trusted_url(url)
    req = Request(url, headers={
        "Accept": "application/json", "User-Agent": "ProcurementIntelligence/1.0",
    })
    with urlopen(req, timeout=30) as response:
        # Do not follow redirects to an unexpected origin.
        trusted_url(response.geturl())
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"File exceeds {MAX_BYTES} bytes: {url}")
    return data


def discover_assets(existing: Path, fetcher=fetch_json_bytes) -> tuple[dict, dict[str, bytes]]:
    old = json.loads((existing / "manifest.json").read_text(encoding="utf-8"))
    originals = old.get("files")
    if not isinstance(originals, list) or not originals:
        raise ValueError("Snapshot manifest contains no files")

    data_by_url: dict[str, bytes] = {}
    meta_urls: set[str] = set()
    pending = deque()
    core_urls = set()

    for item in originals:
        name, url = item["file"], trusted_url(item["source_url"])
        if Path(name).name != name or name in (".", ".."):
            raise ValueError(f"Unsafe original filename: {name}")
        raw = (existing / name).read_bytes()
        if (len(raw) != item["bytes"]
                or hashlib.sha256(raw).hexdigest() != item["sha256"]):
            raise ValueError(f"Original snapshot hash mismatch: {name}")
        if url in data_by_url:
            raise ValueError(f"Duplicate original URL: {url}")
        data_by_url[url] = raw
        if name == "core-release-schema.json":
            core_urls.add(url)
        else:
            pending.append(url)
    if len(core_urls) != 1:
        raise ValueError("Expected exactly one core release schema")

    dependencies = set()
    patches = set()
    while pending:
        url = pending.popleft()
        if url in meta_urls:
            continue
        meta_urls.add(url)
        if url not in data_by_url:
            if len(data_by_url) >= MAX_ASSETS:
                raise ValueError("Schema asset limit exceeded")
            data_by_url[url] = fetcher(url)
        try:
            data = json.loads(data_by_url[url])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid extension metadata: {url}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"Extension metadata is not a JSON object: {url}")
        deps = data.get("dependencies", [])
        schemas = data.get("schemas", [])
        if not isinstance(deps, list) or not isinstance(schemas, list):
            raise ValueError(f"Invalid dependencies or schemas: {url}")
        for dep in deps:
            target = trusted_url(dep)
            dependencies.add(target)
            if target not in meta_urls:
                pending.append(target)
        for schema_name in schemas:
            if schema_name not in SCHEMA_NAMES:
                raise ValueError(f"Unsupported schema patch name: {schema_name!r} in {url}")
            patches.add(trusted_url(urljoin(url, schema_name)))
        if len(meta_urls) + len(dependencies) + len(patches) > MAX_ASSETS:
            raise ValueError("Schema asset limit exceeded")

    for url in sorted(patches):
        if url not in data_by_url:
            if len(data_by_url) >= MAX_ASSETS:
                raise ValueError("Schema asset limit exceeded")
            data_by_url[url] = fetcher(url)
        try:
            payload = json.loads(data_by_url[url])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid schema patch: {url}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"Schema patch must be a JSON object: {url}")

    # Deterministic manifest: no fetch timestamp, absolute path or volatile metadata.
    entries = []
    for url, raw in sorted(data_by_url.items()):
        if url in core_urls:
            kind = "core"
        elif url in meta_urls:
            kind = "metadata"
        elif url in patches:
            kind = "patch"
        else:
            raise ValueError(f"Unclassified asset: {url}")
        filename = f"{kind}-{hashlib.sha256(url.encode()).hexdigest()[:20]}.json"
        entries.append({
            "file": filename, "kind": kind, "source_url": url,
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
        })
    manifest = {
        "format": 1,
        "source_snapshot_manifest_sha256": hashlib.sha256(
            (existing / "manifest.json").read_bytes()
        ).hexdigest(),
        "runtime_dependencies": len(dependencies),
        "extension_metadata_files": len(meta_urls),
        "schema_patches": len(patches),
        "files": entries,
        "warning": (
            "Saved exact source bytes, including runtime dependency metadata and declared "
            "schema patches. Source URLs may be mutable. Patches have NOT been applied, "
            "and the compiled schema has NOT been validated."
        ),
    }
    return manifest, {entry["file"]: data_by_url[entry["source_url"]] for entry in entries}


def snapshot_all(existing: Path, output: Path, fetcher=fetch_json_bytes) -> dict:
    if output.exists():
        raise ValueError(f"Output exists; refusing overwrite: {output}")
    manifest, payloads = discover_assets(existing, fetcher)
    output.mkdir(parents=True, exist_ok=False)
    try:
        for filename, raw in payloads.items():
            with (output / filename).open("xb") as stream:
                stream.write(raw)
        with (output / "manifest.json").open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, sort_keys=True, indent=2)
            stream.write("\n")
    except Exception:
        shutil.rmtree(output)
        raise
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-1")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-2")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        if not args.execute:
            from scripts.plan_ocds_schema_assets import plan_schema_assets
            prior = plan_schema_assets(args.source_dir)
            print(json.dumps({
                "mode": "dry-run", "output_dir": str(args.output_dir),
                "direct_dependencies_missing": prior["dependencies_remaining_to_resolve"],
                "note": "Recursive dependency and patch counts are unknown until execution. "
                        "No network requests or file writes in dry-run.",
            }, indent=2))
            return
        manifest = snapshot_all(args.source_dir, args.output_dir)
        print(json.dumps({
            "saved_assets": len(manifest["files"]),
            "extension_metadata_files": manifest["extension_metadata_files"],
            "runtime_dependencies": manifest["runtime_dependencies"],
            "schema_patches": manifest["schema_patches"],
            "output_dir": str(args.output_dir),
            "status": "SNAPSHOT_SAVED_NOT_PATCHED",
        }, indent=2))
    except (ValueError, OSError, URLError, KeyError, TypeError,
            json.JSONDecodeError) as exc:
        parser.exit(1, f"Extended schema snapshot failed: {exc}\n")


if __name__ == "__main__":
    main()
