"""Offline smoke-test for ocdsmerge==0.8.0 using the verified local schema.

No SQLite access, API requests, BigQuery writes, or output files.
Uses controlled releases to test ID-based array merging, scalar updates,
null deletions and repeatable compiled output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from scripts.prepare_ocds_processes import stable_json


def verify_schema_artifact(schema: Path) -> dict:
    if not schema.is_file():
        raise ValueError(f"Local compiled release schema not found: {schema}")
    manifest_path = schema.parent / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"Missing schema provenance manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (manifest.get("status") != "VERIFIED_PATCHED_SCHEMA"
            or manifest.get("schema_filename") != schema.name):
        raise ValueError("Schema provenance manifest is not a verified release schema")
    raw = schema.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != manifest.get("schema_sha256"):
        raise ValueError("Schema bytes do not match the provenance manifest")
    if manifest.get("reference_library") != "ocdsextensionregistry==0.7.0":
        raise ValueError("Unexpected schema reference implementation")
    value = json.loads(raw)
    if (not isinstance(value, dict) or value.get("$schema")
            != "http://json-schema.org/draft-04/schema#"):
        raise ValueError("Expected OCDS JSON Schema Draft 4")
    properties = value.get("properties", {})
    if not isinstance(properties, dict) or not all(
            properties.get(k, {}).get("omitWhenMerged") is True
            for k in ("id", "date", "tag")):
        raise ValueError("Missing OCDS merge metadata rules in release schema")
    return {"schema_sha256": digest, "source_manifest_sha256":
            manifest.get("source_manifest_sha256")}


def controlled_releases() -> list[dict]:
    return [
        {
            "ocid": "ocds-test-compiler-1", "id": "r1",
            "date": "2026-01-01T00:00:00Z",
            "tag": ["tender"], "initiationType": "tender",
            "tender": {"id": "t-1", "title": "Original tender",
                       "description": "Description to remove"},
        },
        {
            "ocid": "ocds-test-compiler-1", "id": "r2",
            "date": "2026-01-02T00:00:00Z",
            "tag": ["award"], "initiationType": "tender",
            "tender": {"id": "t-1", "title": "Updated tender"},
            "awards": [{"id": "a-1", "status": "pending",
                        "value": {"amount": 1200, "currency": "GBP"}}],
        },
        {
            "ocid": "ocds-test-compiler-1", "id": "r3",
            "date": "2026-01-03T00:00:00Z",
            "tag": ["awardUpdate"], "initiationType": "tender",
            "tender": {"id": "t-1", "description": None},
            "awards": [
                {"id": "a-1", "status": "active", "value": {"amount": 1400}},
                {"id": "a-2", "status": "active",
                 "value": {"amount": 500, "currency": "GBP"}},
            ],
        },
    ]


def check_compiled(compiled: dict) -> None:
    if not isinstance(compiled, dict):
        raise ValueError("Compiler returned a non-object")
    if (compiled.get("ocid") != "ocds-test-compiler-1"
            or compiled.get("tag") != ["compiled"]
            or compiled.get("initiationType") != "tender"):
        raise ValueError("Compiled OCID, tag or initiation type is incorrect")
    tender = compiled.get("tender", {})
    if (tender.get("id") != "t-1" or tender.get("title") != "Updated tender"
            or "description" in tender):
        raise ValueError("Tender update or null deletion was not merged correctly")
    awards = compiled.get("awards", [])
    if (not isinstance(awards, list) or len(awards) != 2
            or len({a.get("id") for a in awards}) != 2):
        raise ValueError("Awards were not merged by their stable identifiers")
    by_id = {award["id"]: award for award in awards}
    expected = {
        "a-1": {"id": "a-1", "status": "active",
                "value": {"amount": 1400, "currency": "GBP"}},
        "a-2": {"id": "a-2", "status": "active",
                "value": {"amount": 500, "currency": "GBP"}},
    }
    for key, expected_value in expected.items():
        if by_id.get(key) != expected_value:
            raise ValueError(f"Unexpected compiled award state for {key}")
    if compiled.get("date") != "2026-01-03T00:00:00Z":
        raise ValueError("Compiled release does not carry the latest release date")


def smoke_test(schema: Path) -> dict:
    provenance = verify_schema_artifact(schema)
    try:
        installed = version("ocdsmerge")
    except PackageNotFoundError as exc:
        raise ValueError("Install pinned dependency: python -m pip install ocdsmerge==0.8.0") from exc
    if installed != "0.8.0":
        raise ValueError(f"Expected ocdsmerge==0.8.0; found {installed}")
    import ocdsmerge

    releases = controlled_releases()
    input_hash = hashlib.sha256(stable_json(releases)).hexdigest()
    results = []
    for _ in range(2):
        merger = ocdsmerge.Merger(schema=str(schema.resolve()))
        compiled = merger.create_compiled_release(releases)
        check_compiled(compiled)
        results.append(hashlib.sha256(stable_json(compiled)).hexdigest())
    if results[0] != results[1]:
        raise ValueError("Compiler generated different outputs from identical fixture inputs")
    if hashlib.sha256(stable_json(releases)).hexdigest() != input_hash:
        raise ValueError("Compiler unexpectedly modified input releases")
    return {
        "status": "PASS", "mode": "offline-smoke",
        "compiler": f"ocdsmerge=={installed}",
        **provenance,
        "synthetic_releases": len(releases), "synthetic_awards_after_merge": 2,
        "compiled_sha256_run_1": results[0],
        "compiled_sha256_run_2": results[1],
        "warning": "Only controlled fixtures are tested; no real processes were compiled.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", type=Path, default=(
        Path("local_sources") / "schemas" / "verified-release-schema-1"
        / "release-schema.json"
    ))
    args = parser.parse_args()
    try:
        print(json.dumps(smoke_test(args.schema), indent=2))
    except (ValueError, TypeError, OSError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"OCDS compiler smoke test failed: {exc}\n")


if __name__ == "__main__":
    main()
