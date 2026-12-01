"""Mock tests for first-only transaction gating and exact lab readback."""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.promote_ocds_incremental_first import (
    CONFIRM, LAB, STAGE, MAX_BILLED_BYTES, run, readback_lab, transaction_sql,
)
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema


PLAN = {
    "ocid": "ocds-h6vhtk-07c63d",
    "source_manifest_sha256": "mock-manifest",
    "table_row_counts": {name: (1 if name in ("processes", "release_events", "lots", "parties") else 0)
                         for name in TABLES},
}


class BigQueryMock:
    class ScalarQueryParameter:
        def __init__(self, name, typ, value):
            self.name, self.type_, self.value = name, typ, value

    @staticmethod
    def QueryJobConfig(**kwargs):
        return SimpleNamespace(**kwargs)


class QueryClient:
    project = "ecommerce-growth-intelligence"

    def __init__(self, expected):
        self.expected = expected
        self.queries = []

    def query(self, query, *, job_config, location):
        self.queries.append((query, job_config, location))
        if "BEGIN TRANSACTION" in query:
            return SimpleNamespace(job_id="transaction-1", error_result=None,
                                   errors=None, result=lambda timeout: None)
        items = [
            {"source_table": table, "payload": json.dumps(row)}
            for table, values in self.expected.items() for row in values
        ]
        class Rows(list):
            @property
            def total_rows(self):
                return len(self)
        result_rows = Rows(items)
        return SimpleNamespace(
            job_id="readback-1", error_result=None, errors=None,
            result=lambda timeout, max_results: result_rows,
        )


class FirstPromotionTests(unittest.TestCase):
    def setUp(self):
        self.spec = logical_schema()
        self.source_rows = {name: [] for name in TABLES}
        self.source_rows["parties"] = [{
            "ocid": "ocds-h6vhtk-07c63d", "name": "School",
            "party_id": "buyer-1", "roles": ["buyer"],
            "source_file": "compiled-processes.json",
            "source_json_pointer": "/0/compiled_release/parties/0",
        }]
        self.patches = [
            patch("scripts.promote_ocds_incremental_first.generate_plan", return_value=PLAN),
            patch("scripts.promote_ocds_incremental_first.load_candidate",
                  return_value=({}, self.source_rows, self.spec)),
            patch("scripts.promote_ocds_incremental_first.preflight",
                  return_value={
                      "status": "INCREMENTAL_LAB_FIRST_PROMOTION_READ_ONLY_PREFLIGHT_PASS",
                      "stage_verification_job_id": "stage-mock",
                  }),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_transaction_contains_eight_scoped_replacements(self):
        sql = transaction_sql(self.spec)
        self.assertEqual(sql.count("ASSERT (SELECT COUNT(*) = 0"), 8)
        self.assertLess(sql.index("ASSERT (SELECT"), sql.index("DELETE FROM"))
        self.assertEqual(sql.count("DELETE FROM"), 8)
        self.assertEqual(sql.count("INSERT INTO"), 8)
        self.assertIn("BEGIN TRANSACTION;", sql)
        self.assertIn("COMMIT TRANSACTION;", sql)
        self.assertIn("ROLLBACK TRANSACTION;", sql)
        self.assertNotIn("procurement_ocds_landing_sandbox", sql)
        self.assertIn("@affected_ocid", sql)

    def test_offline_plan_has_no_query_or_write(self):
        result = run(Path("nonexistent"))
        self.assertEqual(result["status"], "FIRST_LAB_PROMOTION_OFFLINE_PLAN")
        self.assertFalse(result["cloud_changes"])

    def test_confirmation_required_before_billing(self):
        client = QueryClient(self.source_rows)
        with self.assertRaisesRegex(ValueError, "exact --confirm-scope"):
            run(Path("nonexistent"), execute=True, confirmation="wrong",
                client=client, bigquery=BigQueryMock,
                billing_checker=lambda _: self.fail("billing called"))
        self.assertEqual(client.queries, [])

    def test_billing_failure_blocks_queries(self):
        client = QueryClient(self.source_rows)
        with self.assertRaisesRegex(ValueError, "billing"):
            run(Path("nonexistent"), execute=True, confirmation=CONFIRM,
                client=client, bigquery=BigQueryMock,
                billing_checker=lambda _: (_ for _ in ()).throw(ValueError("billing check failed")))
        self.assertEqual(client.queries, [])

    def test_readonly_preflight_does_not_run_transaction(self):
        client = QueryClient(self.source_rows)
        result = run(Path("nonexistent"), check=True, client=client,
                     bigquery=BigQueryMock)
        self.assertEqual(result["status"], "FIRST_LAB_PROMOTION_PREFLIGHT_PASS")
        self.assertFalse(result["cloud_changes"])
        self.assertEqual(client.queries, [])

    def test_transaction_query_is_bounded_and_content_verified(self):
        client = QueryClient(self.source_rows)
        result = run(Path("nonexistent"), execute=True, confirmation=CONFIRM,
                     client=client, bigquery=BigQueryMock,
                     billing_checker=lambda _: None)
        self.assertEqual(result["status"], "FIRST_LAB_PROMOTION_CONTENT_VERIFIED")
        self.assertEqual(len(client.queries), 2)
        self.assertIn("BEGIN TRANSACTION", client.queries[0][0])
        self.assertEqual(client.queries[0][1].maximum_bytes_billed, MAX_BILLED_BYTES)
        self.assertEqual(client.queries[0][1].query_parameters[0].value, PLAN["ocid"])
        self.assertTrue(result["lab_content"]["parties"]["exact_content_match"])
        self.assertFalse(result["reporting_publication_authorized"])


if __name__ == "__main__":
    unittest.main()
