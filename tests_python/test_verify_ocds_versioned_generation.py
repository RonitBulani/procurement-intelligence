"""Read-only versioned generation exact-content verifier tests."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.verify_ocds_versioned_generation import (
    run, sql_for_generation, check_generation_metadata,
)
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema

PROJECT = "ecommerce-growth-intelligence"
LOCATION = "europe-west2"


class BigQuery:
    @staticmethod
    def QueryJobConfig(**kwargs):
        return SimpleNamespace(**kwargs)


class Client:
    project = PROJECT

    def __init__(self, results=None):
        self.results = results or []
        self.queries = []

    def get_table(self, name):
        logical = name.split(".")[-1].split("__v_")[0]
        return SimpleNamespace(num_rows=1 if logical == "processes" else 0,
                               streaming_buffer=None)

    def query(self, query, job_config, location):
        self.queries.append((query, job_config, location))
        rows = self.results
        class QueryRows(list):
            @property
            def total_rows(self):
                return len(self)
        return SimpleNamespace(
            job_id="readback-1", location=LOCATION, project=PROJECT,
            error_result=None, errors=None,
            result=lambda **kwargs: QueryRows(rows)
        )


class VersionedVerificationTests(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "generation": "v_" + "a" * 24,
            "proposed_dataset": PROJECT + ".procurement_ocds_incremental_versions",
            "source_manifest_sha256": "abc",
            "table_targets": {name: PROJECT + ".procurement_ocds_incremental_versions."
                              + name + "__v_" + "a" * 24 for name in TABLES},
        }
        self.rows = {name: [] for name in TABLES}
        self.rows["processes"] = [{"ocid": "one"}]
        self.spec = logical_schema()
        for target, value in [
            ("scripts.verify_ocds_versioned_generation.plan_generation", self.plan),
            ("scripts.verify_ocds_versioned_generation.load_snapshot",
             ({}, self.rows, self.spec)),
        ]:
            p = patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def test_offline_plan(self):
        result = run(Path("unused"))
        self.assertEqual(result["status"], "VERSIONED_GENERATION_CONTENT_OFFLINE_PLAN")
        self.assertFalse(result["cloud_changes"])

    def test_query_only_reads_exact_generation(self):
        sql = sql_for_generation(self.plan)
        self.assertEqual(sql.count("TO_JSON_STRING"), 8)
        self.assertIn(self.plan["table_targets"]["processes"], sql)
        self.assertNotIn("DELETE ", sql)
        self.assertNotIn("INSERT ", sql)

    def test_exact_content_verification(self):
        client = Client(results=[{"source_table": "processes", "payload": "{}"}])
        with patch("scripts.verify_ocds_versioned_generation.check_generation_metadata") as metadata, \
             patch("scripts.verify_ocds_versioned_generation.compare_readback",
                   return_value={t: {"exact_content_match": True} for t in TABLES}):
            result = run(Path("unused"), check=True, client=client, bigquery=BigQuery)
        self.assertEqual(result["status"], "VERSIONED_GENERATION_FULL_CONTENT_VERIFIED")
        self.assertEqual(result["cloud_queries"], 1)
        self.assertEqual(metadata.call_count, 2)
        self.assertEqual(len(client.queries), 1)

    def test_mismatch_fails_closed(self):
        client = Client(results=[{"source_table": "processes", "payload": "{}"}])
        with patch("scripts.verify_ocds_versioned_generation.check_generation_metadata"), \
             patch("scripts.verify_ocds_versioned_generation.compare_readback",
                   side_effect=ValueError("Mismatch")):
            with self.assertRaisesRegex(ValueError, "Mismatch"):
                run(Path("unused"), check=True, client=client, bigquery=BigQuery)

    def test_missing_table_blocks_query(self):
        client = Client()
        with patch("scripts.verify_ocds_versioned_generation.inventory",
                   return_value={"missing_generation_tables": ["lots"],
                                 "existing_generation_tables": ["processes"]}):
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                run(Path("unused"), check=True, client=client, bigquery=BigQuery)
        self.assertEqual(client.queries, [])

    def test_too_many_rows_fails_without_query(self):
        self.rows["processes"] = [{"ocid": str(i)} for i in range(101)]
        with self.assertRaisesRegex(ValueError, "row limit"):
            run(Path("unused"))


if __name__ == "__main__":
    unittest.main()
