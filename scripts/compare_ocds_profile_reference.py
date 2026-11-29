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
    try:
        from ocdsextensionregistry import ProfileBuilder
        from ocdsextensionregistry.exceptions import ExtensionWarning
        from importlib.metadata import version
    except ImportError as exc:
        raise RuntimeError(
            "Install the pinned optional reference tool: "
            "python -m pip install ocdsextensionregistry==0.7.0"
        ) from exc
    installed = version("ocdsextensionregistry")
    if installed != "0.7.0":
        raise ValueError(f"Expected ocdsextensionregistry 0.7.0, found {installed}")
    with tempfile.TemporaryDirectory() as tmp:
        core, metadata, patches, paths = prepare_local_inputs(snapshot, Path(tmp))
        # file:// URIs work on Windows; raw C: paths are mistaken for URL schemes.
        # Treat skipped-extension warnings as hard failures.
        with warnings.catch_warnings():
            warnings.simplefilter("error", ExtensionWarning)
            reference = ProfileBuilder("1__1__5", paths).patched_release_schema(schema=core)
        order_a = topological_order(metadata)
        order_b = topological_order(metadata, reverse=True)
        local_a = build_in_order(core, metadata, patches, order_a)
        local_b = build_in_order(core, metadata, patches, order_b)
    if not isinstance(reference, dict):
        raise ValueError("Reference builder did not return a schema object")
    if normalize_validation_schema(reference) == normalize_validation_schema(core):
        raise ValueError("Reference builder returned unchanged core schema; patches not applied")
    normalized = normalize_validation_schema(reference)
    ref_digest = hashlib.sha256(canonical_bytes(normalized)).hexdigest()
    digests = [
        hashlib.sha256(canonical_bytes(normalize_validation_schema(obj))).hexdigest()
        for obj in (local_a, local_b)
    ]
    matched = ref_digest in digests
    return {
        "status": "REFERENCE_NORMALIZED_MATCH" if matched else "REFERENCE_DIFFERENCE",
        "reference_library": f"ocdsextensionregistry=={installed}",
        "extension_count": len(metadata),
        "reference_normalized_sha256": ref_digest,
        "local_normalized_sha256_a": digests[0],
        "local_normalized_sha256_b": digests[1],
        "match": matched,
        "note": "Local-only test using temporary extension directories and "
                "dependencies omitted from temporary metadata because the full closure "
                "is explicitly included. This is an independent library algorithm check, "
                "NOT a proof of exact historical publisher extension versions.",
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
