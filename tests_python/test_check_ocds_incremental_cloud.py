"""Read-only incremental lab metadata preflight tests (no cloud credentials)."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.check_ocds_incremental_cloud import (
    LAB, STAGE, LOCATION, PROJECT, inspect_metadata,
)
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema
from scripts.plan_ocds_warehouse_landing import table_schema


class Missing(Exception):
    code = 404


def fake_fields(spec, name):
    return [SimpleNamespace(name=f["name"], field_type=f["type"], mode=f["mode"])
            for f in table_schema(spec["tables"][name])]


class MockClient:
    project = PROJECT

    def __init__(self, *, exists=False, missing_table=None, wrong_schema=False,
                 bad_location=False, error=None):
        self.exists = exists
        self.missing_table = missing_table
        self.wrong_schema = wrong_schema
        self.bad_location = bad_location
        self.error = error
        self.calls = []

    def get_dataset(self, name):
        self.calls.append(("dataset", name))
        if self.error:
            raise self.error
        if not self.exists:
            raise Missing("not found")
        return SimpleNamespace(
            project=PROJECT, dataset_id=name.split(".")[-1],
            location="us" if self.bad_location else LOCATION,
        )

    def get_table(self, name):
        self.calls.append(("table", name))
        table = name.split(".")[-1]
        if table == self.missing_table:
            raise Missing("missing table")
        fields = fake_fields(logical_schema(), table)
        if self.wrong_schema and table == "processes":
            fields[0].field_type = "FLOAT64"
        return SimpleNamespace(
            project=PROJECT, dataset_id=name.split(".")[1],
            table_id=table, table_type="TABLE", schema=fields,
        )


class CloudPreflightTests(unittest.TestCase):
    def setUp(self):
        self.spec = logical_schema()

    def test_absent_lab_is_reported_without_creation(self):
        client = MockClient()
        result = inspect_metadata(client, self.spec)
        self.assertEqual(result["status"], "INCREMENTAL_LAB_NOT_READY")
        self.assertEqual(result["datasets"][LAB]["status"], "NOT_PROVISIONED")
        self.assertFalse(result["cloud_changes"])
        self.assertFalse(result["publication_authorized"])
        self.assertEqual(len(client.calls), 2)

    def test_complete_lab_metadata_is_ready_but_not_authorized(self):
        client = MockClient(exists=True)
        result = inspect_metadata(client, self.spec)
        self.assertEqual(result["status"], "INCREMENTAL_LAB_METADATA_READY")
        self.assertEqual(result["cloud_queries"], 0)
        self.assertFalse(result["publication_authorized"])
        self.assertEqual(len(client.calls), 2 + 2 * len(TABLES))

    def test_missing_one_table_stops_readiness(self):
        result = inspect_metadata(MockClient(exists=True, missing_table="awards"), self.spec)
        self.assertEqual(result["status"], "INCREMENTAL_LAB_NOT_READY")
        self.assertEqual(result["datasets"][STAGE]["tables"]["awards"], "MISSING")

    def test_schema_drift_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "schema differs"):
            inspect_metadata(MockClient(exists=True, wrong_schema=True), self.spec)

    def test_location_drift_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "location mismatch"):
            inspect_metadata(MockClient(exists=True, bad_location=True), self.spec)

    def test_unexpected_api_errors_propagate(self):
        with self.assertRaisesRegex(RuntimeError, "permission denied"):
            inspect_metadata(MockClient(error=RuntimeError("permission denied")), self.spec)

    def test_wrong_client_project_fails_closed(self):
        client = MockClient(exists=True)
        client.project = "wrong-project"
        with self.assertRaisesRegex(ValueError, "project"):
            inspect_metadata(client, self.spec)


if __name__ == "__main__":
    unittest.main()
