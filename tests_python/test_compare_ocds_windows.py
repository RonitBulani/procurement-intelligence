"""Offline checks for cross-window release deduplication reports."""
import tempfile
import unittest
from pathlib import Path

from scripts.compare_ocds_windows import compare_windows
from scripts.store_ocds_releases import import_pages
from tests_python.test_release_store import checkpoint, page, release


class CompareWindowTests(unittest.TestCase):
    def test_overlap_and_revisions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            checkpoint(a, [page(a, 1, [release("r1"), release("r2")])], complete=True)
            checkpoint(b, [page(b, 1, [
                release("r1"), release("r2", "changed"), release("r3")
            ])], complete=True)
            database = root / "releases.sqlite"
            import_pages(a, database, allow_partial=False)
            import_pages(b, database, allow_partial=False)
            result = compare_windows(a, b, database)
            self.assertEqual(result["release_keys_in_both"], 2)
            self.assertEqual(result["identical_payload_versions_in_both"], 1)
            self.assertEqual(result["new_payload_versions_for_shared_keys_in_second"], 1)
            self.assertEqual(result["new_keys_in_second_window"], 1)
            self.assertEqual(result["release_keys_with_different_payload_versions"], 1)

    def test_rejects_unimported_window(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            checkpoint(a, [page(a, 1, [release("r1")])], complete=True)
            checkpoint(b, [page(b, 1, [release("r2")])], complete=True)
            database = root / "releases.sqlite"
            import_pages(a, database, allow_partial=False)
            with self.assertRaisesRegex(ValueError, "not been fully imported"):
                compare_windows(a, b, database)

    def test_rejects_partial_window(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            checkpoint(a, [page(a, 1, [release("r1")])], complete=True)
            checkpoint(b, [page(b, 1, [release("r1")])], complete=False)
            database = root / "releases.sqlite"
            import_pages(a, database, allow_partial=False)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                compare_windows(a, b, database)


if __name__ == "__main__":
    unittest.main()
