"""Offline tests for read-only procurement extract comparisons."""
import csv
import tempfile
import unittest
from pathlib import Path

from scripts.compare_procurement_extracts import compare_pair


def write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


class CompareExtractsTests(unittest.TestCase):
    def test_process_add_remove_and_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old.csv", Path(tmp) / "new.csv"
            write_csv(old, ["ocid", "status"], [["a", "old"], ["b", "same"], ["c", "gone"]])
            write_csv(new, ["ocid", "status"], [["a", "new"], ["b", "same"], ["d", "added"]])
            report = compare_pair(old, new, "ocid", unique_processes=True)
            self.assertEqual(report["ids_only_in_original"], 1)
            self.assertEqual(report["ids_only_in_download"], 1)
            self.assertEqual(report["ids_with_changed_rows"], 1)
            self.assertEqual(report["ids_with_matching_rows"], 1)

    def test_award_multiset_ignores_row_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old.csv", Path(tmp) / "new.csv"
            write_csv(old, ["main_ocid", "amount"], [["a", "3"], ["a", "4"]])
            write_csv(new, ["amount", "main_ocid"], [["4", "a"], ["3", "a"]])
            report = compare_pair(old, new, "main_ocid")
            self.assertEqual(report["ids_with_matching_rows"], 1)
            self.assertEqual(report["added_row_versions"], 0)
            self.assertEqual(report["removed_row_versions"], 0)

    def test_duplicated_process_id_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old.csv", Path(tmp) / "new.csv"
            write_csv(old, ["ocid"], [["a"], ["a"]])
            write_csv(new, ["ocid"], [["a"]])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                compare_pair(old, new, "ocid", unique_processes=True)

    def test_schema_difference_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old.csv", Path(tmp) / "new.csv"
            write_csv(old, ["ocid", "legacy"], [["a", "x"]])
            write_csv(new, ["ocid", "added"], [["a", "y"]])
            report = compare_pair(old, new, "ocid", unique_processes=True)
            self.assertEqual(report["columns_only_in_original"], ["legacy"])
            self.assertEqual(report["columns_only_in_download"], ["added"])


if __name__ == "__main__":
    unittest.main()
