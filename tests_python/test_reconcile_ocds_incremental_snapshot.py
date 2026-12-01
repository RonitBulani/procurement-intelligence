"""Local-only tests for complete-process reconciliation and recovery safeguards."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.prepare_ocds_analytical_rows import TABLES, logical_schema
from scripts.reconcile_ocds_incremental_snapshot import (
    reconcile, load_snapshot, validate_rows,
)


class SnapshotReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.one = self.root / "candidate-one"
        self.two = self.root / "candidate-two"
        self.one.mkdir()
        self.two.mkdir()
        (self.one / "manifest.json").write_text('{"v":1}')
        (self.two / "manifest.json").write_text('{"v":2}')
        self.schema = logical_schema()
        self.first = {name: [] for name in TABLES}
        self.first["processes"] = [{"ocid": "process-1", "title": "original"}]
        self.first["release_events"] = [{"ocid": "process-1", "release_id": "one"}]
        self.first["lots"] = [{"ocid": "process-1", "lot_id": "removed"}]
        self.second = {name: [] for name in TABLES}
        self.second["processes"] = [{"ocid": "process-1", "title": "updated"}]
        self.second["release_events"] = [{"ocid": "process-1", "release_id": "two"}]

        # Supply complete typed fixture records from schema, rather than
        # bypassing snapshot validation or relying on a live publisher.
        def fill(row, table):
            result = {}
            for key, kind in self.schema["tables"][table]["columns"].items():
                if key in row:
                    result[key] = row[key]
                elif kind == "array_string":
                    result[key] = []
                elif kind == "boolean":
                    result[key] = False
                elif kind == "integer":
                    result[key] = 1
                elif kind == "timestamp_utc":
                    result[key] = "2026-11-29T00:00:00Z"
                elif kind == "string":
                    result[key] = "fixture"
                else:
                    result[key] = None
            return result

        for batch in (self.first, self.second):
            for table in TABLES:
                batch[table] = [fill(row, table) for row in batch[table]]

    def candidate(self, directory):
        return (
            {"ocid": "process-1"},
            self.first if directory == self.one else self.second,
            self.schema,
        )

    def test_new_snapshot_then_replace_removes_stale_lot_and_release(self):
        with patch("scripts.reconcile_ocds_incremental_snapshot.load_candidate",
                   side_effect=lambda p: self.candidate(p)):
            first_dir = self.root / "snapshot-one"
            second_dir = self.root / "snapshot-two"
            one = reconcile(None, [self.one], first_dir, execute=True)
            self.assertEqual(one["process_count"], 1)
            self.assertEqual(one["table_row_counts"]["lots"], 1)
            two = reconcile(first_dir, [self.two], second_dir, execute=True)
        self.assertEqual(two["table_row_counts"]["lots"], 0)
        _, rows, _ = load_snapshot(second_dir)
        self.assertEqual(rows["processes"][0]["title"], "updated")
        self.assertEqual(rows["release_events"][0]["release_id"], "two")

    def test_same_candidate_is_idempotent_noop(self):
        with patch("scripts.reconcile_ocds_incremental_snapshot.load_candidate",
                   side_effect=lambda p: self.candidate(p)):
            base = self.root / "base"
            reconcile(None, [self.one], base, execute=True)
            result = reconcile(base, [self.one], self.root / "no-op", execute=False)
        self.assertEqual(result["changed_ocids"], [])
        self.assertEqual(result["unchanged_ocids"], ["process-1"])
        self.assertEqual(result["table_row_counts"]["lots"], 1)

    def test_tampered_snapshot_fails_closed(self):
        with patch("scripts.reconcile_ocds_incremental_snapshot.load_candidate",
                   side_effect=lambda p: self.candidate(p)):
            directory = self.root / "saved"
            reconcile(None, [self.one], directory, execute=True)
        with (directory / "lots.jsonl").open("ab") as stream:
            stream.write(b'{"unexpected":"row"}\n')
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            load_snapshot(directory)

    def test_dry_run_creates_no_snapshot(self):
        with patch("scripts.reconcile_ocds_incremental_snapshot.load_candidate",
                   side_effect=lambda p: self.candidate(p)):
            result = reconcile(None, [self.one], self.root / "dry")
        self.assertEqual(result["status"], "LOCAL_OCDS_SNAPSHOT_DRY_RUN")
        self.assertFalse((self.root / "dry").exists())

    def test_duplicate_affected_ocids_are_rejected(self):
        with patch("scripts.reconcile_ocds_incremental_snapshot.load_candidate",
                   side_effect=lambda p: self.candidate(p)):
            with self.assertRaisesRegex(ValueError, "Duplicate OCID"):
                reconcile(None, [self.one, self.two], self.root / "duplicate")

    def test_orphan_related_entities_are_rejected(self):
        extra = {name: [] for name in TABLES}
        extra["lots"] = self.first["lots"]
        with self.assertRaisesRegex(ValueError, "Orphan"):
            validate_rows(extra, self.schema)

    def test_existing_immutable_snapshot_not_overwritten(self):
        with patch("scripts.reconcile_ocds_incremental_snapshot.load_candidate",
                   side_effect=lambda p: self.candidate(p)):
            base = self.root / "fixed"
            reconcile(None, [self.one], base, execute=True)
            with self.assertRaisesRegex(ValueError, "overwrite"):
                reconcile(None, [self.two], base, execute=True)


if __name__ == "__main__":
    unittest.main()
