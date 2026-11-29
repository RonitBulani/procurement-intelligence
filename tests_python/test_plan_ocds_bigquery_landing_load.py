"""Offline tests for explicit, non-deploying OCDS BigQuery landing schemas."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.plan_ocds_bigquery_landing_load import (
    build_load_plan, prepare_local_schemas,
)
from scripts.prepare_ocds_analytical_rows import logical_schema

COUNTS = {
    "processes": 434, "release_events": 554, "lots": 532,
    "awards": 439, "contracts": 238, "parties": 1137,
    "award_supplier_links": 651, "award_lot_links": 413,
}


def fake_gate(sizes):
    return {
        "status": "OCDS_BIGQUERY_SANDBOX_CHANGE_PLAN_PASS",
        "cloud_connected": False,
        "deployment_authorized": False,
        "proposed_datasets_not_created": {
            "landing": "procurement_ocds_landing_sandbox",
            "transform": "procurement_ocds_models_sandbox",
        },
        "source_rows_by_table": COUNTS,
        "source_total_rows": 4398,
        "source_ndjson_bytes_by_table": sizes,
        "source_ndjson_bytes_total": sum(sizes.values()),
        "source_compiled_sha256": "c" * 64,
        "candidate_manifest_sha256": "d" * 64,
    }


class LandingSchemaPlanTests(unittest.TestCase):
    def fixture(self, root):
        candidate = root / "candidate"
        candidate.mkdir()
        (candidate / "logical-schema.json").write_text(
            json.dumps(logical_schema()), encoding="utf8")
        sizes = {}
        for name in COUNTS:
            raw = ('{"ocid":"sample","table":"' + name + '"}\n').encode("utf8")
            (candidate / (name + ".jsonl")).write_bytes(raw)
            sizes[name] = len(raw)
        return candidate, fake_gate(sizes)

    def run_plan(self, candidate, report):
        with patch("scripts.plan_ocds_bigquery_landing_load.plan_change_gate",
                   return_value=report):
            return build_load_plan(Path("."), Path("blueprint"),
                                   candidate, Path("snapshot"))

    def test_valid_eight_table_explicit_schema(self):
        with tempfile.TemporaryDirectory() as td:
            candidate, report = self.fixture(Path(td))
            plan, payloads = self.run_plan(candidate, report)
            self.assertEqual(plan["status"], "OCDS_BIGQUERY_LANDING_SCHEMAS_VALIDATED")
            self.assertEqual(len(payloads), 8)
            self.assertEqual(plan["source_total_rows"], 4398)
            self.assertEqual(plan["location"], "europe-west2")
            self.assertFalse(plan["saved"])
            self.assertFalse(plan["cloud_connected"])
            self.assertFalse(plan["load_authorized"])
            self.assertEqual(plan["future_load_config_not_executed"]["write_disposition"], "WRITE_EMPTY")

    def test_financial_values_are_strings_not_numeric(self):
        with tempfile.TemporaryDirectory() as td:
            c, report = self.fixture(Path(td))
            _, schemas = self.run_plan(c, report)
            for table in ("processes", "lots", "awards", "contracts"):
                columns = {f["name"]: f for f in json.loads(schemas[table + ".schema.json"])}
                for name in ("amount_decimal", "amount_gross_decimal"):
                    self.assertEqual(columns[name]["type"], "STRING")
                    self.assertEqual(columns[name]["mode"], "NULLABLE")

    def test_repeated_tags_roles_and_timestamps(self):
        with tempfile.TemporaryDirectory() as td:
            c, report = self.fixture(Path(td))
            _, schemas = self.run_plan(c, report)
            event = {f["name"]: f for f in json.loads(schemas["release_events.schema.json"])}
            party = {f["name"]: f for f in json.loads(schemas["parties.schema.json"])}
            proc = {f["name"]: f for f in json.loads(schemas["processes.schema.json"])}
            self.assertEqual(event["tags"]["mode"], "REPEATED")
            self.assertEqual(party["roles"]["mode"], "REPEATED")
            self.assertEqual(event["published_at_utc"]["type"], "TIMESTAMP")
            self.assertEqual(proc["source_release_versions"]["type"], "INT64")

    def test_bad_warehouse_gate_blocks_plan(self):
        with tempfile.TemporaryDirectory() as td:
            c, report = self.fixture(Path(td))
            report["status"] = "FAIL"
            with self.assertRaisesRegex(ValueError, "Offline change gate"):
                self.run_plan(c, report)

    def test_dataset_name_divergence_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            c, report = self.fixture(Path(td))
            report["proposed_datasets_not_created"]["landing"] = "procurement_raw"
            with self.assertRaisesRegex(ValueError, "dataset names"):
                self.run_plan(c, report)

    def test_inaccurate_source_byte_size_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            c, report = self.fixture(Path(td))
            report["source_ndjson_bytes_by_table"]["awards"] += 1
            with self.assertRaisesRegex(ValueError, "length changed"):
                self.run_plan(c, report)

    def test_malformed_composite_key_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            c, report = self.fixture(Path(td))
            spec = json.loads((c / "logical-schema.json").read_bytes())
            spec["tables"]["awards"]["columns"]["award_id"] = "string_nullable"
            (c / "logical-schema.json").write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError, "Composite key"):
                self.run_plan(c, report)

    def test_local_prepare_only_and_nonoverwrite(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            c, report = self.fixture(root)
            before = {p.name: p.read_bytes() for p in c.iterdir()}
            plan, schemas = self.run_plan(c, report)
            out = root / "offline-plan"
            prepare_local_schemas(plan, schemas, out)
            self.assertEqual(len(list(out.iterdir())), 9)
            self.assertTrue((out / "processes.schema.json").exists())
            self.assertTrue(json.loads((out / "landing-load-plan.json").read_bytes())["saved"])
            self.assertEqual(before, {p.name: p.read_bytes() for p in c.iterdir()})
            with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
                prepare_local_schemas(plan, schemas, out)

    def test_missing_contract_columns_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            c, report = self.fixture(Path(td))
            spec = json.loads((c / "logical-schema.json").read_bytes())
            del spec["tables"]["contracts"]["columns"]["source_file"]
            (c / "logical-schema.json").write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError, "trace fields"):
                self.run_plan(c, report)
