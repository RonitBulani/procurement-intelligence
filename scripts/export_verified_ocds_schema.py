"""Export a source-verified patched OCDS release schema for offline compilation.

Requires the optional pinned reference tool and a successful independent
comparison. Never changes source snapshots or database files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin

from scripts.build_candidate_ocds_schema import canonical_bytes
from scripts.compare_ocds_profile_reference import compare_reference
from scripts.compare_ocds_schema_precedence import (
    build_in_order, normalize_validation_schema, topological_order,
)
from scripts.verify_ocds_schema_snapshot import audit_snapshot


def prepare_verified_schema(snapshot: Path, reference_check=compare_reference) -> tuple[dict, dict]:
    integrity = audit_snapshot(snapshot)
    reference = reference_check(snapshot)
    if (reference.get("status") != "REFERENCE_NORMALIZED_MATCH"
            or reference.get("match") is not True):
        raise ValueError("Reference profile validation has not passed")
    if (reference.get("release_patches_consumed_a") != integrity["release_schema_patches"]
            or reference.get("release_patches_consumed_b") != integrity["release_schema_patches"]):
        raise ValueError("Reference comparison did not consume all release patches")
    manifest_raw = (snapshot / "manifest.json").read_bytes()
    manifest = json.loads(manifest_raw)
    assets = {}
    for item in manifest["files"]:
        assets[item["source_url"]] = (
            item["kind"],
            json.loads((snapshot / item["file"]).read_text(encoding="utf-8")),
        )
    cores = [obj for kind, obj in assets.values() if kind == "core"]
    if len(cores) != 1:
        raise ValueError("Expected exactly one core release schema")
    metadata = {url: obj for url, (kind, obj) in assets.items() if kind == "metadata"}
    patches = {url: obj for url, (kind, obj) in assets.items() if kind == "patch"}
    order_a = topological_order(metadata)
    order_b = topological_order(metadata, reverse=True)
    a = build_in_order(cores[0], metadata, patches, order_a)
    b = build_in_order(cores[0], metadata, patches, order_b)
    normalized_a = normalize_validation_schema(a)
    normalized_b = normalize_validation_schema(b)
    if normalized_a != normalized_b:
        raise ValueError("Extension precedence changes validation structure")
    normalized_sha = hashlib.sha256(canonical_bytes(normalized_a)).hexdigest()
    ref_hashes = reference.get("reference_normalized_hashes")
    if ref_hashes != [normalized_sha, normalized_sha]:
        raise ValueError("Reference fingerprint does not match the selected schema")
    # Keep the full schema, including annotations, in a deterministic order.
    schema_raw = canonical_bytes(a)
    report = {
        "status": "VERIFIED_PATCHED_SCHEMA",
        "schema_filename": "release-schema.json",
        "schema_sha256": hashlib.sha256(schema_raw).hexdigest(),
        "normalized_schema_sha256": normalized_sha,
        "source_manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
        "source_asset_hashes": integrity["source_asset_hashes"],
        "extension_order": order_a,
        "extension_count": len(metadata),
        "release_patches": integrity["release_schema_patches"],
        "reference_library": reference.get("reference_library"),
        "note": "Deterministic schema from retained sources; historical publisher "
                "extension fidelity, real release validation, and completeness of "
                "observed process histories remain unverified.",
    }
    return a, report


def save_verified_schema(snapshot: Path, target: Path, reference_check=compare_reference) -> dict:
    if target.exists():
        raise ValueError(f"Refusing to overwrite output directory: {target}")
    schema, report = prepare_verified_schema(snapshot, reference_check)
    # Everything expensive and failure-prone happens before output creation.
    target.mkdir(parents=True, exist_ok=False)
    try:
        with (target / "release-schema.json").open("xb") as stream:
            stream.write(canonical_bytes(schema))
        with (target / "manifest.json").open("xb") as stream:
            stream.write(canonical_bytes(report))
    except Exception:
        # Preserve errors; never leave an apparently successful partial artifact.
        for filename in ("release-schema.json", "manifest.json"):
            (target / filename).unlink(missing_ok=True)
        target.rmdir()
        raise
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-2")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "verified-release-schema-1")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        if args.execute:
            report = save_verified_schema(args.snapshot_dir, args.output_dir)
            report["mode"] = "execute"
        else:
            _, report = prepare_verified_schema(args.snapshot_dir)
            report["mode"] = "dry-run"
        print(json.dumps(report, indent=2))
    except (ValueError, OSError, TypeError, KeyError, RuntimeError,
            json.JSONDecodeError) as exc:
        parser.exit(1, f"Verified schema export failed: {exc}\n")


if __name__ == "__main__":
    main()
