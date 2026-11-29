"""Cloud-free stop-on-error tests for the separately approved BigQuery landing loads."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts.load_ocds_bigquery_landing import (
    PROJECT, LOCATION, LANDING, EXPIRY_MS,
    verify_saved_plan, verified_payloads, check_billing_disabled,
    inspect_cloud, execute_loads,
)
from scripts.plan_ocds_bigquery_landing_load import sha
from scripts.plan_ocds_warehouse_landing import EXPECTED


class LandingUploaderTests(unittest.TestCase):
    def fixture(self, root):
        prepared = root / "prepared"
        prepared.mkdir()
        candidate = root / "candidate"
        candidate.mkdir()
        schemas, tables, files = {}, {}, {}
        for name in EXPECTED:
            schema = [{"name": "ocid", "type": "STRING", "mode": "REQUIRED"}]
            schema_raw = (json.dumps(schema) + "\n").encode()
            schemas[name + ".schema.json"] = schema_raw
            raw = (json.dumps({"ocid": name}) + "\n").encode()
            (candidate / (name + ".jsonl")).write_bytes(raw)
            files[name + ".jsonl"] = sha(raw)
            tables[name] = {
                "schema_sha256": sha(schema_raw),
                "source_file_bytes": len(raw),
                "source_row_count": 1,
                "destination_table": f"{PROJECT}:{LANDING}.{name}",
            }
        (candidate / "manifest.json").write_text(json.dumps({"file_sha256": files}))
        plan = {"tables": tables, "source_total_rows": 8}
        for name, data in schemas.items():
            (prepared / name).write_bytes(data)
        (prepared / "landing-load-plan.json").write_text(json.dumps({
            **plan, "mode": "local-schema-preparation-only", "saved": True,
            "output_dir": str(prepared),
        }))
        return plan, schemas, candidate, prepared

    def test_saved_plan_and_ndjson_integrity(self):
        with tempfile.TemporaryDirectory() as td:
            plan, schemas, candidate, prepared = self.fixture(Path(td))
            verify_saved_plan(plan, schemas, prepared)
            self.assertEqual(len(verified_payloads(plan, candidate)), 8)
            (candidate / "contracts.jsonl").write_bytes(b'{"ocid":"other"}\n')
            with self.assertRaisesRegex(ValueError, "size drift|fingerprint drift"):
                verified_payloads(plan, candidate)

    def test_schema_and_plan_tampering_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            plan, schemas, _, prepared = self.fixture(Path(td))
            path = prepared / "awards.schema.json"
            path.write_bytes(b"[]")
            with self.assertRaisesRegex(ValueError, "schema differs"):
                verify_saved_plan(plan, schemas, prepared)
            path.write_bytes(schemas["awards.schema.json"])
            saved = prepared / "landing-load-plan.json"
            data = json.loads(saved.read_bytes())
            data["tables"]["awards"]["destination_table"] = "unsafe"
            saved.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "plan differs"):
                verify_saved_plan(plan, schemas, prepared)

    @patch("scripts.load_ocds_bigquery_landing.subprocess.run")
    @patch("scripts.load_ocds_bigquery_landing.shutil.which", return_value="gcloud")
    def test_billing_must_be_confirmed_disabled(self, which, run):
        run.return_value = SimpleNamespace(returncode=0, stdout="False\n")
        check_billing_disabled(PROJECT)
        for output in ("True", "", "False True"):
            run.return_value = SimpleNamespace(returncode=0, stdout=output)
            with self.assertRaisesRegex(ValueError, "Billing must"):
                check_billing_disabled(PROJECT)
        run.return_value = SimpleNamespace(returncode=1, stdout="False")
        with self.assertRaisesRegex(ValueError, "Billing must"):
            check_billing_disabled(PROJECT)

    def client(self, location=LOCATION, expiry=EXPIRY_MS, existing=False):
        client = Mock()
        client.project = PROJECT
        client.get_dataset.side_effect = lambda name: SimpleNamespace(
            project=PROJECT, dataset_id=name.split(".")[1],
            location=location, default_table_expiration_ms=expiry,
            reference=name)
        client.list_tables.side_effect = lambda ref: [object()] if existing else []
        return client

    def test_cloud_metadata_preflight_without_writes(self):
        client = self.client()
        self.assertTrue(inspect_cloud(client))
        self.assertEqual(client.get_dataset.call_count, 2)
        client.load_table_from_file.assert_not_called()

    def test_nonempty_wrong_region_expiry_and_project_blocked(self):
        for client in (self.client(existing=True), self.client(location="EU"),
                       self.client(expiry=0)):
            with self.assertRaises(ValueError):
                inspect_cloud(client)
        client = self.client()
        client.project = "not-approved"
        with self.assertRaisesRegex(ValueError, "wrong project"):
            inspect_cloud(client)

    @staticmethod
    def fake_api():
        class Field:
            def __init__(self, api):
                self.name, self.field_type, self.mode = api["name"], api["type"], api["mode"]
            @classmethod
            def from_api_repr(cls, api): return cls(api)
        return SimpleNamespace(
            SchemaField=Field,
            LoadJobConfig=lambda **args: SimpleNamespace(**args),
            SourceFormat=SimpleNamespace(NEWLINE_DELIMITED_JSON="NEWLINE_DELIMITED_JSON"),
            CreateDisposition=SimpleNamespace(CREATE_IF_NEEDED="CREATE_IF_NEEDED"),
            WriteDisposition=SimpleNamespace(WRITE_EMPTY="WRITE_EMPTY"),
        )

    def test_exactly_eight_write_empty_jobs_and_reconciliation(self):
        with tempfile.TemporaryDirectory() as td:
            plan, schemas, candidate, _ = self.fixture(Path(td))
            payloads = verified_payloads(plan, candidate)
            client = Mock()
            def upload(file, target, *, job_config, location, size, rewind):
                self.assertEqual(job_config.write_disposition, "WRITE_EMPTY")
                self.assertEqual(job_config.max_bad_records, 0)
                self.assertFalse(job_config.autodetect)
                self.assertEqual(location, LOCATION)
                self.assertEqual(size, len(file.getvalue()))
                self.assertTrue(target.startswith(PROJECT + "." + LANDING + "."))
                return SimpleNamespace(
                    job_id="mock-job", output_rows=1, errors=None, error_result=None,
                    result=lambda: None,
                )
            client.load_table_from_file.side_effect = upload
            client.get_table.side_effect = lambda target: SimpleNamespace(
                project=PROJECT, dataset_id=LANDING, num_rows=1,
                schema=[self.fake_api().SchemaField(
                    {"name": "ocid", "type": "STRING", "mode": "REQUIRED"})],
            )
            self.assertEqual(len(execute_loads(client, self.fake_api(), plan, schemas, payloads)), 8)
            self.assertEqual(client.load_table_from_file.call_count, 8)

    def test_failed_first_job_stops_remaining_uploads(self):
        with tempfile.TemporaryDirectory() as td:
            plan, schemas, candidate, _ = self.fixture(Path(td))
            client = Mock()
            client.load_table_from_file.return_value = SimpleNamespace(
                job_id="failure", output_rows=1, error_result={"reason": "invalid"},
                errors=["invalid"], result=lambda: None,
            )
            with self.assertRaisesRegex(ValueError, "load job returned errors"):
                execute_loads(client, self.fake_api(), plan, schemas,
                              verified_payloads(plan, candidate))
            self.assertEqual(client.load_table_from_file.call_count, 1)
            client.get_table.assert_not_called()


if __name__ == "__main__":
    unittest.main()
