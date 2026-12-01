"""Tests for read-only versioned upload journal review."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.inspect_ocds_versioned_load_journal import run
from scripts.ocds_versioned_load_journal import initialize, append
from scripts.prepare_ocds_analytical_rows import TABLES


class InspectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.journal = self.root / "journal"
        self.snapshot = self.root / "snapshot"
        self.plan = {
            "generation": "v_" + "a" * 24,
            "source_manifest_sha256": "b" * 64,
            "proposed_dataset": "project.versions",
            "table_targets": {t: "project.versions." + t + "__v_" + "a" * 24
                              for t in TABLES},
        }
        self.rows = {t: [] for t in TABLES}
        self.rows["processes"] = [{"ocid": "sample"}]
        for target, value in [
            ("scripts.inspect_ocds_versioned_load_journal.plan_generation", self.plan),
            ("scripts.inspect_ocds_versioned_load_journal.load_snapshot",
             ({}, self.rows, {})),
        ]:
            p = patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def test_legacy_pilot_missing_journal_does_not_trigger_retry(self):
        result = run(self.snapshot, self.journal)
        self.assertEqual(result["journal_status"], "LEGACY_JOURNAL_ABSENT")
        self.assertFalse(result["automatic_retry_authorized"])

    def test_start_intent_requires_manual_inspection(self):
        initialize(self.journal)
        append(self.journal, generation=self.plan["generation"],
               source_manifest_sha256=self.plan["source_manifest_sha256"],
               table_targets=self.plan["table_targets"],
               expected_rows={t: len(self.rows[t]) for t in TABLES},
               table="processes", event="START_INTENT")
        result = run(self.snapshot, self.journal)
        self.assertTrue(result["manual_review_required"])
        self.assertIn("never automatically retry", result["next_action"])

    def test_all_metadata_verified_is_not_content_proof(self):
        initialize(self.journal)
        values = dict(generation=self.plan["generation"],
                      source_manifest_sha256=self.plan["source_manifest_sha256"],
                      table_targets=self.plan["table_targets"],
                      expected_rows={t: len(self.rows[t]) for t in TABLES},
                      table="processes")
        append(self.journal, **values, event="START_INTENT")
        append(self.journal, **values, event="JOB_SUBMITTED", job_id="job-1")
        append(self.journal, **values, event="METADATA_VERIFIED", job_id="job-1")
        result = run(self.snapshot, self.journal)
        self.assertFalse(result["manual_review_required"])
        self.assertIn("full-content verification", result["next_action"])


if __name__ == "__main__":
    unittest.main()
