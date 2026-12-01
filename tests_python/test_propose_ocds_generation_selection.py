"""Offline verified-generation selection proposal regression tests."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.propose_ocds_generation_selection import make_proposal


class SelectionProposalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.new = self.root / "new"
        self.previous = self.root / "previous"
        self.new_receipt = self.root / "receipt-new"
        self.previous_receipt = self.root / "receipt-old"
        self.output = self.root / "selection"
        self.new_hash = "b" * 64
        self.previous_hash = "a" * 64
        self.plans = {
            self.new: {
                "generation": "v_" + "b" * 24,
                "source_manifest_sha256": self.new_hash,
                "proposed_dataset": "project.incremental_versions",
                "table_targets": {"processes": "project.incremental_versions.processes__v_b"},
            },
            self.previous: {
                "generation": "v_" + "a" * 24,
                "source_manifest_sha256": self.previous_hash,
                "proposed_dataset": "project.incremental_versions",
                "table_targets": {"processes": "project.incremental_versions.processes__v_a"},
            },
        }
        self.manifests = {
            self.new: {"parent_manifest_sha256": self.previous_hash,
                       "process_count": 2, "table_row_counts": {"processes": 2}},
            self.previous: {"parent_manifest_sha256": None,
                            "process_count": 1, "table_row_counts": {"processes": 1}},
        }
        self.receipts = {
            self.new_receipt: ({"readback_job_id": "job-2",
                                "verified_at_utc": "2026-12-01T02:00:00Z"}, "r" * 64),
            self.previous_receipt: ({"readback_job_id": "job-1",
                                     "verified_at_utc": "2026-12-01T01:00:00Z"}, "q" * 64),
        }
        patches = [
            patch("scripts.propose_ocds_generation_selection.plan_generation",
                  side_effect=lambda p: self.plans[p]),
            patch("scripts.propose_ocds_generation_selection.load_snapshot",
                  side_effect=lambda p: (self.manifests[p], {}, {})),
            patch("scripts.propose_ocds_generation_selection.validate_receipt",
                  side_effect=lambda folder, snapshot: self.receipts[folder]),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_root_selection_without_predecessor(self):
        result = make_proposal(self.previous, self.previous_receipt, self.output)
        self.assertEqual(result["status"], "OFFLINE_GENERATION_SELECTION_DRY_RUN")
        self.assertFalse(self.output.exists())
        self.assertFalse(result["live_selection_changed"])

    def test_advance_exact_parent_save_local_only(self):
        result = make_proposal(self.new, self.new_receipt, self.output,
                               previous_snapshot=self.previous,
                               previous_receipt_dir=self.previous_receipt, execute=True)
        self.assertEqual(result["status"], "OFFLINE_GENERATION_SELECTION_PROPOSAL_SAVED")
        self.assertTrue((self.output / "proposal.json").is_file())
        self.assertEqual(result["previous_generation"], "v_" + "a" * 24)
        self.assertFalse(result["reporting_publication_authorized"])

    def test_refuse_missing_previous(self):
        with self.assertRaisesRegex(ValueError, "together"):
            make_proposal(self.new, self.new_receipt, self.output,
                          previous_snapshot=self.previous)

    def test_refuse_skipped_parent(self):
        self.manifests[self.new]["parent_manifest_sha256"] = "c" * 64
        with self.assertRaisesRegex(ValueError, "exactly one"):
            make_proposal(self.new, self.new_receipt, self.output,
                          previous_snapshot=self.previous,
                          previous_receipt_dir=self.previous_receipt)

    def test_refuse_rootless_initial_selection(self):
        with self.assertRaisesRegex(ValueError, "non-root"):
            make_proposal(self.new, self.new_receipt, self.output)

    def test_refuse_decreased_process_count(self):
        self.manifests[self.new]["process_count"] = 0
        with self.assertRaisesRegex(ValueError, "decline"):
            make_proposal(self.new, self.new_receipt, self.output,
                          previous_snapshot=self.previous,
                          previous_receipt_dir=self.previous_receipt)

    def test_refuse_older_new_evidence(self):
        self.receipts[self.new_receipt][0]["verified_at_utc"] = "2026-11-01T02:00:00Z"
        with self.assertRaisesRegex(ValueError, "older"):
            make_proposal(self.new, self.new_receipt, self.output,
                          previous_snapshot=self.previous,
                          previous_receipt_dir=self.previous_receipt)

    def test_refuse_existing_proposal(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "overwrite"):
            make_proposal(self.previous, self.previous_receipt, self.output,
                          execute=True)


if __name__ == "__main__":
    unittest.main()
