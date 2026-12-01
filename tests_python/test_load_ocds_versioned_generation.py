"""Tests for generation batch loader, no-write preflight and partial-load safety."""
import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.load_ocds_versioned_generation import run, CONFIRM
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema

PROJECT = "ecommerce-growth-intelligence"
LOCATION = "europe-west2"
ORIGINAL_READ_BYTES = Path.read_bytes


class FakeClient:
    project = PROJECT

    def __init__(self):
        self.counts = {t: 0 for t in TABLES}
        self.jobs = []

    def get_table(self, name):
        table = name.split(".")[-1].split("__v_")[0]
        return SimpleNamespace(num_rows=self.counts[table], streaming_buffer=None,
                               project=PROJECT, dataset_id="procurement_ocds_incremental_versions",
                               table_id=name.split(".")[-1], table_type="TABLE")

    def load_table_from_file(self, payload, destination, *, job_config, location, size, rewind):
        table = destination.split(".")[-1].split("__v_")[0]
        if self.counts[table]:
            raise ValueError("WRITE_EMPTY violation")
        self.counts[table] = 1
        self.jobs.append(table)
        return SimpleNamespace(job_id="job-" + table, error_result=None, errors=None,
                               output_rows=1, location=LOCATION, project=PROJECT,
                               result=lambda **kwargs: None)


class FakeBQ:
    class SourceFormat:
        NEWLINE_DELIMITED_JSON = "NEWLINE_DELIMITED_JSON"
    class CreateDisposition:
        CREATE_NEVER = "CREATE_NEVER"
    class WriteDisposition:
        WRITE_EMPTY = "WRITE_EMPTY"
    @staticmethod
    def LoadJobConfig(**kwargs):
        return SimpleNamespace(**kwargs)


class GenerationLoaderTests(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "generation": "v_" + "a" * 24,
            "proposed_dataset": PROJECT + ".procurement_ocds_incremental_versions",
            "source_manifest_sha256": "abc",
            "table_targets": {t: PROJECT + ".procurement_ocds_incremental_versions." +
                              t + "__v_" + "a" * 24 for t in TABLES},
        }
        self.rows = {t: [] for t in TABLES}
        self.rows["processes"] = [{"ocid": "sample"}]
        self.spec = logical_schema()
        self.parts = [
            patch("scripts.load_ocds_versioned_generation.plan_generation", return_value=self.plan),
            patch("scripts.load_ocds_versioned_generation.load_snapshot",
                  return_value=({}, self.rows, self.spec)),
            patch("pathlib.Path.read_bytes", autospec=True,
                  side_effect=lambda p: b'{"ocid":"sample"}\\n'
                  if p.name == "processes.jsonl" else (
                      b"" if p.suffix == ".jsonl" else ORIGINAL_READ_BYTES(p))),
        ]
        for p in self.parts:
            p.start()
            self.addCleanup(p.stop)

    def test_offline_no_cloud(self):
        result = run(Path("unused"))
        self.assertEqual(result["status"], "VERSIONED_GENERATION_BATCH_LOAD_OFFLINE_PLAN")
        self.assertFalse(result["cloud_changes"])

    def test_metadata_check_no_upload(self):
        client = FakeClient()
        with patch("scripts.load_ocds_versioned_generation.inventory",
                   return_value={"missing_generation_tables": [],
                                 "existing_generation_tables": list(TABLES)}):
            result = run(Path("unused"), check=True, client=client)
        self.assertEqual(result["status"], "VERSIONED_GENERATION_BATCH_LOAD_READ_ONLY_PREFLIGHT_PASS")
        self.assertEqual(client.jobs, [])

    def test_load_only_nonempty_tables(self):
        client = FakeClient()
        with patch("scripts.load_ocds_versioned_generation.inventory",
                   return_value={"missing_generation_tables": [],
                                 "existing_generation_tables": list(TABLES)}), \
             patch("scripts.load_ocds_versioned_generation.actual_fields",
                   return_value=[]), \
             patch("scripts.load_ocds_versioned_generation.expected_fields",
                   return_value=[]):
            result = run(Path("unused"), execute=True, confirmation=CONFIRM,
                         client=client, bigquery=FakeBQ, billing_checker=lambda _: None)
        self.assertEqual(result["status"], "VERSIONED_GENERATION_BATCH_LOADS_METADATA_VERIFIED")
        self.assertEqual(client.jobs, ["processes"])
        self.assertFalse(result["reporting_publication_authorized"])

    def test_optional_journal_captures_three_job_events(self):
        client = FakeClient()
        with tempfile.TemporaryDirectory() as tmp, \
             patch("scripts.load_ocds_versioned_generation.inventory",
                   return_value={"missing_generation_tables": [],
                                 "existing_generation_tables": list(TABLES)}), \
             patch("scripts.load_ocds_versioned_generation.actual_fields",
                   return_value=[]), \
             patch("scripts.load_ocds_versioned_generation.expected_fields",
                   return_value=[]):
            journal = Path(tmp) / "fresh-journal"
            result = run(Path("unused"), execute=True, confirmation=CONFIRM,
                         client=client, bigquery=FakeBQ,
                         billing_checker=lambda _: None, journal_dir=journal)
            from scripts.ocds_versioned_load_journal import inspect
            state = inspect(journal, generation=self.plan["generation"],
                            source_manifest_sha256=self.plan["source_manifest_sha256"],
                            table_targets=self.plan["table_targets"],
                            expected_rows=result["expected_rows"])
        self.assertEqual(state["event_count"], 3)
        self.assertEqual(state["states"]["processes"], "METADATA_VERIFIED")
        self.assertFalse(state["automatic_retry_authorized"])

    def test_wrong_confirmation_fails_before_billing(self):
        with self.assertRaisesRegex(ValueError, "exact --confirm-scope"):
            run(Path("unused"), execute=True, confirmation="wrong",
                client=FakeClient(), bigquery=FakeBQ,
                billing_checker=lambda _: self.fail("billing check not expected"))

    def test_partially_populated_generation_fails_closed(self):
        client = FakeClient()
        client.counts["processes"] = 1
        with patch("scripts.load_ocds_versioned_generation.inventory",
                   return_value={"missing_generation_tables": [],
                                 "existing_generation_tables": list(TABLES)}):
            with self.assertRaisesRegex(ValueError, "already has rows"):
                run(Path("unused"), execute=True, confirmation=CONFIRM,
                    client=client, bigquery=FakeBQ, billing_checker=lambda _: None)
        self.assertEqual(client.jobs, [])

    def test_missing_table_fails_closed(self):
        client = FakeClient()
        with patch("scripts.load_ocds_versioned_generation.inventory",
                   return_value={"missing_generation_tables": ["lots"],
                                 "existing_generation_tables": [t for t in TABLES if t != "lots"]}):
            with self.assertRaisesRegex(ValueError, "eight existing"):
                run(Path("unused"), check=True, client=client)


if __name__ == "__main__":
    unittest.main()
