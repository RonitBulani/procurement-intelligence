"""Offline source-profile inventory tests."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.inventory_ocds_schema import schema_inventory


def write_window(path, *, version="1.1", extensions=None, completed=True):
    path.mkdir()
    package = {"version": version, "extensions": extensions or [],
               "releases": [{"ocid": "ocds-test-a", "id": "r1"}],
               "links": {"next": None}}
    raw = json.dumps(package).encode()
    (path / "page-00001.json").write_bytes(raw)
    (path / "checkpoint.json").write_text(json.dumps({
        "completed": completed, "total_releases": 1,
        "pages": [{"file": "page-00001.json",
                   "release_count": 1, "sha256": hashlib.sha256(raw).hexdigest()}],
    }), encoding="utf-8")


class SchemaInventoryTests(unittest.TestCase):
    def test_counts_versions_and_extensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "source"
            write_window(folder, extensions=["https://example.org/extension.json"])
            result = schema_inventory([folder])
            self.assertEqual(result["packages_checked"], 1)
            self.assertEqual(result["ocds_versions_by_page"], {"1.1": 1})
            self.assertEqual(
                result["extensions_by_page"],
                {"https://example.org/extension.json": 1}
            )

    def test_repeatable_fingerprint(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "source"
            write_window(folder)
            self.assertEqual(schema_inventory([folder])["source_pages_sha256"],
                             schema_inventory([folder])["source_pages_sha256"])

    def test_rejects_incomplete_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "source"
            write_window(folder, completed=False)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                schema_inventory([folder])

    def test_rejects_bad_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "source"
            write_window(folder, extensions=["http://invalid/extension.json"])
            with self.assertRaisesRegex(ValueError, "Invalid extension"):
                schema_inventory([folder])


if __name__ == "__main__":
    unittest.main()
