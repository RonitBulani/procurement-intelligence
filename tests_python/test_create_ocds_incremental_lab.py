"""Mocked tests for explicitly gated, empty incremental BigQuery lab setup."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.create_ocds_incremental_lab import (
    CONFIRM, EXPIRY_MS, LAB, STAGE, LOCATION, PROJECT,
    create_empty_lab, run,
)
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema
from scripts.plan_ocds_warehouse_landing import table_schema


class Missing(Exception):
    code = 404


class FakeSchemaField:
    @staticmethod
    def from_api_repr(row):
        return SimpleNamespace(
            name=row["name"], field_type=row["type"], mode=row["mode"]
        )


class FakeBQ:
    SchemaField = FakeSchemaField

    @staticmethod
    def Dataset(name):
        return SimpleNamespace(
            project=name.split(".")[0], dataset_id=name.split(".")[1],
            location=None, default_table_expiration_ms=None
        )

    @staticmethod
    def Table(name, schema):
        return SimpleNamespace(
            project=name.split(".")[0], dataset_id=name.split(".")[1],
            table_id=name.split(".")[2], schema=schema, table_type="TABLE"
        )


class FakeClient:
    project = PROJECT

    def __init__(self, fail_at=None, existing=False):
        self.resources = {}
        self.tables = {}
        self.fail_at = fail_at
        self.writes = []
        if existing:
            self.resources[LAB] = FakeBQ.Dataset(LAB)
            self.resources[LAB].location = LOCATION

    def get_dataset(self, name):
        if name not in self.resources:
            raise Missing("Dataset absent")
        return self.resources[name]

    def get_table(self, name):
        if name not in self.tables:
            raise Missing("Table absent")
        return self.tables[name]

    def create_dataset(self, dataset, *, exists_ok, timeout):
        self.writes.append(("dataset", dataset.dataset_id))
        if self.fail_at == ("dataset", dataset.dataset_id):
            raise RuntimeError("simulated provisioning failure")
        name = PROJECT + "." + dataset.dataset_id
        if exists_ok or name in self.resources or timeout != 30:
            raise ValueError("Unsafe create_dataset request")
        self.resources[name] = dataset
        return dataset

    def create_table(self, table, *, exists_ok, timeout):
        self.writes.append(("table", table.table_id))
        if self.fail_at == ("table", table.table_id):
            raise RuntimeError("simulated table creation failure")
        name = PROJECT + "." + table.dataset_id + "." + table.table_id
        if exists_ok or name in self.tables or timeout != 30:
            raise ValueError("Unsafe create_table request")
        self.tables[name] = table
        return table


class LabProvisioningTests(unittest.TestCase):
    def test_requires_confirmation_before_cloud_interaction(self):
        client = FakeClient()
        with patch("scripts.create_ocds_incremental_lab.proposed_resources",
                   return_value=({"status": "plan"}, logical_schema())):
            with self.assertRaisesRegex(ValueError, "exact --confirm-scope"):
                run(None, execute=True, confirmation="wrong", client=client,
                    bigquery=FakeBQ, billing_checker=lambda _: self.fail("billing"))
        self.assertEqual(client.writes, [])

    def test_billing_check_precedes_cloud_writes(self):
        client = FakeClient()
        with patch("scripts.create_ocds_incremental_lab.proposed_resources",
                   return_value=({"status": "plan"}, logical_schema())):
            with self.assertRaisesRegex(ValueError, "billing disabled"):
                run(None, execute=True, confirmation=CONFIRM, client=client,
                    bigquery=FakeBQ,
                    billing_checker=lambda _: (_ for _ in ()).throw(ValueError("billing disabled")))
        self.assertEqual(client.writes, [])

    def test_creates_only_new_lab_and_stage_with_16_empty_tables(self):
        client = FakeClient()
        result = create_empty_lab(client, FakeBQ, logical_schema())
        self.assertEqual(result["status"], "EMPTY_INCREMENTAL_LAB_CREATED_AND_METADATA_VERIFIED")
        self.assertEqual(result["created_empty_tables"], 2 * len(TABLES))
        self.assertEqual(len(client.resources), 2)
        self.assertEqual(len(client.tables), 16)
        for dataset in client.resources.values():
            self.assertEqual(dataset.default_table_expiration_ms, EXPIRY_MS)
        self.assertFalse(result["data_loaded"])
        self.assertFalse(result["publication_authorized"])

    def test_refuses_to_reuse_an_existing_lab(self):
        client = FakeClient(existing=True)
        with self.assertRaisesRegex(ValueError, "already exists"):
            create_empty_lab(client, FakeBQ, logical_schema())
        self.assertEqual(client.writes, [])

    def test_partial_failure_does_not_delete_or_modify_existing(self):
        client = FakeClient(fail_at=("table", "awards"))
        with self.assertRaisesRegex(RuntimeError, "simulated table creation"):
            create_empty_lab(client, FakeBQ, logical_schema())
        self.assertIn(LAB, client.resources)
        self.assertNotIn(STAGE, client.resources)
        self.assertNotIn(PROJECT + "." + LAB.split(".")[1] + ".awards", client.tables)
        self.assertNotIn(("delete", "awards"), client.writes)


if __name__ == "__main__":
    unittest.main()
