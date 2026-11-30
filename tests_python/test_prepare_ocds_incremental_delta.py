"""Offline tests for source-verified, grain-safe OCDS incremental projection."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.prepare_ocds_incremental_delta import prepare_delta
from scripts.store_ocds_releases import SCHEMA, canonical_release


class PrepareIncrementalDeltaTests(unittest.TestCase):
    OCID = "ocds-h6vhtk-07c63d"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root / "store.sqlite"
        self.capture = self.root / "capture"
        self.capture.mkdir()
        self.schema = self.root / "release-schema.json"
        self.schema.write_text("{}", encoding="utf-8")
        self.release = {
            "ocid": self.OCID,
            "id": "112830-2026",
            "date": "2026-11-29T12:00:18Z",
            "tag": ["tender"],
            "tender": {"id": "tender-1"},
        }
        identity = canonical_release(self.release)
        with closing(sqlite3.connect(self.database)) as db:
            db.executescript(SCHEMA)
            with db:
                db.execute(
                    "INSERT INTO release_versions VALUES (?, ?, ?, ?, ?, ?)",
                    (*identity[:3], self.release["date"], identity[3], "2026-11-29T12:05:00Z"),
                )
        raw = json.dumps({"version": "1.1", "releases": [self.release]}).encode("utf-8")
        import hashlib
        (self.capture / "publisher-release-package.json").write_bytes(raw)
        (self.capture / "capture-manifest.json").write_text(json.dumps({
            "status": "TARGETED_HISTORY_CAPTURED",
            "ocid": self.OCID,
            "source_url": "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages/" + self.OCID,
            "source_sha256": hashlib.sha256(raw).hexdigest(),
            "publisher_release_count": 1,
            "locally_reconciled": True,
            "warehouse_publication_authorized": False,
            "cloud_changes": False,
        }), encoding="utf-8")

    def compiler(self, groups, _schema):
        self.assertEqual(set(groups), {self.OCID})
        return [{
            "ocid": self.OCID,
            "release_count": 1,
            "compiled_release": {
                "ocid": self.OCID,
                "tag": ["compiled"],
                "tender": {"id": "tender-1", "status": "active"},
            },
        }]

    def test_dry_run_is_read_only(self):
        output = self.root / "delta"
        result = prepare_delta(self.capture, self.database, self.schema, output,
                               compiler=self.compiler)
        self.assertEqual(result["status"], "INCREMENTAL_ANALYTICAL_DELTA_VALIDATED")
        self.assertEqual(result["table_row_counts"]["processes"], 1)
        self.assertEqual(result["table_row_counts"]["release_events"], 1)
        self.assertFalse(result["warehouse_publication_authorized"])
        self.assertFalse(output.exists())

    def test_execute_saves_eight_reusable_entity_tables(self):
        output = self.root / "delta"
        result = prepare_delta(self.capture, self.database, self.schema, output,
                               execute=True, compiler=self.compiler)
        self.assertTrue((output / "manifest.json").is_file())
        saved = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["table_row_counts"], result["table_row_counts"])
        self.assertEqual(len(list(output.glob("*.jsonl"))), 8)
        with self.assertRaisesRegex(ValueError, "already exists"):
            prepare_delta(self.capture, self.database, self.schema, output,
                          execute=True, compiler=self.compiler)

    def test_modified_capture_is_rejected(self):
        output = self.root / "delta"
        (self.capture / "publisher-release-package.json").write_text(
            '{"version":"1.1","releases":[]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "checksum"):
            prepare_delta(self.capture, self.database, self.schema, output,
                          compiler=self.compiler)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
