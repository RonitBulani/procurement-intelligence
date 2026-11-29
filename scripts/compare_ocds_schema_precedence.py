"""Compare validation-relevant OCDS schema results under alternative patch precedence.

Offline read-only. A matching fingerprint establishes equivalence only
for the two tested valid orders, not equivalence with official ProfileBuilder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin

from scripts.build_candidate_ocds_schema import canonical_bytes, merge_patch
from scripts.verify_ocds_schema_snapshot import audit_snapshot


def normalize_validation_schema(value, *, mapping=False):
    """Ignore schema annotations without discarding fields named title/description.

    JSON Schema 'properties', 'definitions', and 'patternProperties' contain
    maps of *names to schemas*, not schema keywords. These names are retained.
    Other subschemas are visited recursively. Only singleton type arrays
    are normalized; ordinary arrays (including enum and required) stay intact.
    """
    if isinstance(value, list):
        return [normalize_validation_schema(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for key, item in value.items():
        if not mapping and key in {"title", "description"}:
            continue
        if not mapping and key == "type" and isinstance(item, list) and len(item) == 1:
            out[key] = normalize_validation_schema(item[0])
        else:
            out[key] = normalize_validation_schema(
                item, mapping=(not mapping and key in {
                    "properties", "definitions", "patternProperties", "$defs"
                })
            )
    return out


def build_in_order(core, metadata, patches, order):
    state = core
    done = set()
    for url in order:
        if not set(metadata[url].get("dependencies", [])) <= done:
            raise ValueError(f"Invalid extension dependency order at {url}")
        if "release-schema.json" in metadata[url].get("schemas", []):
            state = merge_patch(state, patches[urljoin(url, "release-schema.json")])
        done.add(url)
    if done != set(metadata):
        raise ValueError("Incomplete extension ordering")
    return state


def topological_order(metadata, *, reverse=False):
    unresolved = set(metadata)
    done = []
    while unresolved:
        available = [
            url for url in unresolved
            if set(metadata[url].get("dependencies", [])) <= set(done)
        ]
        if not available:
            raise ValueError("Cyclic or missing dependencies")
        chosen = sorted(available, reverse=reverse)[0]
        done.append(chosen)
        unresolved.remove(chosen)
    return done


def compare_precedence(snapshot: Path):
    audit = audit_snapshot(snapshot)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    assets = {}
    for item in manifest["files"]:
        assets[item["source_url"]] = (
            item["kind"],
            json.loads((snapshot / item["file"]).read_text(encoding="utf-8"))
        )
    core = [doc for kind, doc in assets.values() if kind == "core"]
    if len(core) != 1:
        raise ValueError("Expected exactly one core schema")
    metadata = {url: doc for url, (kind, doc) in assets.items() if kind == "metadata"}
    patches = {url: doc for url, (kind, doc) in assets.items() if kind == "patch"}

    order_a = topological_order(metadata)
    order_b = topological_order(metadata, reverse=True)
    a = build_in_order(core[0], metadata, patches, order_a)
    b = build_in_order(core[0], metadata, patches, order_b)

    exact_a = hashlib.sha256(canonical_bytes(a)).hexdigest()
    exact_b = hashlib.sha256(canonical_bytes(b)).hexdigest()
    normalized_a = normalize_validation_schema(a)
    normalized_b = normalize_validation_schema(b)
    semantic_a = hashlib.sha256(canonical_bytes(normalized_a)).hexdigest()
    semantic_b = hashlib.sha256(canonical_bytes(normalized_b)).hexdigest()
    equivalent = normalized_a == normalized_b
    return {
        "status": "VALIDATION_STRUCTURE_MATCH" if equivalent else "BLOCKED_SEMANTIC_DIFFERENCE",
        "verified_assets": audit["verified_assets"],
        "extension_count": len(metadata),
        "patch_count": len(patches),
        "extension_orders_identical": order_a == order_b,
        "exact_schema_hash_a": exact_a,
        "exact_schema_hash_b": exact_b,
        "normalized_schema_hash_a": semantic_a,
        "normalized_schema_hash_b": semantic_b,
        "normalized_structure_equal": equivalent,
        "note": "Compares two dependency-respecting extension orders, removing title/"
                "description annotations and normalizing singleton type arrays. "
                "This is NOT an independent reference ProfileBuilder comparison and "
                "does not establish historical publisher schema fidelity.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-2")
    args = parser.parse_args()
    try:
        report = compare_precedence(args.snapshot_dir)
        print(json.dumps(report, indent=2))
        if not report["normalized_structure_equal"]:
            parser.exit(1, "Schema validation structure differs across orderings.\n")
    except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Schema precedence comparison failed: {exc}\n")


if __name__ == "__main__":
    main()
