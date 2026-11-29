"""Offline tests for exporting the verified patched release schema."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.export_verified_ocds_schema import prepare_verified_schema, save_verified_schema
from scripts.build_candidate_ocds_schema import canonical_bytes
from scripts.compare_ocds_schema_precedence import build_in_order, normalize_validation_schema
from tests_python.test_candidate_schema_build import fixture


def reference_stub(snapshot):
    manifest = json.loads((snapshot / "manifest.json").read_text())
    assets = {i["source_url"]: (i["kind"], json.loads(
        (snapshot / i["file"]).read_text())) for i in manifest["files"]}
    metadata = {url: obj for url, (kind, obj) in assets.items() if kind == "metadata"}
    patches = {url: obj for url, (kind, obj) in assets.items() if kind == "patch"}
    core = next(obj for kind, obj in assets.values() if kind == "core")
    from scripts.compare_ocds_schema_precedence import topological_order
    digest = hashlib.sha256(canonical_bytes(normalize_validation_schema(
        build_in_order(core, metadata, patches, topological_order(metadata))
    ))).hexdigest()
    return {"status": "REFERENCE_NORMALIZED_MATCH", "match": True,
            "release_patches_consumed_a": 2, "release_patches_consumed_b": 2,
            "reference_normalized_hashes": [digest, digest],
            "reference_library": "test-stub"}


class VerifiedSchemaExportTests(unittest.TestCase):
    def test_refuses_bad_reference_result_without_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "inputs"
            folder.mkdir()
            fixture(folder)
            dest = Path(tmp) / "schema"
            def invalid(_):
                return {"status": "REFERENCE_DIFFERENCE", "match": False}
            with self.assertRaisesRegex(ValueError, "not passed"):
                save_verified_schema(folder, dest, invalid)
            self.assertFalse(dest.exists())

    def test_source_provenance_and_repeatable_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "inputs"
            folder.mkdir()
            fixture(folder)
            schema_a, report_a = prepare_verified_schema(folder, reference_stub)
            schema_b, report_b = prepare_verified_schema(folder, reference_stub)
            self.assertEqual(report_a, report_b)
            self.assertEqual(schema_a, schema_b)
            dest = Path(tmp) / "schema"
            report_saved = save_verified_schema(folder, dest, reference_stub)
            self.assertEqual(report_saved, report_a)
            self.assertEqual(hashlib.sha256(
                (dest / "release-schema.json").read_bytes()
            ).hexdigest(), report_a["schema_sha256"])
            with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
                save_verified_schema(folder, dest, reference_stub)

    def test_inconsistent_reference_fingerprint_blocks_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "inputs"
            folder.mkdir()
            fixture(folder)
            def wrong(path):
                r = reference_stub(path)
                r["reference_normalized_hashes"] = ["0", "0"]
                return r
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                prepare_verified_schema(folder, wrong)


if __name__ == "__main__":
    unittest.main()
