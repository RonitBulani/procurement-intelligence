"""Offline unit tests for smoke-test integrity gates and merge assertions."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.smoke_test_ocds_compiler import (
    check_compiled, controlled_releases, verify_schema_artifact,
)


def fake_artifact(folder):
    schema = folder / "release-schema.json"
    raw = json.dumps({"$schema": "http://json-schema.org/draft-04/schema#",
                      "properties": {key: {"omitWhenMerged": True}
                                     for key in ("id", "date", "tag")}}).encode()
    schema.write_bytes(raw)
    (folder / "manifest.json").write_text(json.dumps({
        "status": "VERIFIED_PATCHED_SCHEMA",
        "schema_filename": schema.name,
        "schema_sha256": hashlib.sha256(raw).hexdigest(),
        "reference_library": "ocdsextensionregistry==0.7.0",
        "source_manifest_sha256": "fixture",
    }), encoding="utf-8")
    return schema


class CompilerSmokeGateTests(unittest.TestCase):
    def test_accepts_hash_verified_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            schema = fake_artifact(Path(tmp))
            result = verify_schema_artifact(schema)
            self.assertEqual(result["schema_sha256"],
                             hashlib.sha256(schema.read_bytes()).hexdigest())

    def test_rejects_modified_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            schema = fake_artifact(Path(tmp))
            schema.write_text(schema.read_text() + " ")
            with self.assertRaisesRegex(ValueError, "do not match"):
                verify_schema_artifact(schema)

    def test_compiled_fixture_assertions(self):
        sample = {
            "ocid": "ocds-test-compiler-1", "tag": ["compiled"],
            "date": "2026-01-03T00:00:00Z", "initiationType": "tender",
            "tender": {"id": "t-1", "title": "Updated tender"},
            "awards": [
                {"id": "a-1", "status": "active",
                 "value": {"amount": 1400, "currency": "GBP"}},
                {"id": "a-2", "status": "active",
                 "value": {"amount": 500, "currency": "GBP"}},
            ],
        }
        check_compiled(sample)
        sample["tender"]["description"] = "Stale"
        with self.assertRaisesRegex(ValueError, "null deletion"):
            check_compiled(sample)

    def test_controlled_releases_are_three_chronological_releases(self):
        releases = controlled_releases()
        self.assertEqual([r["id"] for r in releases], ["r1", "r2", "r3"])
        self.assertEqual([r["date"] for r in releases], sorted(
            r["date"] for r in releases
        ))


if __name__ == "__main__":
    unittest.main()
