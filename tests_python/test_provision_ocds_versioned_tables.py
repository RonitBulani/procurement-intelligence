"""Offline tests for safe generation-specific empty table creation."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.provision_ocds_versioned_tables import (
    CONFIRM, VERSIONED_DATASET, inventory, run,
)
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema
from scripts.plan_ocds_warehouse_landing import table_schema


class BQ:
    class SchemaField:
        @staticmethod
        def from_api_repr(data):
            return SimpleNamespace(name=data["name"], field_type=data["type"], mode=data["mode"])
    @staticmethod
    def Table(name, schema):
        return SimpleNamespace(full_name=name, schema=schema)


class Client:
    project = "ecommerce-growth-intelligence"

    def __init__(self, existing=()):
        self.existing = set(existing)
        self.created = []

    def get_table(self, name):
        table = name.split(".")[-1]
        source = table.split("__v_")[0]
        schema = [BQ.SchemaField.from_api_repr(row)
                  for row in table_schema(logical_schema()["tables"][source])]
        return SimpleNamespace(project=self.project,
                               dataset_id=VERSIONED_DATASET.split(".")[1],
                               table_id=table, table_type="TABLE", schema=schema,
                               num_rows=0, streaming_buffer=None)

    def create_table(self, table, *, exists_ok, timeout):
        name = table.full_name.split(".")[-1]
        if name in self.existing or exists_ok:
            raise ValueError("unsafe replacement")
        self.existing.add(name)
        self.created.append(name)
        return self.get_table(table.full_name)


class VersionedTableTests(unittest.TestCase):
    def setUp(self):
        self.generation = "v_" + "a" * 24
        self.plan = {
            "generation": self.generation,
            "table_targets": {
                t: VERSIONED_DATASET + "." + t + "__" + self.generation for t in TABLES
            },
        }
        self.spec = logical_schema()
        self.patchers = [
            patch("scripts.provision_ocds_versioned_tables.plan_generation",
                  return_value=self.plan),
            patch("scripts.provision_ocds_versioned_tables.load_snapshot",
                  return_value=({}, {t: [] for t in TABLES}, self.spec)),
        ]
        for p in self.patchers:
            p.start()
            self.addCleanup(p.stop)

    def patch_inventory(self, client):
        return patch("scripts.provision_ocds_versioned_tables.inspect_dataset",
                     return_value={"status": "VERSIONED_DATASET_PRESENT",
                                   "names": sorted(client.existing)})

    def test_offline_no_cloud(self):
        result = run(Path("not-real"))
        self.assertEqual(result["status"], "VERSIONED_GENERATION_EMPTY_TABLES_OFFLINE_PLAN")
        self.assertFalse(result["cloud_changes"])

    def test_readonly_check_has_no_creates(self):
        client = Client()
        with self.patch_inventory(client):
            result = run(Path("not-real"), check=True, client=client)
        self.assertEqual(result["inventory"]["missing_generation_tables"], list(TABLES))
        self.assertEqual(client.created, [])

    def test_creates_eight_new_empty_tables(self):
        client = Client()
        # Refresh dataset inventory after creation from fake cloud state.
        with patch("scripts.provision_ocds_versioned_tables.inspect_dataset",
                   side_effect=lambda _: {"status": "VERSIONED_DATASET_PRESENT",
                                          "names": sorted(client.existing)}):
            result = run(Path("not-real"), execute=True, confirmation=CONFIRM,
                         client=client, bigquery=BQ, billing_checker=lambda _: None)
        self.assertEqual(result["status"], "VERSIONED_GENERATION_EMPTY_TABLES_CREATED")
        self.assertEqual(len(client.created), 8)
        self.assertFalse(result["reporting_publication_authorized"])

    def test_partial_existing_generation_fails_closed(self):
        name = self.plan["table_targets"]["processes"].split(".")[-1]
        client = Client(existing=[name])
        with self.patch_inventory(client):
            with self.assertRaisesRegex(ValueError, "partially/fully"):
                run(Path("not-real"), execute=True, confirmation=CONFIRM,
                    client=client, bigquery=BQ, billing_checker=lambda _: None)
        self.assertEqual(client.created, [])

    def test_unexpected_object_fails_closed(self):
        client = Client(existing=["not-a-versioned-table"])
        with self.patch_inventory(client):
            with self.assertRaisesRegex(ValueError, "Unexpected object"):
                run(Path("not-real"), check=True, client=client)
        self.assertEqual(client.created, [])

    def test_rejects_missing_dataset(self):
        client = Client()
        with patch("scripts.provision_ocds_versioned_tables.inspect_dataset",
                   return_value={"status": "VERSIONED_DATASET_MISSING"}):
            with self.assertRaisesRegex(ValueError, "not provisioned"):
                run(Path("not-real"), check=True, client=client)


if __name__ == "__main__":
    unittest.main()
