"""Compare verified offline OCDS snapshot with reference ProfileBuilder.

This tool creates temporary local extension directories. It removes remote
dependency URLs from *temporary metadata copies only*, because the complete
dependency closure is already supplied explicitly. Original snapshot bytes
remain unchanged. Requires: pip install ocdsextensionregistry==0.7.0
"""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import warnings
from pathlib import Path
from urllib.parse import urljoin

from scripts.build_candidate_ocds_schema import canonical_bytes
from scripts.compare_ocds_schema_precedence import (
    build_in_order, normalize_validation_schema, topological_order,
)
from scripts.verify_ocds_schema_snapshot import audit_snapshot


def prepare_local_inputs(snapshot: Path, tmp: Path):
    audit_snapshot(snapshot)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    assets = {
        entry["source_url"]: (entry["kind"], (snapshot / entry["file"]).read_bytes())
        for entry in manifest["files"]
    }
    cores = [json.loads(raw) for kind, raw in assets.values() if kind == "core"]
    if len(cores) != 1:
        raise ValueError("Expected one core schema")
    metadata = {
        url: json.loads(raw) for url, (kind, raw) in assets.items()
        if kind == "metadata"
    }
    # Supplying the complete closure explicitly avoids fetching live dependencies.
    paths = []
    for i, url in enumerate(sorted(metadata)):
        folder = tmp / f"extension-{i:03d}"
        folder.mkdir()
        doc = dict(metadata[url])
        doc.pop("dependencies", None)
        doc.pop("testDependencies", None)
        (folder / "extension.json").write_bytes(canonical_bytes(doc))
        for schema_name in doc.get("schemas", []):
            patch_url = urljoin(url, schema_name)
            kind, content = assets[patch_url]
            if kind != "patch":
                raise ValueError(f"Invalid patch entry: {patch_url}")
            (folder / schema_name).write_bytes(content)
        paths.append(folder.resolve().as_uri() + "/")
    return cores[0], metadata, {
        url: json.loads(raw) for url, (kind, raw) in assets.items() if kind == "patch"
    }, paths



def compare_reference(snapshot: Path):
    """Compare using the reference merger with only verified, cached patch bytes."""
    try:
        from ocdsextensionregistry import ProfileBuilder
        from ocdsextensionregistry.extension_version import ExtensionVersion
        from importlib.metadata import version
        from unittest.mock import patch as monkeypatch
    except ImportError as exc:
        raise RuntimeError("Install ocdsextensionregistry==0.7.0") from exc
    installed = version("ocdsextensionregistry")
    if installed != "0.7.0":
        raise ValueError(f"Expected ocdsextensionregistry 0.7.0, found {installed}")

    audit_snapshot(snapshot)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    assets = {
        item["source_url"]: (item["kind"], (snapshot / item["file"]).read_bytes())
        for item in manifest["files"]
    }
    core = [json.loads(raw) for kind, raw in assets.values() if kind == "core"][0]
    metadata = {
        url: json.loads(raw) for url, (kind, raw) in assets.items() if kind == "metadata"
    }
    patches = {
        url: raw.decode("utf-8") for url, (kind, raw) in assets.items() if kind == "patch"
    }
    patch_objects = {url: json.loads(raw) for url, raw in patches.items()}
    required = {
        urljoin(url, "release-schema.json")
        for url, data in metadata.items()
        if "release-schema.json" in data.get("schemas", [])
    }

    def reference_for(order):
        accessed = []
        def offline_remote(extension, name, default=None):
            if name != "release-schema.json":
                raise ValueError(f"Unexpected reference file request: {name}")
            url = extension.get_url(name)
            if url in patches:
                accessed.append(url)
                return patches[url]
            origin = extension.get_url("extension.json")
            if origin in metadata and name not in metadata[origin].get("schemas", []):
                return "{}" if default is None else default
            raise ValueError(f"Missing verified reference patch: {url}")
        # The original ProfileBuilder uses HTTP-only ExtensionVersion.remote.
        # Override that single method only during the in-memory comparison.
        with monkeypatch.object(ExtensionVersion, "remote", offline_remote):
            reference = ProfileBuilder("1__1__5", order).patched_release_schema(
                schema=json.loads(json.dumps(core))
            )
        if set(accessed) != required or len(accessed) != len(required):
            raise ValueError("The reference builder did not use every required patch once")
        return reference, len(accessed)

    def digest(value):
        return hashlib.sha256(canonical_bytes(normalize_validation_schema(value))).hexdigest()

    order_a = topological_order(metadata)
    order_b = topological_order(metadata, reverse=True)
    reference_a, used_a = reference_for(order_a)
    reference_b, used_b = reference_for(order_b)
    local_a = build_in_order(core, metadata, patch_objects, order_a)
    local_b = build_in_order(core, metadata, patch_objects, order_b)
    ref_hashes = [digest(reference_a), digest(reference_b)]
    local_hashes = [digest(local_a), digest(local_b)]
    matched = ref_hashes == local_hashes
    return {
        "status": "REFERENCE_NORMALIZED_MATCH" if matched else "REFERENCE_DIFFERENCE",
        "reference_library": f"ocdsextensionregistry=={installed}",
        "extension_count": len(metadata),
        "release_patches_consumed_a": used_a,
        "release_patches_consumed_b": used_b,
        "reference_normalized_hashes": ref_hashes,
        "local_normalized_hashes": local_hashes,
        "match": matched,
        "note": "Reference merger uses verified offline patch bytes, not live URLs; "
                "historical publisher schema version remains unverified.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-2")
    args = parser.parse_args()
    try:
        report = compare_reference(args.snapshot_dir)
        print(json.dumps(report, indent=2))
        if not report["match"]:
            parser.exit(1, "Reference schema differs; do not compile.\n")
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Reference comparison failed: {exc}\n")


if __name__ == "__main__":
    main()
