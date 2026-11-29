"""Check the CSV audit without needing a Google Cloud connection."""

import csv
import tempfile
import unittest
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.load_procurement_csv import (
    MAIN_COLUMNS,
    audit,
    check_staging_dataset,
    scan_csv,
    validate_headers,
    verify_loaded_count,
    load_staging,
)


MAIN_HEADERS = [
    "ocid", "buyer_id", "buyer_name", "tender_title", "tender_status",
    "tender_mainProcurementCategory",
    "tender_techniques_hasDynamicPurchasingSystem",
]
AWARD_HEADERS = ["main_ocid", "value_amount", "date"]


class CsvAuditTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def write_csv(self, name, headers, rows):
        target = self.root / name
        with target.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(headers)
            writer.writerows(rows)
        return target

    def main_csv(self, ids=("one", "two")):
        return self.write_csv("main.csv", MAIN_HEADERS, [
            [ocid, "BUYER", "Buyer", "Tender", "complete", "goods", "false"]
            for ocid in ids
        ])

    def awards_csv(self, rows=(("one", "", ""), ("one", "100", "2025-01-01"))):
        return self.write_csv("awards.csv", AWARD_HEADERS, rows)

    def test_audit_counts_missing_values_and_repeated_awards(self):
        report, differences = audit(self.main_csv(), self.awards_csv())
        self.assertEqual(report["stats"]["main_rows"], 2)
        self.assertEqual(report["stats"]["award_rows"], 2)
        self.assertEqual(report["stats"]["missing_amount_rows"], 1)
        self.assertEqual(report["stats"]["missing_date_rows"], 1)
        self.assertEqual(len(report["files"]["main"]["sha256"]), 64)
        # These two-record fixtures should not match the 2025 reference counts.
        self.assertTrue(differences)

    def test_main_ocid_must_be_unique(self):
        with self.assertRaisesRegex(ValueError, "Duplicate main ocids"):
            audit(self.main_csv(("one", "one")), self.awards_csv())

    def test_awards_cannot_reference_missing_procurement(self):
        with self.assertRaisesRegex(ValueError, "aren\'t in the main CSV"):
            audit(self.main_csv(), self.awards_csv((("unknown", "1", ""),)))

    def test_staging_cannot_target_existing_datasets(self):
        for dataset in ("procurement_raw", "procurement_analytics", "procurement_dbt_dev"):
            with self.subTest(dataset=dataset):
                with self.assertRaisesRegex(ValueError, "protected"):
                    check_staging_dataset("procurement_raw", dataset)

    def test_staging_cannot_target_source_dataset(self):
        with self.assertRaisesRegex(ValueError, "separate staging"):
            check_staging_dataset("other_source", "other_source")

    def test_required_headers(self):
        short_csv = self.write_csv("bad.csv", ["ocid"], [["one"]])
        with self.assertRaisesRegex(ValueError, "required columns missing"):
            scan_csv(short_csv, MAIN_COLUMNS, "ocid")

    def test_malformed_rows(self):
        bad_csv = self.write_csv(
            "bad.csv", MAIN_HEADERS,
            [["one", "B", "Buyer", "T", "complete", "goods", "false", "EXTRA"]],
        )
        with self.assertRaisesRegex(ValueError, "malformed row"):
            scan_csv(bad_csv, MAIN_COLUMNS, "ocid")

    def test_duplicate_and_blank_headers(self):
        for headers, error in [
            (["ocid", "ocid"], "duplicated"),
            (["ocid", "  "], "blank"),
        ]:
            with self.subTest(headers=headers):
                with self.assertRaisesRegex(ValueError, error):
                    validate_headers(headers, {"ocid"}, "bad.csv")

    def test_empty_csv_rejected(self):
        empty = self.write_csv("empty.csv", MAIN_HEADERS, [])
        with self.assertRaisesRegex(ValueError, "no data rows"):
            scan_csv(empty, MAIN_COLUMNS, "ocid")

    def test_invalid_utf8_rejected(self):
        invalid = self.root / "invalid.csv"
        invalid.write_bytes(b"ocid\\n\\xff\\n".decode("unicode_escape").encode("latin-1"))
        with self.assertRaisesRegex(ValueError, "invalid UTF-8"):
            scan_csv(invalid, {"ocid"}, "ocid")

    def test_multiline_quoted_field_supported(self):
        csv_path = self.write_csv("multiline.csv", MAIN_HEADERS, [
            ["one", "BUYER", "Buyer", "Tender\\ncontinued", "complete", "goods", "false"]
        ])
        self.assertEqual(scan_csv(csv_path, MAIN_COLUMNS, "ocid")["rows"], 1)

    def test_loaded_count_verification(self):
        verify_loaded_count("main_2025", 2, 2)
        with self.assertRaisesRegex(ValueError, "loaded 1 rows but audited 2"):
            verify_loaded_count("main_2025", 2, 1)

    def test_staging_checks_existing_table_before_upload(self):
        main_path = self.main_csv()
        client = MagicMock()
        client.get_dataset.return_value.location = "europe-west2"
        client.get_table.return_value = MagicMock()
        bigquery = types.ModuleType("google.cloud.bigquery")
        bigquery.Client = MagicMock(return_value=client)
        api_errors = types.ModuleType("google.api_core.exceptions")
        api_errors.NotFound = type("NotFound", (Exception,), {})
        google = types.ModuleType("google")
        google.__path__ = []
        cloud = types.ModuleType("google.cloud")
        cloud.__path__ = []
        api_core = types.ModuleType("google.api_core")
        api_core.__path__ = []
        with patch.dict(sys.modules, {
            "google": google, "google.cloud": cloud,
            "google.cloud.bigquery": bigquery,
            "google.api_core": api_core,
            "google.api_core.exceptions": api_errors,
        }):
            with self.assertRaisesRegex(ValueError, "already exists"):
                load_staging(
                    "demo", "procurement_raw", "procurement_ingest_dev",
                    "europe-west2", {"main_2025": main_path},
                )
        client.load_table_from_file.assert_not_called()

    def test_wrong_region_blocks_upload(self):
        main_path = self.main_csv()
        client = MagicMock()
        client.get_dataset.return_value.location = "US"
        bigquery = types.ModuleType("google.cloud.bigquery")
        bigquery.Client = MagicMock(return_value=client)
        api_errors = types.ModuleType("google.api_core.exceptions")
        api_errors.NotFound = type("NotFound", (Exception,), {})
        google = types.ModuleType("google")
        google.__path__ = []
        cloud = types.ModuleType("google.cloud")
        cloud.__path__ = []
        api_core = types.ModuleType("google.api_core")
        api_core.__path__ = []
        with patch.dict(sys.modules, {
            "google": google, "google.cloud": cloud,
            "google.cloud.bigquery": bigquery,
            "google.api_core": api_core,
            "google.api_core.exceptions": api_errors,
        }):
            with self.assertRaisesRegex(ValueError, "not europe-west2"):
                load_staging(
                    "demo", "procurement_raw", "procurement_ingest_dev",
                    "europe-west2", {"main_2025": main_path},
                )
        client.load_table_from_file.assert_not_called()


if __name__ == "__main__":
    unittest.main()
