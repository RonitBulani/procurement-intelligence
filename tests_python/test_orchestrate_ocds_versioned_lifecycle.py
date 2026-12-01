"""Unit tests for the unified, no-write versioned lifecycle controller."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.orchestrate_ocds_versioned_lifecycle import run
from scripts.prepare_ocds_analytical_rows import TABLES


class LifecycleControllerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.snapshot = self.root / "snapshot"
        self.receipt = self.root / "receipt"
        self.proposal = self.root / "proposal"
        self.journal = self.root / "journal"
        self.plan = {
            "generation": "v_" + "a" * 24,
            "source_manifest_sha256": "f" * 64,
            "proposed_dataset": "project.procurement_ocds_incremental_versions",
            "table_targets": {name: "project.procurement_ocds_incremental_versions."
                              + name + "__v_" + "a" * 24 for name in TABLES},
        }
        self.rows = {name: [] for name in TABLES}
        self.rows["processes"] = [{"ocid": "one"}]
        self.checkpoints = [{"stage": "local_snapshot", "status": "VALIDATED"},
                            {"stage": "historical_cloud_verification_receipt", "status": "VALIDATED"},
                            {"stage": "offline_selection_proposal", "status": "VALIDATED"}]
        self.parts = [
            patch("scripts.orchestrate_ocds_versioned_lifecycle.plan_generation",
                  return_value=self.plan),
            patch("scripts.orchestrate_ocds_versioned_lifecycle.load_snapshot",
                  return_value=({}, self.rows, {})),
            patch("scripts.orchestrate_ocds_versioned_lifecycle.audit_local",
                  return_value={"checkpoints": self.checkpoints,
                                "next_action": "Review publication"}),
        ]
        for part in self.parts:
            part.start()
            self.addCleanup(part.stop)

    def execute(self, **kwargs):
        return run(self.snapshot, self.receipt, self.proposal, self.journal, **kwargs)

    def test_offline_complete_never_connects_to_cloud(self):
        with patch("scripts.orchestrate_ocds_versioned_lifecycle.verify_content",
                   side_effect=AssertionError("cloud accessed")):
            result = self.execute()
        self.assertEqual(result["status"], "OCDS_VERSIONED_LIFECYCLE_OFFLINE_AUDIT")
        self.assertFalse(result["cloud_changes"])

    def test_readonly_check_verifies_current_content(self):
        checked = {"status": "VERSIONED_GENERATION_FULL_CONTENT_VERIFIED",
                   "readback_job_id": "query-1", "total_rows": 1}
        with patch("scripts.orchestrate_ocds_versioned_lifecycle.verify_content",
                   return_value=checked) as verifier:
            result = self.execute(check=True)
        verifier.assert_called_once()
        self.assertEqual(result["status"], "OCDS_VERSIONED_LIFECYCLE_READ_ONLY_READY_FOR_REVIEW")
        self.assertFalse(result["live_selection_changed"])

    def test_incomplete_without_journal_fails_closed(self):
        self.checkpoints.pop()
        result = self.execute(check=True)
        self.assertEqual(result["status"], "OCDS_VERSIONED_LIFECYCLE_INCOMPLETE")

    def test_incomplete_journal_inspects_cloud_readonly(self):
        self.checkpoints.pop()
        self.journal.mkdir()
        state = {"states": {name: "NOT_STARTED" for name in TABLES},
                 "manual_review_required": False}
        with patch("scripts.orchestrate_ocds_versioned_lifecycle.inspect_local_journal",
                   return_value=state), patch(
                   "scripts.orchestrate_ocds_versioned_lifecycle.inspect_cloud",
                   return_value={"next_action": "Review incomplete jobs"}) as inspector:
            result = self.execute(check=True)
        self.assertEqual(result["status"], "OCDS_VERSIONED_LIFECYCLE_RECOVERY_METADATA_CHECKED")
        inspector.assert_called_once()

    def test_uncertain_journal_requires_manual_recovery(self):
        self.journal.mkdir()
        state = {"states": {name: "STARTED_UNCERTAIN" for name in TABLES},
                 "manual_review_required": True}
        with patch("scripts.orchestrate_ocds_versioned_lifecycle.inspect_local_journal",
                   return_value=state), patch(
                   "scripts.orchestrate_ocds_versioned_lifecycle.verify_content",
                   side_effect=AssertionError("should not reverify")):
            result = self.execute()
        self.assertEqual(result["status"], "OCDS_VERSIONED_LIFECYCLE_MANUAL_RECOVERY_REQUIRED")

    def test_uncertain_check_inspects_metadata_but_cannot_retry(self):
        self.journal.mkdir()
        state = {"states": {name: "STARTED_UNCERTAIN" for name in TABLES},
                 "manual_review_required": True}
        with patch("scripts.orchestrate_ocds_versioned_lifecycle.inspect_local_journal",
                   return_value=state), patch(
                   "scripts.orchestrate_ocds_versioned_lifecycle.inspect_cloud",
                   return_value={"manual_review_tables": ["processes"]}):
            result = self.execute(check=True)
        self.assertEqual(result["status"], "OCDS_VERSIONED_LIFECYCLE_MANUAL_RECOVERY_REQUIRED")
        self.assertFalse(result["automatic_retry_authorized"])

    def test_large_snapshot_halts_before_cloud_query(self):
        self.rows["processes"] = [{"ocid": str(i)} for i in range(101)]
        with patch("scripts.orchestrate_ocds_versioned_lifecycle.verify_content",
                   side_effect=AssertionError("unexpected cloud query")):
            result = self.execute(check=True)
        self.assertEqual(result["status"], "OCDS_VERSIONED_LIFECYCLE_SCALABLE_VERIFIER_REQUIRED")


if __name__ == "__main__":
    unittest.main()
