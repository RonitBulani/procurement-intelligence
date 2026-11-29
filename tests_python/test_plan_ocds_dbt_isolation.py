"""No-deployment design checks for isolated 2026 OCDS dbt sources."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.plan_ocds_dbt_isolation import (
    validate_names, verify_legacy_boundary, propose,
)


def make_legacy_repo(root):
    (root / "models/staging").mkdir(parents=True)
    (root / "models/intermediate").mkdir()
    (root / "models/marts").mkdir()
    (root / "dbt_project.yml").write_text(
        'name: procurement_intelligence\nmodel-paths: ["models"]\n')
    (root / "models/staging/_sources.yml").write_text(
        "sources:\n  - name: procurement_raw\n"
        "    tables:\n      - name: main_2025\n      - name: awards_2025\n")
    for path in (
        "models/staging/stg_procurement_main.sql",
        "models/intermediate/int_procurement_award_counts.sql",
        "models/marts/dim_buyer.sql",
    ):
        (root / path).write_text("SELECT 1 AS original_2025_query\n")
    (root / "models/marts/fact_procurement.sql").write_text(
        "SELECT * FROM {{ ref('int_procurement_award_counts') }}\n")


def example_preflight():
    return {
        "status": "OCDS_WAREHOUSE_LANDING_PREFLIGHT_PASS",
        "source_compiled_sha256": "original-compiled",
        "candidate_manifest_sha256": "original-candidate",
        "row_counts": {
            "processes": 1, "release_events": 2, "lots": 1, "awards": 1,
            "contracts": 1, "parties": 1, "award_supplier_links": 1,
            "award_lot_links": 1,
        },
        "total_rows": 9, "non_null_published_monetary_values": 3,
        "numeric_values_requiring_rounding_or_out_of_range": 0,
    }


class IsolationDesignTests(unittest.TestCase):
    def test_proposed_names_are_separate_from_2025(self):
        validate_names("procurement_ocds_landing_sandbox",
                       "procurement_ocds_models_sandbox",
                       "procurement_ocds_v1_landing")

    def test_rejects_overlapping_or_invalid_dataset_names(self):
        with self.assertRaisesRegex(ValueError, "overlap protected"):
            validate_names("procurement_raw", "ocds_models", "ocds_landing")
        with self.assertRaisesRegex(ValueError, "must be separate"):
            validate_names("same", "same", "ocds_landing")
        with self.assertRaisesRegex(ValueError, "Invalid landing"):
            validate_names("bad-dataset", "new_models", "ocds_landing")

    def test_original_2025_models_remain_intact(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_legacy_repo(root)
            report = verify_legacy_boundary(root)
            self.assertEqual(report["original_source_tables"],
                             ["main_2025", "awards_2025"])
            self.assertFalse(report["ocds_models_currently_in_dbt_model_path"])

    def test_legacy_model_ref_to_new_source_blocks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_legacy_repo(root)
            model = root / "models/marts/dim_buyer.sql"
            model.write_text("SELECT * FROM ocds_v1_processes\n")
            with self.assertRaisesRegex(ValueError, "unexpectedly references OCDS"):
                verify_legacy_boundary(root)

    def test_deployable_ocds_model_dir_blocks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_legacy_repo(root)
            (root / "models/ocds_v1").mkdir()
            with self.assertRaisesRegex(ValueError, "deployable OCDS models"):
                verify_legacy_boundary(root)

    def test_proposal_is_read_only_and_has_no_spend_metrics(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_legacy_repo(root)
            before = {x.relative_to(root): x.read_bytes()
                      for x in root.rglob("*") if x.is_file()}
            with patch("scripts.plan_ocds_dbt_isolation.preflight_plan",
                       return_value=example_preflight()):
                result = propose(root, root / "candidate", root / "snapshot")
            self.assertEqual(result["status"], "OCDS_DBT_ISOLATION_DESIGN_PASS")
            self.assertFalse(result["saved"])
            self.assertFalse(result["cloud_changes"])
            self.assertEqual(len(result["proposed_source_tables"]), 8)
            self.assertEqual(len(result["proposed_dbt_model_names"]), 12)
            self.assertTrue(all("ocds_v1_" in x for x
                                in result["proposed_dbt_model_names"]))
            self.assertTrue(all("spend" not in name.lower() for name in
                                result["safe_first_metrics"]))
            self.assertEqual(before, {x.relative_to(root): x.read_bytes()
                                      for x in root.rglob("*") if x.is_file()})

    def test_failed_landing_preflight_blocks_proposal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_legacy_repo(root)
            with patch("scripts.plan_ocds_dbt_isolation.preflight_plan",
                       return_value={"status": "FAIL"}):
                with self.assertRaisesRegex(ValueError, "did not pass"):
                    propose(root, root / "candidate", root / "snapshot")


if __name__ == "__main__":
    unittest.main()
