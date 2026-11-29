"""Tests for field-level differences between procurement extracts."""
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.inspect_extract_differences import explain_differences


def write_rows(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


class ExplainDifferencesTests(unittest.TestCase):
    def test_changed_fields_and_missing_awards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_main, new_main = root / "old-main.csv", root / "new-main.csv"
            old_awards, new_awards = root / "old-awards.csv", root / "new-awards.csv"
            write_rows(old_main, ["ocid", "status", "buyer"], [
                ["a", "open", "A"], ["b", "closed", "B"], ["c", "open", "C"],
            ])
            write_rows(new_main, ["ocid", "status", "buyer"], [
                ["a", "closed", "A"], ["b", "closed", "B"],
            ])
            write_rows(old_awards, ["main_ocid", "value"], [
                ["a", "20"], ["c", "10"], ["c", "15"],
            ])
            write_rows(new_awards, ["main_ocid", "value"], [["a", "20"]])
            data = explain_differences(old_main, old_awards, new_main, new_awards)
            self.assertEqual(data["processes"]["only_in_original"], ["c"])
            self.assertEqual(
                data["processes"]["changed_processes"],
                [{"ocid": "a", "changed_fields": ["status"]}],
            )
            self.assertEqual(data["processes"]["changed_fields_frequency"], {"status": 1})
            self.assertEqual(data["awards"]["process_ids_missing_from_download"], {"c": 2})
            self.assertEqual(data["awards"]["missing_award_ids_also_missing_from_main"], 1)
            self.assertEqual(data["awards"]["missing_award_ids_still_in_downloaded_main"], [])

    def test_awards_can_disappear_while_process_remains(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_main, new_main = root / "old-main.csv", root / "new-main.csv"
            old_awards, new_awards = root / "old-awards.csv", root / "new-awards.csv"
            write_rows(old_main, ["ocid"], [["a"], ["b"]])
            write_rows(new_main, ["ocid"], [["a"], ["b"]])
            write_rows(old_awards, ["main_ocid"], [["a"]])
            write_rows(new_awards, ["main_ocid"], [["b"]])
            data = explain_differences(old_main, old_awards, new_main, new_awards)
            self.assertEqual(
                data["awards"]["missing_award_ids_still_in_downloaded_main"], ["a"]
            )
            self.assertEqual(data["awards"]["missing_award_ids_also_missing_from_main"], 0)

    def test_direct_script_invocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_main, new_main = root / "old-main.csv", root / "new-main.csv"
            old_awards, new_awards = root / "old-awards.csv", root / "new-awards.csv"
            write_rows(old_main, ["ocid"], [["a"]])
            write_rows(new_main, ["ocid"], [["a"]])
            write_rows(old_awards, ["main_ocid"], [["a"]])
            write_rows(new_awards, ["main_ocid"], [["a"]])
            script = Path(__file__).resolve().parents[1] / "scripts" / "inspect_extract_differences.py"
            result = subprocess.run(
                [
                    sys.executable, str(script),
                    "--original-main", str(old_main),
                    "--original-awards", str(old_awards),
                    "--downloaded-main", str(new_main),
                    "--downloaded-awards", str(new_awards),
                ],
                capture_output=True, text=True, check=False,
                cwd=root,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('"changed_processes": []', result.stdout)

    def test_rejects_duplicate_main_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_main, new_main = root / "old-main.csv", root / "new-main.csv"
            old_awards, new_awards = root / "old-awards.csv", root / "new-awards.csv"
            write_rows(old_main, ["ocid"], [["a"], ["a"]])
            write_rows(new_main, ["ocid"], [["a"]])
            write_rows(old_awards, ["main_ocid"], [["a"]])
            write_rows(new_awards, ["main_ocid"], [["a"]])
            with self.assertRaisesRegex(ValueError, "one row per ocid"):
                explain_differences(old_main, old_awards, new_main, new_awards)


if __name__ == "__main__":
    unittest.main()
