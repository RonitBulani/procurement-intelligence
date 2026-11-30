"""Offline tests: incremental warehouse plan never contacts BigQuery."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.plan_ocds_incremental_warehouse import generate_plan, load_candidate
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema
from scripts.prepare_ocds_processes import stable_json


OCID = "ocds-h6vhtk-07c63d"
TARGET = "ecommerce-growth-intelligence.procurement_ocds_incremental_lab"
STAGE = "ecommerce-growth-intelligence.procurement_ocds_incremental_stage"


class WarehousePlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / "candidate"
        self.folder.mkdir()
        release = {"ocid": OCID, "id": "112830-2026", "date": "2026-11-29T12:00:18Z"}
        prepared = [{"ocid": OCID, "releases": [release]}]
        compiled = [{"ocid": OCID, "compiled_release": {"ocid": OCID}}]
        schema = logical_schema()
        self.rows = {name: [] for name in TABLES}
        self.rows["processes"] = [{
            column: (
                OCID if column == "ocid" else
                1 if column == "source_release_versions" else
                "2026-11-29T12:00:18Z" if typ == "timestamp_utc" else
                "compiled-processes.json" if column == "source_file" else
                "/0/compiled_release" if column == "source_json_pointer" else
                "published_tender_value_not_spend" if column == "value_kind" else
                None
            ) for column, typ in schema["tables"]["processes"]["columns"].items()
        }]
        self.rows["release_events"] = [{
            "ocid": OCID, "release_id": "112830-2026",
            "published_at_utc": "2026-11-29T12:00:18Z",
            "tags": ["tender"], "source_file": "prepared-processes.json",
            "source_json_pointer": "/0/releases/0",
        }]
        self.save(prepared, compiled)

    def save(self, prepared=None, compiled=None):
        if prepared is None:
            prepared = json.loads((self.folder / "prepared-processes.json").read_bytes())
        if compiled is None:
            compiled = json.loads((self.folder / "compiled-processes.json").read_bytes())
        files = {
            "prepared-processes.json": stable_json(prepared),
            "compiled-processes.json": stable_json(compiled),
            "logical-schema.json": stable_json(logical_schema()),
            **{name + ".jsonl": b"".join(stable_json(row) for row in self.rows[name])
               for name in TABLES},
        }
        for name, raw in files.items():
            (self.folder / name).write_bytes(raw)
        self.manifest = {
            "status": "INCREMENTAL_ANALYTICAL_DELTA_VALIDATED",
            "mode": "local-save", "ocid": OCID,
            "cloud_changes": False, "warehouse_publication_authorized": False,
            "prepared_sha256": hashlib.sha256(files["prepared-processes.json"]).hexdigest(),
            "compiled_sha256": hashlib.sha256(files["compiled-processes.json"]).hexdigest(),
            "table_row_counts": {name: len(self.rows[name]) for name in TABLES},
            "file_sha256": {
                name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()
            },
        }
        (self.folder / "manifest.json").write_bytes(stable_json(self.manifest))

    def test_preview_is_nonexecuting_and_includes_empty_tables(self):
        result = generate_plan(self.folder, TARGET, STAGE)
        self.assertFalse(result["cloud_changes"])
        self.assertFalse(result["execution_authorized"])
        self.assertEqual(len(result["table_row_counts"]), 8)
        self.assertEqual(result["table_row_counts"]["awards"], 0)
        sql = result["sql_preview"]
        self.assertEqual(sql.count("DELETE FROM"), 8)
        self.assertEqual(sql.count("INSERT INTO"), 8)
        self.assertIn("BEGIN TRANSACTION;", sql)
        self.assertIn("COMMIT TRANSACTION;", sql)

    def test_rejects_protected_existing_sandbox(self):
        with self.assertRaisesRegex(ValueError, "dedicated incremental"):
            generate_plan(self.folder,
                          "ecommerce-growth-intelligence.procurement_ocds_landing_sandbox",
                          STAGE)

    def test_rejects_tampered_data(self):
        (self.folder / "processes.jsonl").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            load_candidate(self.folder)

    def test_rejects_mismatched_ocid_after_rehash(self):
        self.rows["processes"][0]["ocid"] = "ocds-example-other"
        self.save()
        with self.assertRaisesRegex(ValueError, "OCID mismatch"):
            load_candidate(self.folder)

    def test_rejects_missing_staged_release_after_rehash(self):
        self.rows["release_events"] = []
        self.save()
        with self.assertRaisesRegex(ValueError, "release rows disagree"):
            load_candidate(self.folder)

    def test_rejects_cross_project(self):
        with self.assertRaisesRegex(ValueError, "Cross-project"):
            generate_plan(self.folder, TARGET, "other-project.procurement_ocds_incremental_stage")


if __name__ == "__main__":
    unittest.main()
