"""Reproducibility tests for grouped OCDS release histories."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.prepare_ocds_processes import load_processes, prepare, prepare_manifest
from scripts.store_ocds_releases import canonical_release


def setup_db(path, releases):
    with closing(sqlite3.connect(path)) as con:
        with con:
            con.execute("CREATE TABLE release_versions (ocid TEXT, release_id TEXT, "
                        "payload_sha256 TEXT, payload_json TEXT)")
            for item in releases:
                ocid, release_id, digest, payload = canonical_release(item)
                con.execute("INSERT INTO release_versions VALUES (?, ?, ?, ?)",
                            (ocid, release_id, digest, payload))


def release(ocid, release_id, date="2026-11-27T00:00:00Z", amount=100):
    return {"ocid": ocid, "id": release_id, "date": date,
            "tender": {"value": {"amount": amount}}}


class ProcessPreparationTests(unittest.TestCase):
    def test_deterministic_order_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "test.sqlite"
            setup_db(database, [
                release("b", "r2", "2026-11-28T00:00:00Z"),
                release("a", "r2", "2026-11-28T00:00:00Z"),
                release("a", "r1", "2026-11-27T00:00:00Z"),
            ])
            groups, conflicts = load_processes(database)
            self.assertEqual(list(groups), ["a", "b"])
            self.assertEqual([r["id"] for r in groups["a"]], ["r1", "r2"])
            self.assertEqual(conflicts, [])
            first = prepare_manifest(groups, conflicts)
            second = prepare_manifest(groups, conflicts)
            self.assertEqual(first["prepared_sha256"], second["prepared_sha256"])
            self.assertEqual(first["processes_ready"], 2)

    def test_conflicting_identity_is_quarantined(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "test.sqlite"
            setup_db(database, [
                release("a", "r1", amount=100),
                release("a", "r1", amount=200),
                release("b", "r1"),
            ])
            groups, conflicts = load_processes(database)
            self.assertEqual(list(groups), ["b"])
            self.assertEqual(conflicts[0]["ocid"], "a")
            self.assertEqual(prepare_manifest(groups, conflicts)["processes_quarantined"], 1)

    def test_dry_run_does_not_create_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "test.sqlite"
            setup_db(database, [release("a", "r1")])
            target = Path(tmp) / "output"
            report = prepare(database, output_dir=target)
            self.assertEqual(report["mode"], "dry-run")
            self.assertFalse(target.exists())

    def test_unchanged_input_produces_same_hash_across_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "test.sqlite"
            setup_db(database, [release("a", "r1"), release("a", "r2")])
            expected = prepare(database)["prepared_sha256"]
            self.assertEqual(prepare(database)["prepared_sha256"], expected)
            self.assertEqual(prepare(database)["releases_ready"], 2)

    def test_missing_database_is_not_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "missing.sqlite"
            with self.assertRaisesRegex(ValueError, "not found"):
                load_processes(database)
            self.assertFalse(database.exists())


if __name__ == "__main__":
    unittest.main()
