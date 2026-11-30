"""Offline coverage for targeted publisher-history snapshot capture."""
import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from scripts.capture_ocds_incremental_history import capture
from scripts.store_ocds_releases import SCHEMA, canonical_release


class CaptureIncrementalHistoryTests(unittest.TestCase):
    OCID = "ocds-h6vhtk-07c63d"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root / "releases.sqlite"
        self.release = {
            "ocid": self.OCID, "id": "112830-2026",
            "date": "2026-11-29T12:00:18Z",
            "tender": {"id": "t-1"},
        }
        ocid, rid, digest, payload = canonical_release(self.release)
        with closing(sqlite3.connect(self.database)) as db:
            db.executescript(SCHEMA)
            with db:
                db.execute(
                    "INSERT INTO release_versions VALUES (?, ?, ?, ?, ?, ?)",
                    (ocid, rid, digest, self.release["date"], payload, "2026-11-29T12:10:00Z"),
                )

    def package(self, release=None):
        return json.dumps({"version": "1.1", "releases": [release or self.release]}).encode()

    def test_matching_published_release_is_saved_without_warehouse_change(self):
        output = self.root / "capture"
        raw = self.package()
        result = capture(self.OCID, self.database, output, fetcher=lambda _url: raw)
        self.assertTrue(result["locally_reconciled"])
        self.assertFalse(result["cloud_changes"])
        self.assertEqual((output / "publisher-release-package.json").read_bytes(), raw)
        self.assertEqual(json.loads((output / "capture-manifest.json").read_text())["ocid"], self.OCID)

    def test_changed_publisher_release_rejected_without_output(self):
        output = self.root / "capture"
        altered = {**self.release, "tender": {"id": "different"}}
        with self.assertRaisesRegex(ValueError, "differ"):
            capture(self.OCID, self.database, output, fetcher=lambda _url: self.package(altered))
        self.assertFalse(output.exists())

    def test_existing_capture_is_not_overwritten(self):
        output = self.root / "capture"
        output.mkdir()
        with self.assertRaisesRegex(ValueError, "overwrite"):
            capture(self.OCID, self.database, output, fetcher=lambda _url: self.package())


if __name__ == "__main__":
    unittest.main()
