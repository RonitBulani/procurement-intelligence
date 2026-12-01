"""Offline integration tests for targeted backfill bridge and isolated SQLite."""
import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from scripts.bridge_ocds_targeted_backfill import bridge
from scripts.prepare_ocds_analytical_rows import stable_json
from scripts.retrieve_targeted_ocds_history import sha, resource_url

OCID = "ocds-h6vhtk-0582f9"


class TargetedBridgeTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.source = self.root / "targeted"
        self.source.mkdir()
        self.output = self.root / "bridge"
        self.releases = [
            {"ocid": OCID, "id": "r-1", "date": "2025-01-01T00:00:00Z"},
            {"ocid": OCID, "id": "r-2", "date": "2026-01-01T00:00:00Z"},
        ]
        raw = stable_json({"version": "1.1", "releases": self.releases})
        (self.source / (OCID + ".json")).write_bytes(raw)
        manifest = {
            "status": "TARGETED_BACKFILL_CAPTURED", "mode": "execute",
            "saved": True, "max_processes": 1,
            "targets": [{
                "ocid": OCID, "url": resource_url(OCID),
                "response_sha256": sha(raw), "response_bytes": len(raw),
                "returned_release_count": 2, "returned_release_ids": ["r-1", "r-2"],
                "observed_release_ids": ["r-2"],
                "new_release_ids": ["r-1"], "observed_ids_not_returned": []
            }],
            "file_sha256": {OCID + ".json": sha(raw)},
        }
        (self.source / "manifest.json").write_bytes(stable_json(manifest))

    def test_offline_writes_nothing(self):
        result = bridge(self.source, self.output)
        self.assertEqual(result["status"], "OCDS_TARGETED_CAPTURE_BRIDGE_OFFLINE_PLAN")
        self.assertFalse(self.output.exists())

    def test_local_bridge_creates_isolated_verified_capture(self):
        result = bridge(self.source, self.output, execute_local_only=True)
        self.assertEqual(result["status"], "OCDS_TARGETED_CAPTURE_BRIDGE_LOCAL_SAVED")
        self.assertEqual(result["release_count"], 2)
        self.assertFalse(result["cloud_changes"])
        capture = json.loads((self.output / "capture-manifest.json").read_bytes())
        self.assertTrue(capture["locally_reconciled"])
        self.assertEqual(capture["source_sha256"],
                         sha((self.output / "publisher-release-package.json").read_bytes()))
        with closing(sqlite3.connect(str(self.output / "releases.sqlite"))) as database:
            self.assertEqual(database.execute(
                "SELECT COUNT(*) FROM release_versions WHERE ocid=?", (OCID,)
            ).fetchone()[0], 2)

    def test_duplicate_output_is_rejected(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "overwrite"):
            bridge(self.source, self.output)

    def test_source_checksum_tamper_rejected(self):
        (self.source / (OCID + ".json")).write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "hash or byte count"):
            bridge(self.source, self.output)

    def test_malformed_release_inventory_rejected(self):
        path = self.source / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["targets"][0]["returned_release_ids"] = ["wrong"]
        path.write_bytes(stable_json(manifest))
        with self.assertRaisesRegex(ValueError, "release inventory mismatch"):
            bridge(self.source, self.output)

    def test_missing_old_release_rejected(self):
        path = self.source / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["targets"][0]["observed_release_ids"] = ["r-3"]
        manifest["targets"][0]["new_release_ids"] = ["r-1", "r-2"]
        manifest["targets"][0]["observed_ids_not_returned"] = ["r-3"]
        path.write_bytes(stable_json(manifest))
        with self.assertRaisesRegex(ValueError, "missing observed"):
            bridge(self.source, self.output)


if __name__ == "__main__":
    unittest.main()
