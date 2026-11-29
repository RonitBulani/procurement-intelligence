"""Explain conflicting OCDS schema patch values without choosing a winner.

Offline and read-only. Requires a complete, hash-verified schema snapshot.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urljoin

from scripts.build_candidate_ocds_schema import build_candidate
from scripts.verify_ocds_schema_snapshot import audit_snapshot


def at_path(value: dict, path: str):
    node = value
    for token in path.split("/"):
        if not isinstance(node, dict) or token not in node:
            raise ValueError(f"Conflict path not present in extension patch: {path}")
        node = node[token]
    return node


def diagnose(directory: Path) -> dict:
    audit_snapshot(directory)
    _, report = build_candidate(directory)
    if report["status"] != "BLOCKED_CONFLICTS":
        return {"status": report["status"], "conflict_count": 0, "conflicts": []}
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    assets = {
        entry["source_url"]: json.loads((directory / entry["file"]).read_text(encoding="utf-8"))
        for entry in manifest["files"]
    }
    details = []
    for conflict in report["conflicts"]:
        left = conflict["first_extension"]
        right = conflict["second_extension"]
        path = conflict["path"]
        first = at_path(assets[urljoin(left, "release-schema.json")], path)
        second = at_path(assets[urljoin(right, "release-schema.json")], path)
        last_key = path.split("/")[-1]
        classification = (
            "documentation-only" if last_key in ("title", "description")
            else "schema-semantic-change"
        )
        details.append({
            "path": path,
            "classification": classification,
            "first_extension": left,
            "first_value": first,
            "second_extension": right,
            "second_value": second,
        })
    return {
        "status": "CONFLICT_DIAGNOSIS",
        "conflict_count": report["conflict_count"],
        "documentation_only": sum(item["classification"] == "documentation-only"
                                  for item in details),
        "schema_semantic_changes": sum(item["classification"] == "schema-semantic-change"
                                       for item in details),
        "conflicts": details,
        "next_action": "Compare against the official OCDS profile builder and validate "
                       "semantic differences; no automatic override or schema output.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path,
                        default=Path("local_sources") / "schemas" / "schema-profile-2")
    args = parser.parse_args()
    try:
        print(json.dumps(diagnose(args.snapshot_dir), indent=2, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Schema conflict diagnosis failed: {exc}\n")


if __name__ == "__main__":
    main()
