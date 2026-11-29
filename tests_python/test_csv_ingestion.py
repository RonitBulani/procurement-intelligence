"""Small local tests for the CSV audit; no Google Cloud account needed."""

import csv
import tempfile
import unittest
from pathlib import Path

from scripts.load_procurement_csv import audit, scan_csv, MAIN_COLUMNS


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
        self.assertTrue(differences)  # fixtures intentionally differ from baseline

    def test_main_ocid_must_be_unique(self):
        with self.assertRaisesRegex(ValueError, "Duplicate main ocids"):
            audit(self.main_csv(("one", "one")), self.awards_csv())

    def test_awards_cannot_reference_missing_procurement(self):
        with self.assertRaisesRegex(ValueError, "unknown main_ocids"):
            audit(self.main_csv(), self.awards_csv((("unknown", "1", ""),)))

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


if __name__ == "__main__":
    unittest.main()
