"""Reference mart controls without a warehouse or source mutation."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.reconcile_ocds_dbt_marts_offline import (
    fingerprint, mart_reference, numeric_nominal, reconcile,
)


def fixture():
    processes = [
        {"ocid": "ocds-a", "buyer_id": "buyer-a", "buyer_name": "Buyer A",
         "tender_id": "T-1", "title": "Example", "tender_status": "complete",
         "procurement_method": "open", "main_procurement_category": "services",
         "source_release_versions": 2,
         "first_available_release_at_utc": "2026-01-01T00:00:00Z",
         "last_available_release_at_utc": "2026-02-01T00:00:00Z",
         "amount_decimal": "100", "amount_gross_decimal": "120",
         "currency": "GBP", "source_file": "compiled-processes.json",
         "source_json_pointer": "/0/compiled_release",
         "top_level_classification_id": None},
        {"ocid": "ocds-b", "buyer_id": "buyer-b", "buyer_name": "Buyer B",
         "tender_id": "T-2", "title": "Other", "tender_status": "planning",
         "procurement_method": None, "main_procurement_category": None,
         "source_release_versions": 1,
         "first_available_release_at_utc": "2026-03-01T00:00:00Z",
         "last_available_release_at_utc": "2026-03-01T00:00:00Z",
         "amount_decimal": None, "amount_gross_decimal": None,
         "currency": None, "source_file": "compiled-processes.json",
         "source_json_pointer": "/1/compiled_release",
         "top_level_classification_id": "123"},
    ]
    awards = [
        {"ocid": "ocds-a", "status": "active", "amount_decimal": None},
        {"ocid": "ocds-a", "status": "pending", "amount_decimal": "0"},
        {"ocid": "ocds-a", "status": None, "amount_decimal": "125"},
    ]
    contracts = [
        {"ocid": "ocds-a", "status": "active", "amount_decimal": "120",
         "date_signed_utc": "2026-02-01T00:00:00Z", "has_reported_amendments": True},
        {"ocid": "ocds-a", "status": "terminated", "amount_decimal": None,
         "date_signed_utc": None, "has_reported_amendments": False},
    ]
    return {"processes": processes, "awards": awards, "contracts": contracts}


class OfflineMartReferenceTests(unittest.TestCase):
    def test_two_processes_avoid_join_multiplication(self):
        result = mart_reference(fixture())
        self.assertEqual(len(result["process_observations"]), 2)
        self.assertEqual(len(result["record_quality"]), 2)
        summary = result["summary"]
        self.assertEqual(summary["award_records"], 3)
        self.assertEqual(summary["contracts"], 2)
        self.assertEqual(summary["pending_award_records"], 1)
        self.assertEqual(summary["contracts_with_reported_amendments"], 1)

    def test_quality_coverage_null_and_nominal_counts(self):
        quality = mart_reference(fixture())["record_quality"]
        self.assertEqual(quality[0]["awards_without_published_net_amount"], 1)
        self.assertEqual(quality[0]["awards_with_zero_or_nominal_one_net"], 1)
        self.assertEqual(quality[0]["contracts_without_published_net_amount"], 1)
        self.assertTrue(quality[0]["is_top_level_classification_missing"])
        self.assertTrue(quality[1]["only_one_available_release"])
        self.assertEqual(quality[1]["award_records"], 0)

    def test_process_fields_and_statuses_remain_source_derived(self):
        obs = mart_reference(fixture())["process_observations"]
        self.assertEqual(obs[0]["published_tender_net_text"], "100")
        self.assertTrue(obs[0]["has_published_tender_net"])
        self.assertEqual(obs[0]["published_tender_currency"], "GBP")
        self.assertFalse(obs[1]["has_published_tender_net"])
        self.assertIsNone(obs[1]["published_tender_net_text"])
        self.assertEqual(obs[1]["tender_status"], "planning")

    def test_orphan_award_rejected(self):
        rows = fixture()
        rows["awards"][0]["ocid"] = "missing"
        with self.assertRaisesRegex(ValueError, "Orphan award"):
            mart_reference(rows)

    def test_orphan_contract_rejected(self):
        rows = fixture()
        rows["contracts"][0]["ocid"] = "missing"
        with self.assertRaisesRegex(ValueError, "Orphan contract"):
            mart_reference(rows)

    def test_duplicate_process_rejected(self):
        rows = fixture()
        rows["processes"].append(copy.deepcopy(rows["processes"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate OCID"):
            mart_reference(rows)

    def test_deterministic_reference_fingerprint(self):
        a = mart_reference(fixture())["process_observations"]
        b = mart_reference(fixture())["process_observations"]
        self.assertEqual(fingerprint(a), fingerprint(b))
        self.assertEqual(len(fingerprint(a)), 64)

    def test_verified_candidate_required_and_no_writes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for table, rows in fixture().items():
                (root / (table + ".jsonl")).write_text(
                    "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            allowed = {
                "status": "OCDS_WAREHOUSE_LANDING_PREFLIGHT_PASS",
                "row_counts": {"processes": 2, "awards": 3, "contracts": 2},
                "numeric_values_requiring_rounding_or_out_of_range": 0,
                "candidate_manifest_sha256": "source-hash",
                "source_compiled_sha256": "compiled-hash",
            }
            with patch("scripts.reconcile_ocds_dbt_marts_offline.warehouse_preflight",
                       return_value=allowed):
                report = reconcile(root, root)
            self.assertEqual(report["status"], "OCDS_OFFLINE_MART_REFERENCE_PASS")
            self.assertFalse(report["saved"])
            self.assertFalse(report["sql_executed"])
            self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})

    def test_failed_preflight_rejected(self):
        with patch("scripts.reconcile_ocds_dbt_marts_offline.warehouse_preflight",
                   return_value={"status": "FAIL"}):
            with self.assertRaisesRegex(ValueError, "have not passed"):
                reconcile(Path("nowhere"), Path("nowhere"))

    def test_nominal_decimal_is_exact(self):
        self.assertTrue(numeric_nominal({"amount_decimal": "0.00"}))
        self.assertTrue(numeric_nominal({"amount_decimal": "1.000"}))
        self.assertFalse(numeric_nominal({"amount_decimal": None}))
        self.assertFalse(numeric_nominal({"amount_decimal": "2"}))


if __name__ == "__main__":
    unittest.main()
