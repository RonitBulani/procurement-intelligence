"""Tests for building offline ProfileBuilder inputs without network calls."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.compare_ocds_profile_reference import prepare_local_inputs
from tests_python.test_candidate_schema_build import fixture


class ReferenceComparisonInputTests(unittest.TestCase):
    def test_local_materialization_preserves_original_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "source"
            source.mkdir()
            fixture(source)
            before = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in source.glob("*.json")
            }
            temp = base / "local"
            temp.mkdir()
            core, metadata, patches, paths = prepare_local_inputs(source, temp)
            self.assertEqual(len(paths), 2)
            self.assertIn("definitions", core)
            self.assertEqual(len(metadata), 2)
            for name in paths:
                folder = Path(name)
                self.assertTrue((folder / "extension.json").exists())
                self.assertTrue((folder / "release-schema.json").exists())
                self.assertNotIn(
                    "dependencies",
                    json.loads((folder / "extension.json").read_text()),
                )
            after = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in source.glob("*.json")
            }
            self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
