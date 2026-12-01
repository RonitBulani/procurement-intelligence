"""Tests for offline incremental cycle planning, no-op and lineage safety."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.orchestrate_ocds_incremental_cycle import plan_cycle


class CycleTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.base = self.root / "base"
        self.candidate = self.root / "candidate"
        self.output = self.root / "next"
        self.receipt = self.root / "receipt"
        self.proposal = self.root / "proposal"
        self.base_hash = "a" * 64
        self.candidate_hash = "b" * 64
        self.manifest = {
            "ocid_sources": {"ocds-test": self.candidate_hash},
            "process_count": 1,
        }
        self.audit = {
            "generation": "v_" + "a" * 24,
            "checkpoints": [
                {"status": "VALIDATED"} for _ in range(3)
            ],
        }
        self.saved = {
            "status": "LOCAL_OCDS_SNAPSHOT_SAVED",
            "parent_manifest_sha256": self.base_hash,
            "changed_ocids": ["ocds-test"],
            "unchanged_ocids": [],
            "table_row_counts": {"processes": 1},
        }
        self.dry = {**self.saved, "status": "LOCAL_OCDS_SNAPSHOT_DRY_RUN"}
        for target, result in (
            ("scripts.orchestrate_ocds_incremental_cycle.load_snapshot",
             (self.manifest, {}, {})),
            ("scripts.orchestrate_ocds_incremental_cycle.audit_checkpoints", self.audit),
            ("scripts.orchestrate_ocds_incremental_cycle.load_candidate",
             ({"ocid": "ocds-test"}, {}, {})),
            ("scripts.orchestrate_ocds_incremental_cycle.reconcile", self.dry),
        ):
            p = patch(target, return_value=result)
            p.start()
            self.addCleanup(p.stop)
        self.hash_patch = patch("scripts.orchestrate_ocds_incremental_cycle.sha",
                                side_effect=lambda raw: self.base_hash
                                if raw == b"base" else self.candidate_hash)
        self.hash_patch.start()
        self.addCleanup(self.hash_patch.stop)
        self.read_patch = patch("pathlib.Path.read_bytes", autospec=True,
                                side_effect=lambda p: b"base" if p == self.base / "manifest.json"
                                else b"candidate")
        self.read_patch.start()
        self.addCleanup(self.read_patch.stop)

    def execute(self, **options):
        return plan_cycle(self.base, [self.candidate], self.output,
                          receipt_dir=self.receipt, proposal_dir=self.proposal,
                          **options)

    def test_existing_source_is_no_change(self):
        state = self.execute()
        self.assertEqual(state["status"], "OCDS_INCREMENTAL_CYCLE_NO_CHANGE")
        self.assertFalse(state["new_generation_required"])
        self.assertFalse(state["cloud_changes"])

    def test_no_change_execute_never_writes(self):
        result = self.execute(execute_local_only=True)
        self.assertEqual(result["status"], "OCDS_INCREMENTAL_CYCLE_NO_CHANGE")
        self.assertFalse(self.output.exists())

    def test_changed_candidate_dry_run(self):
        self.manifest["ocid_sources"]["ocds-test"] = "old"
        result = self.execute()
        self.assertEqual(result["status"], "OCDS_INCREMENTAL_CYCLE_OFFLINE_PLAN")
        self.assertEqual(result["changed_ocids"], ["ocds-test"])
        self.assertTrue(result["new_generation_required"])

    def test_changed_candidate_can_save_local_snapshot(self):
        self.manifest["ocid_sources"]["ocds-test"] = "old"
        with patch("scripts.orchestrate_ocds_incremental_cycle.reconcile",
                   return_value=self.saved):
            result = self.execute(execute_local_only=True)
        self.assertEqual(result["status"], "OCDS_INCREMENTAL_CYCLE_LOCAL_SNAPSHOT_SAVED")
        self.assertFalse(result["cloud_changes"])

    def test_incomplete_base_evidence_blocks(self):
        self.audit["checkpoints"].pop()
        with self.assertRaisesRegex(ValueError, "lacks complete"):
            self.execute()

    def test_duplicate_ocid_candidates_block(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            plan_cycle(self.base, [self.candidate, self.candidate], self.output,
                       receipt_dir=self.receipt, proposal_dir=self.proposal)

    def test_existing_output_blocks(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "overwrite"):
            self.execute()

    def test_wrong_parent_in_dry_reconciliation_blocks(self):
        self.manifest["ocid_sources"]["ocds-test"] = "old"
        with patch("scripts.orchestrate_ocds_incremental_cycle.reconcile",
                   return_value={**self.dry, "parent_manifest_sha256": "wrong"}):
            with self.assertRaisesRegex(ValueError, "differs"):
                self.execute()


if __name__ == "__main__":
    unittest.main()
