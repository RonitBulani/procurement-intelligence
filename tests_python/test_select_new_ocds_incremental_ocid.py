"""Tests for offline verified shortlist of as-yet-unsnapshotted OCDS OCIDs."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.select_new_ocds_incremental_ocid import shortlist
from scripts.prepare_ocds_analytical_rows import stable_json


class ShortlistTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.snapshot = self.root / "snapshot"
        self.snapshot.mkdir()
        (self.snapshot / "manifest.json").write_bytes(stable_json({"test_snapshot": True}))
        self.receipt = self.root / "receipt"
        self.proposal = self.root / "proposal"
        self.plan_file = self.root / "backfill.json"
        self.export = self.root / "export"
        self.items = [
            {"ocid": "ocds-h6vhtk-known", "priority": "P0",
             "reasons": ["missing_top_level_buyer"], "observed_release_count": 1},
            {"ocid": "ocds-h6vhtk-new", "priority": "P1",
             "reasons": ["single_release_update_or_cancellation"], "observed_release_count": 1},
            {"ocid": "ocds-h6vhtk-lower", "priority": "P2",
             "reasons": [], "observed_release_count": 1},
        ]
        self.reference = {
            "status": "VERIFIED_BACKFILL_PLAN",
            "items": self.items,
            "items_sha256": "items",
            "source_export_manifest_sha256": "exporthash",
            "priority_counts": {"P0": 1, "P1": 1, "P2": 1, "P3": 0},
        }
        self.plan_file.write_bytes(stable_json(self.reference))
        self.manifest = {"ocid_sources": {"ocds-h6vhtk-known": "a" * 64}}
        self.rows = {"processes": [{"ocid": "ocds-h6vhtk-known"}]}
        self.evidence = {"generation": "v_" + "a" * 24,
                         "checkpoints": [{"status": "VALIDATED"} for _ in range(3)]}
        for name, obj in (
            ("scripts.select_new_ocds_incremental_ocid.load_snapshot",
             (self.manifest, self.rows, {})),
            ("scripts.select_new_ocds_incremental_ocid.audit_checkpoints", self.evidence),
            ("scripts.select_new_ocds_incremental_ocid.plan_backfill", self.reference),
        ):
            p = patch(name, return_value=obj)
            p.start()
            self.addCleanup(p.stop)

    def test_new_priority_candidate_selected(self):
        result = shortlist(self.snapshot, self.receipt, self.proposal,
                           self.plan_file, self.export)
        self.assertEqual(result["status"], "OCDS_NEW_PRIORITY_OCID_OFFLINE_SHORTLIST")
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["ocid"], "ocds-h6vhtk-new")
        self.assertEqual(result["network_requests"], 0)
        self.assertFalse(result["cloud_changes"])

    def test_none_eligible_when_all_priority_ocids_seen(self):
        self.manifest["ocid_sources"]["ocds-h6vhtk-new"] = "b" * 64
        self.rows["processes"].append({"ocid": "ocds-h6vhtk-new"})
        result = shortlist(self.snapshot, self.receipt, self.proposal,
                           self.plan_file, self.export)
        self.assertEqual(result["status"], "OCDS_NEW_PRIORITY_OCID_NONE_ELIGIBLE")

    def test_reject_incomplete_snapshot_evidence(self):
        self.evidence["checkpoints"].pop()
        with self.assertRaisesRegex(ValueError, "evidence incomplete"):
            shortlist(self.snapshot, self.receipt, self.proposal,
                      self.plan_file, self.export)

    def test_reject_stale_plan(self):
        self.reference["items_sha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "stale"):
            shortlist(self.snapshot, self.receipt, self.proposal,
                      self.plan_file, self.export)

    def test_reject_bad_limit(self):
        with self.assertRaisesRegex(ValueError, "1-3"):
            shortlist(self.snapshot, self.receipt, self.proposal,
                      self.plan_file, self.export, limit=4)

    def test_reject_provenance_drift(self):
        self.rows["processes"].clear()
        with self.assertRaisesRegex(ValueError, "provenance drift"):
            shortlist(self.snapshot, self.receipt, self.proposal,
                      self.plan_file, self.export)


if __name__ == "__main__":
    unittest.main()
