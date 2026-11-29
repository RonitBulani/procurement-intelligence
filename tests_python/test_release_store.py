"""Offline SQLite ingestion checks with realistic OCDS release packages."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.store_ocds_releases import check_pages, import_pages


def page(raw_dir, index, releases, *, previous=None):
    content = json.dumps({"releases": releases, "links": {"next": None}}).encode("utf-8")
    filename = f"page-{index:05d}.json"
    (raw_dir / filename).write_bytes(content)
    return {"file": filename, "sha256": hashlib.sha256(content).hexdigest(),
            "release_count": len(releases), "request_url": "https://example.test"}


def checkpoint(directory, entries, complete=False):
    (directory / "checkpoint.json").write_text(json.dumps({
        "pages": entries, "total_releases": sum(x["release_count"] for x in entries),
        "completed": complete,
    }), encoding="utf-8")


def release(release_id, status="active"):
    return {"ocid": "ocds-example-1", "id": release_id, "date": "2026-11-27T12:00:00Z",
            "tender": {"status": status}}


class ReleaseStoreTests(unittest.TestCase):
    def test_import_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_dir = root / "pages"
            input_dir.mkdir()
            checkpoint(input_dir, [page(input_dir, 1, [release("r1"), release("r2")])])
            db = root / "versions.sqlite"
            first = import_pages(input_dir, db)
            second = import_pages(input_dir, db)
            self.assertEqual(first["new_release_versions"], 2)
            self.assertEqual(second["new_release_versions"], 0)
            self.assertEqual(second["recorded_sightings"], 2)

    def test_changed_payload_preserves_both_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first_dir, next_dir = root / "first", root / "second"
            first_dir.mkdir()
            next_dir.mkdir()
            checkpoint(first_dir, [page(first_dir, 1, [release("r1")])])
            checkpoint(next_dir, [page(next_dir, 1, [release("r1", "changed")])])
            db = root / "versions.sqlite"
            import_pages(first_dir, db)
            summary = import_pages(next_dir, db)
            self.assertEqual(summary["unique_release_versions"], 2)
            self.assertEqual(summary["release_ids_with_multiple_versions"], 1)

    def test_connection_closes_after_successful_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "pages"
            folder.mkdir()
            checkpoint(folder, [page(folder, 1, [release("r1")])])
            database = root / "versions.sqlite"
            import_pages(folder, database)
            # This removal fails on Windows if the SQLite connection is open.
            database.unlink()
            self.assertFalse(database.exists())

    def test_hash_mismatch_blocks_database_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "pages"
            folder.mkdir()
            checkpoint(folder, [page(folder, 1, [release("r1")])])
            (folder / "page-00001.json").write_text("{}", encoding="utf-8")
            database = root / "versions.sqlite"
            with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                import_pages(folder, database)
            self.assertFalse(database.exists())

    def test_incomplete_collection_rejected_when_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "pages"
            folder.mkdir()
            checkpoint(folder, [page(folder, 1, [release("r1")])], complete=False)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                check_pages(folder, allow_partial=False)

    def test_multiple_pages_and_duplicate_release_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "pages"
            folder.mkdir()
            checkpoint(folder, [
                page(folder, 1, [release("r1")]),
                page(folder, 2, [release("r1"), release("r2")]),
            ])
            report = import_pages(folder, root / "versions.sqlite")
            self.assertEqual(report["unique_release_versions"], 2)
            self.assertEqual(report["recorded_sightings"], 3)
            self.assertEqual(report["new_pages_imported"], 2)

    def test_modified_page_after_import_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "pages"
            folder.mkdir()
            checkpoint(folder, [page(folder, 1, [release("r1")])])
            database = root / "versions.sqlite"
            import_pages(folder, database)
            checkpoint(folder, [page(folder, 1, [release("r2")])])
            with self.assertRaisesRegex(ValueError, "changed since import"):
                import_pages(folder, database)


if __name__ == "__main__":
    unittest.main()
