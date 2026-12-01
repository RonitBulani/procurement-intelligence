"""Mock tests for non-transactional, create-never empty-lab loads."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.load_ocds_incremental_lab_first import CONFIRM, LAB, run
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema


def sample():
    rows = {name: [] for name in TABLES}
    raw = {}
    for name in TABLES:
        if name in ("processes", "release_events", "lots", "parties"):
            rows[name] = [{"ocid": "ocds-h6vhtk-07c63d"}]
            raw[name] = b'{"ocid":"ocds-h6vhtk-07c63d"}\n'
        else:
            raw[name] = b""
    return {"ocid": "ocds-h6vhtk-07c63d"}, rows, logical_schema(), raw


class FakeBQ:
    class SourceFormat:
        NEWLINE_DELIMITED_JSON = "JSON"
    class CreateDisposition:
        CREATE_NEVER = "CREATE_NEVER"
    class WriteDisposition:
        WRITE_EMPTY = "WRITE_EMPTY"
    @staticmethod
    def LoadJobConfig(**kwargs):
        return SimpleNamespace(**kwargs)


class FakeClient:
    def __init__(self, *, fail_on=None):
        self.calls = []
        self.rows = {name: 0 for name in TABLES}
        self.fail_on = fail_on

    def get_dataset(self, name):
        return SimpleNamespace(project="ecommerce-growth-intelligence",
                               dataset_id=name.split(".")[1], location="europe-west2")

    def list_tables(self, dataset):
        return [SimpleNamespace(table_id=t) for t in TABLES]

    def get_table(self, full_name):
        from scripts.plan_ocds_warehouse_landing import table_schema
        name = full_name.split(".")[-1]
        fields = [SimpleNamespace(name=f["name"], field_type=f["type"], mode=f["mode"])
                  for f in table_schema(logical_schema()["tables"][name])]
        return SimpleNamespace(
            project="ecommerce-growth-intelligence",
            dataset_id=LAB.split(".")[1], table_id=name,
            table_type="TABLE", schema=fields, num_rows=self.rows[name],
            streaming_buffer=None,
        )

    def load_table_from_file(self, buffer, destination, *, job_config, location, size, rewind):
        name = destination.split(".")[-1]
        self.calls.append((name, job_config.write_disposition, job_config.create_disposition))
        if name == self.fail_on:
            raise RuntimeError("Injected partial upload failure")
        self.rows[name] = len(buffer.read().splitlines())
        return SimpleNamespace(job_id="job-" + name, error_result=None,
                               errors=None, output_rows=self.rows[name],
                               result=lambda timeout: None)


class FirstBatchTests(unittest.TestCase):
    def setUp(self):
        self.fixture = patch("scripts.load_ocds_incremental_lab_first.read_payloads", return_value=sample())
        self.fixture.start()
        self.addCleanup(self.fixture.stop)
        self.bytes = patch("pathlib.Path.read_bytes", return_value=b"manifest")
        self.bytes.start()
        self.addCleanup(self.bytes.stop)
        self.preflight = patch(
            "scripts.load_ocds_incremental_lab_first.preflight",
            return_value={
                "status": "INCREMENTAL_LAB_FIRST_PROMOTION_READ_ONLY_PREFLIGHT_PASS",
                "stage_verification_job_id": "verified-stage",
            },
        )
        self.preflight.start()
        self.addCleanup(self.preflight.stop)

    def test_offline_plan_never_loads(self):
        result = run(Path("example"))
        self.assertEqual(result["status"], "FIRST_LAB_BATCH_LOAD_OFFLINE_PLAN")
        self.assertEqual(len(result["load_jobs"]), 4)
        self.assertFalse(result["multi_table_atomic"])

    def test_requires_separate_confirmation(self):
        client = FakeClient()
        with self.assertRaisesRegex(ValueError, "exact --confirm-scope"):
            run(Path("example"), execute=True, confirmation="wrong",
                client=client, bigquery=FakeBQ,
                billing_checker=lambda _: self.fail("billing checked"))
        self.assertEqual(client.calls, [])

    def test_readonly_check_never_loads(self):
        result = run(Path("example"), check=True, client=FakeClient(), bigquery=FakeBQ)
        self.assertEqual(result["status"], "FIRST_LAB_BATCH_LOAD_READ_ONLY_PREFLIGHT_PASS")
        self.assertFalse(result["cloud_changes"])

    def test_loads_exactly_four_tables_without_replacement(self):
        client = FakeClient()
        with patch("scripts.load_ocds_incremental_lab_first.inspect_empty_lab"):
            result = run(Path("example"), execute=True, confirmation=CONFIRM,
                         client=client, bigquery=FakeBQ, billing_checker=lambda _: None)
        self.assertEqual(result["status"], "FIRST_LAB_BATCH_LOADS_METADATA_VERIFIED")
        self.assertEqual(len(client.calls), 4)
        self.assertTrue(all(a == "WRITE_EMPTY" and b == "CREATE_NEVER"
                            for _, a, b in client.calls))
        self.assertEqual(result["jobs"]["contracts"]["status"], "EMPTY_UNCHANGED")
        self.assertFalse(result["reporting_publication_authorized"])

    def test_partial_load_failure_no_compensating_delete(self):
        client = FakeClient(fail_on="lots")
        with patch("scripts.load_ocds_incremental_lab_first.inspect_empty_lab"):
            with self.assertRaisesRegex(RuntimeError, "partial upload failure"):
                run(Path("example"), execute=True, confirmation=CONFIRM,
                    client=client, bigquery=FakeBQ, billing_checker=lambda _: None)
        self.assertEqual(client.rows["processes"], 1)
        self.assertEqual(client.rows["release_events"], 1)
        self.assertEqual(client.rows["lots"], 0)
        self.assertEqual(client.calls[0][0], "processes")


if __name__ == "__main__":
    unittest.main()
