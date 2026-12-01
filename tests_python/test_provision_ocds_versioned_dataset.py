"""Mock checks for isolated versions-dataset inventory and gated creation."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.provision_ocds_versioned_dataset import (
    CONFIRM, EXPIRY_MS, PROJECT, LOCATION, VERSIONED_DATASET,
    inspect_dataset, run,
)


class Missing(Exception):
    code = 404


class FakeClient:
    project = PROJECT

    def __init__(self, *, present=False, names=()):
        self.present = present
        self.names = list(names)
        self.created = 0

    def get_dataset(self, name):
        if not self.present:
            raise Missing("not found")
        return SimpleNamespace(project=PROJECT, location=LOCATION,
                               dataset_id=VERSIONED_DATASET.split(".")[1],
                               default_table_expiration_ms=EXPIRY_MS)

    def list_tables(self, dataset):
        return [SimpleNamespace(table_id=n) for n in self.names]

    def create_dataset(self, dataset, *, exists_ok, timeout):
        if self.present or exists_ok:
            raise AssertionError("Unsafe creation")
        self.present = True
        self.created += 1
        return self.get_dataset(VERSIONED_DATASET)


class FakeBQ:
    @staticmethod
    def Dataset(name):
        return SimpleNamespace(name=name, location=None,
                               default_table_expiration_ms=None)


class VersionedDatasetTests(unittest.TestCase):
    def setUp(self):
        mocked = patch("scripts.provision_ocds_versioned_dataset.plan_generation",
                       return_value={"source_manifest_sha256": "abc"})
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_offline_no_cloud_call(self):
        self.assertEqual(run(Path("unused"))["status"], "VERSIONED_DATASET_OFFLINE_PLAN")

    def test_readonly_missing_dataset(self):
        client = FakeClient()
        result = run(Path("unused"), check=True, client=client)
        self.assertEqual(result["inventory"]["status"], "VERSIONED_DATASET_MISSING")
        self.assertEqual(client.created, 0)

    def test_readonly_existing_dataset(self):
        result = inspect_dataset(FakeClient(present=True, names=("processes__v_abc",)))
        self.assertEqual(result["status"], "VERSIONED_DATASET_PRESENT")
        self.assertEqual(result["objects"], 1)

    def test_rejects_wrong_confirmation_before_billing(self):
        client = FakeClient()
        with self.assertRaisesRegex(ValueError, "exact --confirm-scope"):
            run(Path("unused"), execute=True, confirmation="wrong",
                client=client, bigquery=FakeBQ,
                billing_checker=lambda _: self.fail("unexpected billing check"))
        self.assertEqual(client.created, 0)

    def test_rejects_existing_dataset_create(self):
        client = FakeClient(present=True)
        with self.assertRaisesRegex(ValueError, "refuses existing"):
            run(Path("unused"), execute=True, confirmation=CONFIRM,
                client=client, bigquery=FakeBQ, billing_checker=lambda _: None)
        self.assertEqual(client.created, 0)

    def test_create_only_empty_dataset(self):
        client = FakeClient()
        result = run(Path("unused"), execute=True, confirmation=CONFIRM,
                     client=client, bigquery=FakeBQ, billing_checker=lambda _: None)
        self.assertEqual(result["status"], "EMPTY_VERSIONED_DATASET_CREATED")
        self.assertEqual(client.created, 1)
        self.assertFalse(result["reporting_publication_authorized"])


if __name__ == "__main__":
    unittest.main()
