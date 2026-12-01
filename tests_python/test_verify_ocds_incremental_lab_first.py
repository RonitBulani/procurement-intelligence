"""Tests for independent read-only first lab batch verification."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.verify_ocds_incremental_lab_first import run
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema

MANIFEST = {"ocid": "ocds-h6vhtk-07c63d"}
ROWS = {t: [] for t in TABLES}
ROWS["parties"] = [{"ocid": MANIFEST["ocid"]}]


class FirstLabVerificationTests(unittest.TestCase):
    def setUp(self):
        self.spec = logical_schema()
        fixture = patch("scripts.verify_ocds_incremental_lab_first.read_payloads",
                        return_value=(MANIFEST, ROWS, self.spec, {}))
        fixture.start()
        self.addCleanup(fixture.stop)
        raw = patch("pathlib.Path.read_bytes", return_value=b"manifest")
        raw.start()
        self.addCleanup(raw.stop)

    def test_offline_has_no_cloud_dependencies(self):
        result = run(Path("nonexistent"))
        self.assertEqual(result["status"], "FIRST_LAB_CONTENT_VERIFICATION_OFFLINE_PLAN")
        self.assertFalse(result["cloud_changes"])
        self.assertEqual(result["expected_rows"]["parties"], 1)

    def test_full_readback_success(self):
        client = SimpleNamespace(project="ecommerce-growth-intelligence")
        report = {name: {"rows": len(ROWS[name]), "exact_content_match": True}
                  for name in TABLES}
        with patch("scripts.verify_ocds_incremental_lab_first.check_lab_inventory") as inventory, \
             patch("scripts.verify_ocds_incremental_lab_first.readback_lab",
                   return_value=("query-1", report)) as readback:
            result = run(Path("nonexistent"), check=True,
                         client=client, bigquery=object())
        self.assertEqual(inventory.call_count, 2)
        self.assertEqual(readback.call_count, 1)
        self.assertEqual(result["status"], "FIRST_LAB_BATCH_CONTENT_VERIFIED")
        self.assertEqual(result["total_rows"], 1)
        self.assertFalse(result["reporting_publication_authorized"])

    def test_readback_mismatch_blocks_success(self):
        with patch("scripts.verify_ocds_incremental_lab_first.check_lab_inventory"), \
             patch("scripts.verify_ocds_incremental_lab_first.readback_lab",
                   side_effect=ValueError("Lab content mismatch")):
            with self.assertRaisesRegex(ValueError, "Lab content mismatch"):
                run(Path("nonexistent"), check=True,
                    client=SimpleNamespace(project="ecommerce-growth-intelligence"),
                    bigquery=object())

    def test_inventory_failure_prevents_query(self):
        with patch("scripts.verify_ocds_incremental_lab_first.check_lab_inventory",
                   side_effect=ValueError("Unexpected lab table inventory")), \
             patch("scripts.verify_ocds_incremental_lab_first.readback_lab") as readback:
            with self.assertRaisesRegex(ValueError, "inventory"):
                run(Path("nonexistent"), check=True,
                    client=SimpleNamespace(project="ecommerce-growth-intelligence"),
                    bigquery=object())
            readback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
