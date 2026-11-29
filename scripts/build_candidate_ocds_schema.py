"""Build a candidate OCDS release schema offline, refusing ambiguous patch conflicts.

This is a controlled engineering validation build, not a claim of publisher
schema fidelity. Requires prior snapshot verification.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from urllib.parse import urljoin

from scripts.verify_ocds_schema_snapshot import audit_snapshot


def canonical_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")) + "\n").encode("utf-8")


def merge_patch(target, patch):
    """RFC 7396 JSON Merge Patch (null removes a key)."""
    if not isinstance(patch, dict):
        return copy.deepcopy(patch)
    result = copy.deepcopy(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict):
            result[key] = merge_patch(result.get(key), value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def leaf_changes(patch, prefix=()):
    """Report leaf-level patch assignments. Empty dict is a no-op."""
    if not isinstance(patch, dict):
        yield prefix, patch
    else:
        for key, value in patch.items():
            path = (*prefix, key)
            if isinstance(value, dict):
                yield from leaf_changes(value, path)
            else:
                yield path, value


def build_candidate(snapshot: Path):
    audit_snapshot(snapshot)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    assets = {}
    for entry in manifest["files"]:
        assets[entry["source_url"]] = (
            entry["kind"],
            json.loads((snapshot / entry["file"]).read_text(encoding="utf-8")),
        )
    core = [doc for kind, doc in assets.values() if kind == "core"]
    if len(core) != 1:
        raise ValueError("Expected exactly one core release schema")
    meta = {url: doc for url, (kind, doc) in assets.items() if kind == "metadata"}
    dependencies = {
        url: set(doc.get("dependencies", [])) for url, doc in meta.items()
    }
    remaining = set(meta)
    ordered = []
    while remaining:
        ready = sorted(url for url in remaining if dependencies[url] <= set(ordered))
        if not ready:
            raise ValueError("Cyclic or unresolved extension dependencies")
        ordered.extend(ready)
        remaining.difference_update(ready)

    candidate = copy.deepcopy(core[0])
    owners = defaultdict(list)
    conflicts = []
    patch_count = 0
    for url in ordered:
        if "release-schema.json" not in meta[url].get("schemas", []):
            continue
        patch_url = urljoin(url, "release-schema.json")
        patch = assets[patch_url][1]
        # Dependencies can intentionally override their parents. Unrelated
        # extensions should not silently overwrite distinct leaf values.
        ancestors = set()
        pending = list(dependencies[url])
        while pending:
            dep = pending.pop()
            if dep in ancestors:
                continue
            ancestors.add(dep)
            pending.extend(dependencies.get(dep, ()))
        for path, value in leaf_changes(patch):
            for prior_url, prior_value in owners[path]:
                if (prior_url not in ancestors and url not in dependencies.get(prior_url, set())
                        and prior_value != value):
                    conflicts.append({
                        "path": "/".join(path),
                        "first_extension": prior_url,
                        "second_extension": url,
                    })
            owners[path].append((url, value))
        candidate = merge_patch(candidate, patch)
        patch_count += 1

    if conflicts:
        return None, {
            "status": "BLOCKED_CONFLICTS",
            "release_patches_applied_in_memory": patch_count,
            "conflicts": conflicts[:100],
            "conflict_count": len(conflicts),
            "note": "Conflicting unrelated extension edits require manual resolution "
                    "or validation against the reference profile builder.",
        }
    return candidate, {
        "status": "CANDIDATE_BUILT",
        "release_patches_applied": patch_count,
        "extensions_in_order": ordered,
        "compiled_schema_sha256": hashlib.sha256(canonical_bytes(candidate)).hexdigest(),
        "note": "Candidate only: validate against reference tooling and observed release "
                "data before using for analytics.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-2")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "patched-candidate-1")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        schema, report = build_candidate(args.snapshot_dir)
        report["mode"] = "execute" if args.execute else "dry-run"
        print(json.dumps(report, indent=2))
        if schema is None:
            parser.exit(1, "Patch conflicts detected; no output written.\n")
        if args.execute:
            if args.output_dir.exists():
                raise ValueError(f"Refusing to overwrite: {args.output_dir}")
            # No output until the full in-memory merge passed.
            args.output_dir.mkdir(parents=True, exist_ok=False)
            with (args.output_dir / "release-schema.json").open("xb") as file:
                file.write(canonical_bytes(schema))
            with (args.output_dir / "manifest.json").open("xb") as file:
                file.write(canonical_bytes(report))
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Schema build failed: {exc}\n")


if __name__ == "__main__":
    main()
