"""Offline publication eligibility review never switches a live consumer."""
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.review_ocds_generation_publication import review


class ReviewTests(unittest.TestCase):
    def test_readonly_eligibility_review(self):
        plan = {
            "generation": "v_" + "a" * 24,
            "source_manifest_sha256": "f" * 64,
            "proposed_dataset": "project.procurement_ocds_incremental_versions",
            "table_targets": {"processes": "project.dataset.processes"},
        }
        verified = {
            "readback_job_id": "readback-1",
            "verified_at_utc": "2026-12-01T01:00:00Z",
        }
        with patch("scripts.review_ocds_generation_publication.plan_generation",
                   return_value=plan), \
             patch("scripts.review_ocds_generation_publication.load_snapshot",
                   return_value=({"process_count": 1, "table_row_counts": {"processes": 1}}, {}, {})), \
             patch("scripts.review_ocds_generation_publication.validate_receipt",
                   return_value=(verified, "abc")):
            result = review(Path("snapshot"), Path("receipt"))
        self.assertEqual(result["status"], "VERSIONED_GENERATION_ELIGIBILITY_OFFLINE_REVIEW")
        self.assertFalse(result["live_selection_changed"])
        self.assertFalse(result["cloud_changes"])
        self.assertFalse(result["reporting_publication_authorized"])
        self.assertEqual(result["historical_readback_job_id"], "readback-1")

    def test_invalid_receipt_fails_closed(self):
        with patch("scripts.review_ocds_generation_publication.plan_generation",
                   return_value={"generation": "gen"}), \
             patch("scripts.review_ocds_generation_publication.load_snapshot",
                   return_value=({}, {}, {})), \
             patch("scripts.review_ocds_generation_publication.validate_receipt",
                   side_effect=ValueError("invalid receipt")):
            with self.assertRaisesRegex(ValueError, "invalid receipt"):
                review(Path("snapshot"), Path("receipt"))


if __name__ == "__main__":
    unittest.main()
