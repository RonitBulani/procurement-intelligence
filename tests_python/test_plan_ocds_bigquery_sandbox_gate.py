"""Planning-only, cloud-disconnected BigQuery change-gate tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from scripts.plan_ocds_bigquery_sandbox_gate import plan_change_gate

TABLES = {
    "processes": 434, "release_events": 554, "lots": 532,
    "awards": 439, "contracts": 238, "parties": 1137,
    "award_supplier_links": 651, "award_lot_links": 413,
}


def fixture_design():
    return {
        "status": "OCDS_DBT_ISOLATION_DESIGN_PASS",
        "saved": False, "cloud_changes": False,
        "source_compiled_sha256": "a" * 64,
        "candidate_manifest_sha256": "b" * 64,
        "proposed_separate_landing_dataset": "procurement_ocds_landing_sandbox",
        "proposed_separate_transform_dataset": "procurement_ocds_models_sandbox",
        "proposed_source_tables": [
            {"table": name, "row_count": n} for name, n in TABLES.items()
        ],
        "sample_entity_rows": sum(TABLES.values()),
    }


def fixture_rehearsal():
    return {
        "status": "OCDS_SQLITE_LOGIC_REHEARSAL_PASS",
        "saved": False, "cloud_changes": False,
        "bigquery_sql_executed": False,
        "source_compiled_sha256": "a" * 64,
        "candidate_manifest_sha256": "b" * 64,
        "landing_row_counts": dict(TABLES),
        "model_row_counts": {
            "fct_ocds_v1_process_observations": 434,
            "fct_ocds_v1_record_quality": 434,
        },
        "singular_sql_tests_passed": 11,
        "rehearsed_python_equivalent_mart_sha256": {
            "process_observations": "c" * 64, "record_quality": "d" * 64,
        },
    }


class SandboxChangeGateTests(TestCase):
    def setup_files(self, folder):
        root = Path(folder)
        for name in TABLES:
            (root / (name + ".jsonl")).write_bytes((name + "\n").encode())
        return root

    def invoke(self, candidate, design=None, rehearsal=None):
        with patch("scripts.plan_ocds_bigquery_sandbox_gate.propose",
                   return_value=fixture_design() if design is None else design), patch(
                   "scripts.plan_ocds_bigquery_sandbox_gate.rehearse",
                   return_value=fixture_rehearsal() if rehearsal is None else rehearsal):
            return plan_change_gate(Path("."), Path("blueprints/ocds_v1_dbt"),
                                    candidate, Path("snapshot"))

    def test_valid_plan_is_read_only_and_not_approved(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            result = self.invoke(root)
            self.assertEqual(result["status"], "OCDS_BIGQUERY_SANDBOX_CHANGE_PLAN_PASS")
            self.assertFalse(result["deployment_authorized"])
            self.assertFalse(result["cloud_connected"])
            self.assertFalse(result["saved"])
            self.assertEqual(result["source_total_rows"], 4398)
            self.assertEqual(result["local_sql_tests_passed"], 11)
            self.assertEqual(result["source_ndjson_bytes_total"],
                             sum(len(x) + 1 for x in TABLES))
            self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})

    def test_source_fingerprint_disagreement_rejected(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            bad = fixture_rehearsal()
            bad["source_compiled_sha256"] = "wrong"
            with self.assertRaisesRegex(ValueError, "Compiled snapshot fingerprint"):
                self.invoke(root, rehearsal=bad)

    def test_missing_sql_test_blocks_plan(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            bad = fixture_rehearsal()
            bad["singular_sql_tests_passed"] = 10
            with self.assertRaisesRegex(ValueError, "not all passed"):
                self.invoke(root, rehearsal=bad)

    def test_unexpected_model_grain_rejected(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            bad = fixture_rehearsal()
            bad["model_row_counts"]["fct_ocds_v1_record_quality"] = 433
            with self.assertRaisesRegex(ValueError, "row count mismatch"):
                self.invoke(root, rehearsal=bad)

    def test_changed_landing_count_rejected(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            bad = fixture_rehearsal()
            bad["landing_row_counts"]["awards"] = 440
            with self.assertRaisesRegex(ValueError, "Eight landing tables"):
                self.invoke(root, rehearsal=bad)

    def test_missing_jsonl_blocks_plan(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            (root / "contracts.jsonl").unlink()
            with self.assertRaises(FileNotFoundError):
                self.invoke(root)

    def test_overlapping_protected_cloud_dataset_rejected(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            bad = fixture_design()
            bad["proposed_separate_transform_dataset"] = "procurement_raw"
            with self.assertRaisesRegex(ValueError, "overlap protected 2025"):
                self.invoke(root, design=bad)

    def test_falsely_claimed_cloud_execution_rejected(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            bad = fixture_rehearsal()
            bad["bigquery_sql_executed"] = True
            with self.assertRaisesRegex(ValueError, "claims BigQuery SQL"):
                self.invoke(root, rehearsal=bad)

    def test_no_reference_fingerprint_rejected(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            bad = fixture_rehearsal()
            bad["rehearsed_python_equivalent_mart_sha256"]["record_quality"] = "INVALID"
            with self.assertRaisesRegex(ValueError, "Reference mart fingerprint"):
                self.invoke(root, rehearsal=bad)

    def test_failed_design_cannot_proceed(self):
        with TemporaryDirectory() as tmp:
            root = self.setup_files(tmp)
            bad = fixture_design()
            bad["status"] = "FAIL"
            with self.assertRaisesRegex(ValueError, "design is not validated"):
                self.invoke(root, design=bad)
