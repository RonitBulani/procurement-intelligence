"""Test no-write generation checkpoint audit and refusal of stale evidence."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.audit_ocds_generation_checkpoints import audit
from scripts.propose_ocds_generation_selection import FORMAT
from scripts.prepare_ocds_analytical_rows import TABLES


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.snapshot = self.root / "snapshot"
        self.receipt = self.root / "receipt"
        self.proposal = self.root / "proposal"
        self.proposal.mkdir()
        self.manifest = {"process_count": 1, "parent_manifest_sha256": None,
                         "table_row_counts": {"processes": 1}}
        self.rows = {t: [] for t in TABLES}
        self.rows["processes"] = [{"ocid": "one"}]
        self.plan = {"generation": "v_" + "a" * 24,
                     "source_manifest_sha256": "a" * 64,
                     "proposed_dataset": "project.versions",
                     "table_targets": {"processes": "project.versions.processes__v_a"}}
        self.receipt_data = {"readback_job_id": "job", "verified_at_utc": "2026-12-01T00:00:00Z"}
        self.receipt_hash = "b" * 64
        self.proposed = {
            "format": FORMAT, "status": "OFFLINE_GENERATION_SELECTION_PROPOSAL",
            "generation": self.plan["generation"],
            "snapshot_manifest_sha256": self.plan["source_manifest_sha256"],
            "verification_receipt_sha256": self.receipt_hash,
            "verification_job_id": "job",
            "verified_at_utc": self.receipt_data["verified_at_utc"],
            "parent_manifest_sha256": None, "target_dataset": "project.versions",
            "table_targets": self.plan["table_targets"],
            "process_count": 1, "table_row_counts": self.manifest["table_row_counts"],
            "cloud_changes": False, "live_selection_changed": False,
            "reporting_publication_authorized": False,
            "previous_generation": None, "previous_snapshot_manifest_sha256": None,
            "previous_receipt_sha256": None,
        }
        for target, result in (
            ("scripts.audit_ocds_generation_checkpoints.plan_generation", self.plan),
            ("scripts.audit_ocds_generation_checkpoints.load_snapshot",
             (self.manifest, self.rows, {})),
            ("scripts.audit_ocds_generation_checkpoints.validate_receipt",
             (self.receipt_data, self.receipt_hash)),
        ):
            p = patch(target, return_value=result)
            p.start()
            self.addCleanup(p.stop)

    def test_stops_at_missing_receipt(self):
        state = audit(self.snapshot, self.receipt, self.proposal)
        self.assertEqual(state["checkpoints"][-1]["status"], "MISSING")
        self.assertFalse(state["cloud_changes"])

    def test_stops_at_missing_proposal(self):
        self.receipt.mkdir()
        (self.receipt / "receipt.json").write_text("{}")
        state = audit(self.snapshot, self.receipt, self.proposal)
        self.assertEqual(state["checkpoints"][-1]["stage"], "offline_selection_proposal")
        self.assertEqual(state["checkpoints"][-1]["status"], "MISSING")

    def test_validated_all_local_checkpoints(self):
        self.receipt.mkdir()
        (self.receipt / "receipt.json").write_text("{}")
        (self.proposal / "proposal.json").write_text(json.dumps(self.proposed))
        state = audit(self.snapshot, self.receipt, self.proposal)
        self.assertEqual([item["status"] for item in state["checkpoints"]],
                         ["VALIDATED"] * 3)
        self.assertTrue(state["historical_generation_proven"])
        self.assertFalse(state["currently_live_or_published"])

    def test_rejects_tampered_receipt_reference(self):
        self.receipt.mkdir()
        (self.receipt / "receipt.json").write_text("{}")
        self.proposed["verification_receipt_sha256"] = "c" * 64
        (self.proposal / "proposal.json").write_text(json.dumps(self.proposed))
        with self.assertRaisesRegex(ValueError, "lineage or scope drift"):
            audit(self.snapshot, self.receipt, self.proposal)

    def test_rejects_claimed_live_publication(self):
        self.receipt.mkdir()
        (self.receipt / "receipt.json").write_text("{}")
        self.proposed["live_selection_changed"] = True
        (self.proposal / "proposal.json").write_text(json.dumps(self.proposed))
        with self.assertRaisesRegex(ValueError, "lineage or scope drift"):
            audit(self.snapshot, self.receipt, self.proposal)

    def test_rejects_root_with_invented_predecessor(self):
        self.receipt.mkdir()
        (self.receipt / "receipt.json").write_text("{}")
        self.proposed["previous_generation"] = "other"
        (self.proposal / "proposal.json").write_text(json.dumps(self.proposed))
        with self.assertRaisesRegex(ValueError, "falsely claims predecessor"):
            audit(self.snapshot, self.receipt, self.proposal)


if __name__ == "__main__":
    unittest.main()
