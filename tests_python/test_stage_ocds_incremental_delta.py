"""Mocked safety tests for the isolated OCDS staging load."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.stage_ocds_incremental_delta import CONFIRM, PROJECT, STAGE, run
from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema


def fixture():
    records = {t: [] for t in TABLES}
    records["processes"] = [{"ocid": "ocds-h6vhtk-07c63d"}]
    records["release_events"] = [{"ocid": "ocds-h6vhtk-07c63d"}]
    records["lots"] = [{"ocid": "ocds-h6vhtk-07c63d"}]
    records["parties"] = [{"ocid": "ocds-h6vhtk-07c63d"}]
    payloads = {t: (b'{"ocid":"ocds-h6vhtk-07c63d"}\n' if records[t] else b"")
                for t in TABLES}
    return {"ocid": "ocds-h6vhtk-07c63d"}, records, logical_schema(), payloads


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


class FakeClient:
    project = PROJECT
    def __init__(self, *, broken=False):
        self.calls = []
        self.broken = broken
        self.counts = {t: 0 for t in TABLES}
    def get_dataset(self, name):
        return SimpleNamespace(project=PROJECT, dataset_id=name.split(".")[-1])
    def list_tables(self, dataset):
        return [SimpleNamespace(table_id=t) for t in TABLES]
    def get_table(self, full_name):
        from scripts.plan_ocds_warehouse_landing import table_schema
        table = full_name.split(".")[-1]
        fields = [
            SimpleNamespace(name=f["name"], field_type=f["type"], mode=f["mode"])
            for f in table_schema(logical_schema()["tables"][table])
        ]
        return SimpleNamespace(
            project=PROJECT, dataset_id=STAGE.split(".")[1], table_id=table,
            table_type="TABLE", schema=fields, num_rows=self.counts[table],
            streaming_buffer=None,
        )
    def load_table_from_file(self, data, target, *, job_config, location, size, rewind):
        self.calls.append((target, job_config.write_disposition, job_config.create_disposition))
        self._last_bytes = data.read()
        self.counts[target.split(".")[-1]] = len(self._last_bytes.splitlines())
        return SimpleNamespace(job_id="mock-stage", error_result=None, errors=None,
                               output_rows=self.counts[target.split(".")[-1]],
                               result=lambda timeout: None)


class StageLoaderTests(unittest.TestCase):
    def setUp(self):
        self.fixture = patch("scripts.stage_ocds_incremental_delta.read_payloads",
                             return_value=fixture())
        self.fixture.start()
        self.addCleanup(self.fixture.stop)
        self.digest = patch("scripts.stage_ocds_incremental_delta.Path.read_bytes",
                            return_value=b"candidate-manifest")
        self.digest.start()
        self.addCleanup(self.digest.stop)

    def test_offline_does_not_connect_cloud(self):
        result = run(Path("candidate"))
        self.assertEqual(result["status"], "INCREMENTAL_STAGE_OFFLINE_PLAN")
        self.assertEqual(len(result["upload_tables"]), 4)
        self.assertFalse(result["cloud_changes"])

    def test_wrong_confirmation_blocks_billing_and_cloud(self):
        client = FakeClient()
        with self.assertRaisesRegex(ValueError, "exact --confirm-scope"):
            run(Path("candidate"), execute=True, confirmation="wrong",
                client=client, bigquery=FakeBQ,
                billing_checker=lambda _: self.fail("Billing unexpectedly called"))
        self.assertEqual(client.calls, [])

    def test_read_only_check_does_not_upload(self):
        client = FakeClient()
        with patch("scripts.stage_ocds_incremental_delta.inspect_metadata",
                   return_value={"status": "INCREMENTAL_LAB_METADATA_READY"}):
            result = run(Path("candidate"), check=True, client=client)
        self.assertEqual(result["status"], "INCREMENTAL_STAGE_EMPTY_PREFLIGHT_PASS")
        self.assertEqual(client.calls, [])

    def test_loads_only_four_nonempty_tables_write_empty(self):
        client = FakeClient()
        with patch("scripts.stage_ocds_incremental_delta.inspect_metadata",
                   return_value={"status": "INCREMENTAL_LAB_METADATA_READY"}):
            result = run(Path("candidate"), execute=True, confirmation=CONFIRM,
                         client=client, bigquery=FakeBQ,
                         billing_checker=lambda _: None)
        self.assertEqual(result["status"], "INCREMENTAL_STAGE_LOADS_METADATA_VERIFIED")
        self.assertEqual(len(client.calls), 4)
        self.assertTrue(all(t[1:] == ("WRITE_EMPTY", "CREATE_NEVER") for t in client.calls))
        self.assertEqual(result["loaded"]["awards"]["rows"], 0)
        self.assertFalse(result["publication_authorized"])

    def test_rejects_nonempty_stage_without_load(self):
        client = FakeClient()
        client.counts["processes"] = 1
        with patch("scripts.stage_ocds_incremental_delta.inspect_metadata",
                   return_value={"status": "INCREMENTAL_LAB_METADATA_READY"}):
            with self.assertRaisesRegex(ValueError, "not empty"):
                run(Path("candidate"), execute=True, confirmation=CONFIRM,
                    client=client, bigquery=FakeBQ, billing_checker=lambda _: None)
        self.assertEqual(client.calls, [])

    def test_billing_failure_blocks_upload(self):
        client = FakeClient()
        with self.assertRaisesRegex(ValueError, "billing"):
            run(Path("candidate"), execute=True, confirmation=CONFIRM,
                client=client, bigquery=FakeBQ,
                billing_checker=lambda _: (_ for _ in ()).throw(ValueError("billing disabled check failed")))
        self.assertEqual(client.calls, [])


if __name__ == "__main__":
    unittest.main()
