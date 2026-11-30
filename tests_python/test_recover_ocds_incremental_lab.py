"""Unit tests for safe recovery of partial empty BigQuery lab provisioning."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.recover_ocds_incremental_lab import (
    CONFIRM, DATASETS, LAB, STAGE, PROJECT, LOCATION, EXPIRY_MS,
    inspect_for_recovery, create_missing, run,
)
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema
from scripts.plan_ocds_warehouse_landing import table_schema


class Missing(Exception):
    code = 404


class BQ:
    @staticmethod
    def Dataset(name):
        return SimpleNamespace(project=PROJECT, dataset_id=name.split(".")[1],
                               location=None, default_table_expiration_ms=None)

    @staticmethod
    def Table(name, schema):
        return SimpleNamespace(project=PROJECT, dataset_id=name.split(".")[1],
                               table_id=name.split(".")[2], table_type="TABLE",
                               schema=schema, num_rows=0, streaming_buffer=None)

    class SchemaField:
        @staticmethod
        def from_api_repr(row):
            return SimpleNamespace(name=row["name"], field_type=row["type"],
                                   mode=row["mode"])


class Client:
    project = PROJECT

    def __init__(self, partial=True):
        self.datasets = {}
        self.tables = {}
        self.writes = []
        if partial:
            self.datasets[LAB] = BQ.Dataset(LAB)
            self.datasets[LAB].location = LOCATION
            self.datasets[LAB].default_table_expiration_ms = EXPIRY_MS
            for name in ("processes", "release_events"):
                self.tables[LAB + "." + name] = BQ.Table(
                    LAB + "." + name,
                    [BQ.SchemaField.from_api_repr(row)
                     for row in table_schema(logical_schema()["tables"][name])]
                )

    def get_dataset(self, name):
        if name not in self.datasets:
            raise Missing(name)
        return self.datasets[name]

    def get_table(self, name):
        if name not in self.tables:
            raise Missing(name)
        return self.tables[name]

    def list_tables(self, dataset):
        return [t for t in self.tables.values() if t.dataset_id == dataset.dataset_id]

    def create_dataset(self, dataset, *, exists_ok, timeout):
        if exists_ok or timeout != 30:
            raise ValueError("Unsafe create")
        self.writes.append(("dataset", dataset.dataset_id))
        name = PROJECT + "." + dataset.dataset_id
        if name in self.datasets:
            raise ValueError("Duplicate dataset")
        self.datasets[name] = dataset
        return dataset

    def create_table(self, table, *, exists_ok, timeout):
        if exists_ok or timeout != 30:
            raise ValueError("Unsafe create")
        self.writes.append(("table", table.dataset_id, table.table_id))
        name = PROJECT + "." + table.dataset_id + "." + table.table_id
        if name in self.tables:
            raise ValueError("Duplicate table")
        self.tables[name] = table
        return table


class RecoverIncrementalLabTests(unittest.TestCase):
    def setUp(self):
        self.spec = logical_schema()

    def test_partial_inventory_finds_exact_missing_objects(self):
        client = Client()
        result = inspect_for_recovery(client, self.spec)
        self.assertEqual(result["datasets"][LAB]["present"], ["processes", "release_events"])
        self.assertEqual(len(result["datasets"][LAB]["missing"]), 6)
        self.assertEqual(result["datasets"][STAGE]["status"], "NOT_PROVISIONED")
        self.assertEqual(len(result["datasets"][STAGE]["missing"]), 8)
        self.assertEqual(client.writes, [])

    def test_recovers_only_missing_objects_and_verifies_16_tables(self):
        client = Client()
        result = create_missing(client, BQ, self.spec)
        self.assertEqual(result["status"], "INCREMENTAL_LAB_RECOVERED_AND_VERIFIED")
        self.assertEqual(result["existing_tables_reused"], 2)
        self.assertEqual(len(result["created"]["datasets"]), 1)
        self.assertEqual(len(result["created"]["tables"]), 14)
        self.assertEqual(len(client.tables), 16)
        self.assertEqual(len(client.datasets), 2)
        self.assertFalse(result["data_loaded"])

    def test_rejects_unexpected_extra_table(self):
        client = Client()
        client.tables[LAB + ".unapproved"] = BQ.Table(LAB + ".unapproved", [])
        with self.assertRaisesRegex(ValueError, "Unexpected objects"):
            create_missing(client, BQ, self.spec)
        self.assertEqual(client.writes, [])

    def test_rejects_existing_nonempty_table(self):
        client = Client()
        client.tables[LAB + ".processes"].num_rows = 3
        with self.assertRaisesRegex(ValueError, "not verifiably empty"):
            create_missing(client, BQ, self.spec)
        self.assertEqual(client.writes, [])

    def test_rejects_streaming_buffer(self):
        client = Client()
        client.tables[LAB + ".processes"].streaming_buffer = {"estimated_rows": 1}
        with self.assertRaisesRegex(ValueError, "not verifiably empty"):
            create_missing(client, BQ, self.spec)
        self.assertEqual(client.writes, [])

    def test_rejects_expiry_mismatch(self):
        client = Client()
        client.datasets[LAB].default_table_expiration_ms = None
        with self.assertRaisesRegex(ValueError, "expiration mismatch"):
            create_missing(client, BQ, self.spec)
        self.assertEqual(client.writes, [])

    def test_rejects_schema_mismatch(self):
        client = Client()
        client.tables[LAB + ".processes"].schema[0].field_type = "FLOAT64"
        with self.assertRaisesRegex(ValueError, "schema mismatch"):
            create_missing(client, BQ, self.spec)
        self.assertEqual(client.writes, [])

    def test_rejects_wrong_confirmation_before_billing_or_cloud(self):
        client = Client()
        with patch("scripts.recover_ocds_incremental_lab.load_candidate",
                   return_value=({}, {}, self.spec)):
            with self.assertRaisesRegex(ValueError, "exact --confirm-scope"):
                run(None, execute=True, confirmation="no", client=client,
                    bigquery=BQ, billing_checker=lambda _: self.fail("Billing called"))
        self.assertEqual(client.writes, [])

    def test_rejects_billing_check_failure(self):
        client = Client()
        with patch("scripts.recover_ocds_incremental_lab.load_candidate",
                   return_value=({}, {}, self.spec)):
            with self.assertRaisesRegex(ValueError, "billing disabled"):
                run(None, execute=True, confirmation=CONFIRM, client=client,
                    bigquery=BQ,
                    billing_checker=lambda _: (_ for _ in ()).throw(ValueError("billing disabled")))
        self.assertEqual(client.writes, [])

    def test_full_lab_has_no_new_writes(self):
        client = Client()
        create_missing(client, BQ, self.spec)
        client.writes.clear()
        result = create_missing(client, BQ, self.spec)
        self.assertFalse(result["cloud_changes"])
        self.assertEqual(result["created"]["tables"], [])
        self.assertEqual(client.writes, [])


if __name__ == "__main__":
    unittest.main()
