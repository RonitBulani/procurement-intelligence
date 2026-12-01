"""Unit tests for read-only first-promotion preflight."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.check_ocds_incremental_cloud import PROJECT, LAB, STAGE, LOCATION
from scripts.preflight_ocds_incremental_promotion import inspect_empty_lab, run
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema
from scripts.plan_ocds_warehouse_landing import table_schema


class FakeClient:
    project = PROJECT

    def __init__(self, nonempty=None, extra=False, wrong_schema=False):
        self.nonempty = nonempty
        self.extra = extra
        self.wrong_schema = wrong_schema
        self.calls = []

    def get_dataset(self, name):
        self.calls.append(("dataset", name))
        return SimpleNamespace(project=PROJECT, dataset_id=name.split(".")[1], location=LOCATION)

    def list_tables(self, dataset):
        names = list(TABLES) + (["other"] if self.extra else [])
        return [SimpleNamespace(table_id=name) for name in names]

    def get_table(self, full_name):
        name = full_name.split(".")[-1]
        self.calls.append(("table", full_name))
        fields = [SimpleNamespace(name=f["name"], field_type=f["type"], mode=f["mode"])
                  for f in table_schema(logical_schema()["tables"][name])]
        if self.wrong_schema and name == "processes":
            fields[0].field_type = "FLOAT64"
        return SimpleNamespace(
            project=PROJECT, dataset_id=LAB.split(".")[1], table_id=name,
            table_type="TABLE", schema=fields,
            num_rows=1 if name == self.nonempty else 0, streaming_buffer=None,
        )


class FirstPromotionPreflightTests(unittest.TestCase):
    def setUp(self):
        self.spec = logical_schema()
        self.metadata = patch(
            "scripts.preflight_ocds_incremental_promotion.inspect_metadata",
            return_value={"status": "INCREMENTAL_LAB_METADATA_READY"},
        )
        self.metadata.start()
        self.addCleanup(self.metadata.stop)

    def test_all_eight_empty_destination_tables_pass(self):
        client = FakeClient()
        inspect_empty_lab(client, self.spec)
        self.assertEqual(len([x for x in client.calls if x[0] == "table"]), 8)

    def test_nonempty_lab_blocks_promotion(self):
        with self.assertRaisesRegex(ValueError, "not empty"):
            inspect_empty_lab(FakeClient(nonempty="processes"), self.spec)

    def test_unexpected_lab_object_blocks_promotion(self):
        with self.assertRaisesRegex(ValueError, "Unexpected lab objects"):
            inspect_empty_lab(FakeClient(extra=True), self.spec)

    def test_drifted_lab_schema_blocks_promotion(self):
        with self.assertRaisesRegex(ValueError, "schema/identity"):
            inspect_empty_lab(FakeClient(wrong_schema=True), self.spec)

    def test_offline_plan_issues_no_cloud_calls(self):
        plan = {
            "ocid": "ocds-h6vhtk-07c63d",
            "source_manifest_sha256": "source",
            "table_row_counts": {table: 0 for table in TABLES},
        }
        client = FakeClient()
        with patch("scripts.preflight_ocds_incremental_promotion.generate_plan", return_value=plan), \
             patch("scripts.preflight_ocds_incremental_promotion.load_candidate",
                   return_value=({}, {}, self.spec)):
            result = run(Path("not-real"), client=client)
        self.assertEqual(result["status"], "INCREMENTAL_LAB_FIRST_PROMOTION_OFFLINE_PLAN")
        self.assertEqual(client.calls, [])
        self.assertFalse(result["promotion_authorized"])

    def test_successful_readonly_check_does_not_authorize_publication(self):
        plan = {
            "ocid": "ocds-h6vhtk-07c63d",
            "source_manifest_sha256": "source",
            "table_row_counts": {table: 0 for table in TABLES},
        }
        with patch("scripts.preflight_ocds_incremental_promotion.generate_plan", return_value=plan), \
             patch("scripts.preflight_ocds_incremental_promotion.load_candidate",
                   return_value=({}, {}, self.spec)), \
             patch("scripts.preflight_ocds_incremental_promotion.verify_stage",
                   return_value={"status": "INCREMENTAL_STAGE_CONTENT_VERIFIED",
                                 "job_id": "mock", "total_rows": 4}):
            result = run(Path("not-real"), check=True, client=FakeClient(), bigquery=object())
        self.assertEqual(result["status"], "INCREMENTAL_LAB_FIRST_PROMOTION_READ_ONLY_PREFLIGHT_PASS")
        self.assertEqual(result["lab_tables_verified_empty"], 8)
        self.assertFalse(result["promotion_authorized"])


if __name__ == "__main__":
    unittest.main()
