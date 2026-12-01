"""Offline tests for one-query, exact staging content reconciliation."""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema
from scripts.verify_ocds_incremental_stage import (
    MAX_BILLED_BYTES, MAX_ROWS, compare_readback, normalize_row,
    readback_sql, run,
)


class ContentVerificationTests(unittest.TestCase):
    def setUp(self):
        self.spec = logical_schema()
        self.rows = {t: [] for t in TABLES}
        self.rows["parties"] = [{
            "name": "A buyer", "ocid": "ocds-h6vhtk-07c63d",
            "party_id": "buyer-1", "roles": ["buyer"],
            "source_file": "compiled-processes.json",
            "source_json_pointer": "/0/compiled_release/parties/0",
        }]

    def test_query_reads_exactly_eight_stage_tables_once(self):
        sql = readback_sql()
        self.assertEqual(sql.count("TO_JSON_STRING(t)"), 8)
        self.assertEqual(sql.count("UNION ALL"), 7)
        self.assertNotIn("DELETE FROM", sql)
        self.assertNotIn("INSERT INTO", sql)
        self.assertIn("procurement_ocds_incremental_stage", sql)

    def test_readback_matches_exact_values(self):
        read = [{
            "source_table": "parties",
            "payload": json.dumps(self.rows["parties"][0])
        }]
        result = compare_readback(read, self.rows, self.spec)
        self.assertTrue(result["parties"]["exact_content_match"])
        self.assertEqual(result["awards"]["rows"], 0)

    def test_rejects_same_count_changed_value(self):
        changed = {**self.rows["parties"][0], "name": "Different buyer"}
        with self.assertRaisesRegex(ValueError, "content mismatch"):
            compare_readback([{"source_table": "parties",
                               "payload": json.dumps(changed)}], self.rows, self.spec)

    def test_rejects_unexpected_table_and_extra_record(self):
        with self.assertRaisesRegex(ValueError, "Unknown"):
            compare_readback([{"source_table": "other", "payload": "{}"}],
                             self.rows, self.spec)
        with self.assertRaisesRegex(ValueError, "content mismatch"):
            compare_readback([], self.rows, self.spec)

    def test_rejects_timestamp_and_column_drift(self):
        columns = {"published_at_utc": "timestamp_utc", "ocid": "string"}
        result = normalize_row({"published_at_utc": "2026-11-29T12:00:18Z",
                                "ocid": "example"}, columns)
        self.assertEqual(result["published_at_utc"], "2026-11-29T12:00:18.000000+00:00")
        with self.assertRaisesRegex(ValueError, "columns differ"):
            normalize_row({"ocid": "example"}, columns)
        with self.assertRaisesRegex(ValueError, "Naive"):
            normalize_row({"published_at_utc": "2026-11-29T12:00:18",
                           "ocid": "example"}, columns)

    def test_rejects_truncated_readback(self):
        many = [{"source_table": "parties",
                 "payload": json.dumps(self.rows["parties"][0])}] * (MAX_ROWS + 1)
        with self.assertRaisesRegex(ValueError, "too many"):
            compare_readback(many, self.rows, self.spec)

    def test_offline_mode_does_not_query(self):
        manifest = {"ocid": "ocds-h6vhtk-07c63d"}
        fake_payloads = {t: b"" for t in TABLES}
        with patch("scripts.verify_ocds_incremental_stage.read_payloads",
                   return_value=(manifest, self.rows, self.spec, fake_payloads)), \
             patch("pathlib.Path.read_bytes", return_value=b"manifest"):
            result = run(Path("not-a-real-path"))
        self.assertEqual(result["status"], "INCREMENTAL_STAGE_CONTENT_VERIFICATION_OFFLINE_PLAN")
        self.assertFalse(result["cloud_changes"])
        self.assertEqual(result["max_bytes_billed"], MAX_BILLED_BYTES)
        self.assertFalse(result["publication_authorized"])


if __name__ == "__main__":
    unittest.main()
