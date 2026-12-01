"""Offline recovery journal tests, including uncertain job outcomes."""
import tempfile
import unittest
from pathlib import Path

from scripts.ocds_versioned_load_journal import initialize, append, inspect
from scripts.prepare_ocds_analytical_rows import TABLES


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.journal = Path(tmp.name) / "events"
        self.generation = "v_" + "a" * 24
        self.hash = "f" * 64
        self.targets = {t: "project.versions." + t + "__" + self.generation for t in TABLES}
        self.counts = {t: (1 if t == "processes" else 0) for t in TABLES}
        initialize(self.journal)

    def audit(self):
        return inspect(self.journal, generation=self.generation,
                       source_manifest_sha256=self.hash,
                       table_targets=self.targets, expected_rows=self.counts)

    def event(self, event, job_id=None):
        return append(self.journal, generation=self.generation,
                      source_manifest_sha256=self.hash, table_targets=self.targets,
                      expected_rows=self.counts, table="processes", event=event,
                      job_id=job_id)

    def test_initial_states(self):
        state = self.audit()
        self.assertEqual(state["states"]["processes"], "NOT_STARTED")
        self.assertEqual(state["states"]["lots"], "EMPTY_NO_JOB")
        self.assertFalse(state["manual_review_required"])

    def test_successful_job_transitions(self):
        self.event("START_INTENT")
        self.event("JOB_SUBMITTED", "job-1")
        self.event("METADATA_VERIFIED", "job-1")
        state = self.audit()
        self.assertEqual(state["states"]["processes"], "METADATA_VERIFIED")
        self.assertEqual(state["job_ids"]["processes"], "job-1")
        self.assertFalse(state["manual_review_required"])

    def test_start_intent_blocks_retry(self):
        self.event("START_INTENT")
        self.assertTrue(self.audit()["manual_review_required"])
        with self.assertRaisesRegex(ValueError, "transition refused"):
            self.event("START_INTENT")

    def test_submitted_requires_review(self):
        self.event("START_INTENT")
        self.event("JOB_SUBMITTED", "job-1")
        self.assertEqual(self.audit()["states"]["processes"], "SUBMITTED_UNCERTAIN")
        self.assertTrue(self.audit()["manual_review_required"])

    def test_mismatched_job_id_rejected(self):
        self.event("START_INTENT")
        self.event("JOB_SUBMITTED", "job-1")
        with self.assertRaisesRegex(ValueError, "job ID mismatch"):
            self.event("METADATA_VERIFIED", "job-other")

    def test_tampered_journal_fails_closed(self):
        self.event("START_INTENT")
        path = next(self.journal.iterdir())
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "Invalid journal event"):
            self.audit()

    def test_lineage_mismatch_rejected(self):
        self.event("START_INTENT")
        with self.assertRaisesRegex(ValueError, "lineage"):
            inspect(self.journal, generation=self.generation,
                    source_manifest_sha256="0" * 64,
                    table_targets=self.targets, expected_rows=self.counts)

    def test_duplicate_directory_creation_rejected(self):
        with self.assertRaises(FileExistsError):
            initialize(self.journal)


if __name__ == "__main__":
    unittest.main()
