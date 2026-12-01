"""Pure offline checks for content-addressed generation planning."""
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.plan_ocds_versioned_generation import (
    VERSIONED_DATASET, plan_generation,
)
from scripts.prepare_ocds_analytical_rows import TABLES


class VersionedGenerationPlanTests(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "process_count": 2,
            "parent_manifest_sha256": None,
        }
        self.rows = {name: [] for name in TABLES}
        self.rows["processes"] = [{"ocid": "one"}, {"ocid": "two"}]
        self.folder = Path("not-an-actual-snapshot")

    def test_addresses_eight_tables_by_content(self):
        with patch("scripts.plan_ocds_versioned_generation.load_snapshot",
                   return_value=(self.manifest, self.rows, {})), \
             patch("pathlib.Path.read_bytes", return_value=b"snapshot"):
            result = plan_generation(self.folder)
        self.assertEqual(result["status"], "INCREMENTAL_VERSIONED_GENERATION_OFFLINE_PLAN")
        self.assertEqual(len(result["table_targets"]), 8)
        self.assertTrue(all(value.startswith(VERSIONED_DATASET + ".")
                            for value in result["table_targets"].values()))
        self.assertEqual(len(set(result["table_targets"].values())), 8)
        self.assertFalse(result["cloud_changes"])
        self.assertFalse(result["reporting_publication_authorized"])

    def test_same_manifest_same_generation(self):
        with patch("scripts.plan_ocds_versioned_generation.load_snapshot",
                   return_value=(self.manifest, self.rows, {})), \
             patch("pathlib.Path.read_bytes", return_value=b"same"):
            first = plan_generation(self.folder)
            second = plan_generation(self.folder)
        self.assertEqual(first["generation"], second["generation"])

    def test_different_manifest_new_generation(self):
        with patch("scripts.plan_ocds_versioned_generation.load_snapshot",
                   return_value=(self.manifest, self.rows, {})), \
             patch("pathlib.Path.read_bytes", side_effect=[b"first", b"second"]):
            first = plan_generation(self.folder)
            second = plan_generation(self.folder)
        self.assertNotEqual(first["generation"], second["generation"])

    def test_rejects_invalid_snapshot(self):
        with patch("scripts.plan_ocds_versioned_generation.load_snapshot",
                   side_effect=ValueError("untrusted snapshot")):
            with self.assertRaisesRegex(ValueError, "untrusted"):
                plan_generation(self.folder)


if __name__ == "__main__":
    unittest.main()
