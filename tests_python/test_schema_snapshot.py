"""Offline source-schema snapshot tests (no real network requests)."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.snapshot_ocds_schemas import snapshot, source_urls, CORE_SCHEMA_URL


def fixture():
    return {"distinct_schema_profiles": [{
        "version": "1.1",
        "extensions": ["https://raw.githubusercontent.com/example/extension/main/extension.json"],
    }], "source_pages_sha256": "sample"}


class SchemaSnapshotTests(unittest.TestCase):
    def test_url_inventory_includes_versioned_core(self):
        urls = source_urls(fixture())
        self.assertEqual(urls[0], CORE_SCHEMA_URL)
        self.assertEqual(len(urls), 2)

    def test_rejects_multiple_profiles(self):
        data = fixture()
        data["distinct_schema_profiles"].append(dict(data["distinct_schema_profiles"][0]))
        with self.assertRaisesRegex(ValueError, "exactly one"):
            source_urls(data)

    def test_rejects_off_domain_extension(self):
        data = fixture()
        data["distinct_schema_profiles"][0]["extensions"] = [
            "https://example.org/extension.json"
        ]
        with self.assertRaisesRegex(ValueError, "Untrusted"):
            source_urls(data)

    def test_snapshot_checksums_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            inventory = base / "inventory.json"
            inventory.write_text(json.dumps(fixture()), encoding="utf-8")
            output = base / "snapshot"
            def fake_fetch(url):
                return (json.dumps({"properties": {}, "definitions": {}})
                        if url == CORE_SCHEMA_URL else json.dumps({"name": "example"})).encode()
            result = snapshot(inventory, output, fetcher=fake_fetch)
            self.assertEqual(len(result["files"]), 2)
            first = result["files"][0]
            self.assertEqual(
                first["sha256"],
                hashlib.sha256((output / first["file"]).read_bytes()).hexdigest(),
            )
            with self.assertRaises(FileExistsError):
                snapshot(inventory, output, fetcher=fake_fetch)

    def test_invalid_download_creates_no_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            inventory = base / "inventory.json"
            inventory.write_text(json.dumps(fixture()), encoding="utf-8")
            output = base / "snapshot"
            def fake_fetch(url):
                return (b'{"properties":{},"definitions":{}}'
                        if url == CORE_SCHEMA_URL else b'invalid')
            with self.assertRaises(json.JSONDecodeError):
                snapshot(inventory, output, fetcher=fake_fetch)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
