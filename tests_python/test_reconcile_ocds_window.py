"""Read-only reconciliation checks for completed OCDS windows."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.reconcile_ocds_window import reconcile
from scripts.store_ocds_releases import import_pages
from tests_python.test_release_store import checkpoint, page, release


class ReconcileWindowTests(unittest.TestCase):
    def setup_window(self, root):
        folder = root / "window"
        folder.mkdir()
        checkpoint(folder, [page(folder, 1, [release("r1"), release("r2")])],
                   complete=True)
        db = root / "releases.sqlite"
        import_pages(folder, db, allow_partial=False)
        return folder, db

    def test_completed_window_reconciles(self):
        with tempfile.TemporaryDirectory() as temp:
            folder, db = self.setup_window(Path(temp))
            result = reconcile(folder, db)
            self.assertEqual(result["status"], "PASS")
            self.assertEqual(result["expected_releases"], 2)
            self.assertEqual(result["unique_ocids_in_window"], 1)

    def test_missing_database_does_not_get_created(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder, db = self.setup_window(root)
            db.unlink()
            with self.assertRaisesRegex(ValueError, "Database not found"):
                reconcile(folder, db)
            self.assertFalse(db.exists())

    def test_detects_deleted_sighting(self):
        with tempfile.TemporaryDirectory() as temp:
            folder, db = self.setup_window(Path(temp))
            # Commit the deliberate corruption, then close the handle on Windows.
            with closing(sqlite3.connect(db)) as connection:
                with connection:
                    connection.execute(
                        "DELETE FROM page_releases WHERE position=0"
                    )
            result = reconcile(folder, db)
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["missing_release_sightings"], 1)
            # Regression: SQLite must not keep a file handle open after the test.
            db.unlink()
            self.assertFalse(db.exists())

    def test_rejects_incomplete_window(self):
        with tempfile.TemporaryDirectory() as temp:
            folder, db = self.setup_window(Path(temp))
            checkpoint(folder, [page(folder, 1, [release("r1"), release("r2")])],
                       complete=False)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                reconcile(folder, db)


if __name__ == "__main__":
    unittest.main()
