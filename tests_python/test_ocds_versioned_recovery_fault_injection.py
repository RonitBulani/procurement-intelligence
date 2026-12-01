"""Offline fault-injection tests: journal crash windows must never authorize retries.

No BigQuery client is created, and no publisher, warehouse, billing or report
mutation takes place. Each case operates on a new temporary event journal.
"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.ocds_versioned_load_journal import initialize, append, inspect
from scripts.inspect_ocds_versioned_cloud_jobs import _job_report
from scripts.prepare_ocds_analytical_rows import TABLES

GENERATION = "v_" + "a" * 24
SOURCE_SHA = "b" * 64
TARGETS = {t: "project.versions." + t + "__" + GENERATION for t in TABLES}
ROWS = {t: 1 for t in TABLES}
TABLE = TABLES[0]
JOB = "simulated-load-job-001"


class RecoveryFaultInjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Path(self.temp.name) / "journal"
        initialize(self.journal)

    def record(self, event, job_id=None, table=TABLE):
        return append(
            self.journal, generation=GENERATION,
            source_manifest_sha256=SOURCE_SHA,
            table_targets=TARGETS, expected_rows=ROWS,
            table=table, event=event, job_id=job_id)

    def check(self):
        return inspect(
            self.journal, generation=GENERATION,
            source_manifest_sha256=SOURCE_SHA,
            table_targets=TARGETS, expected_rows=ROWS)

    def test_crash_before_first_intent_has_no_journal_permission_to_retry(self):
        observed = self.check()
        self.assertEqual(observed["states"][TABLE], "NOT_STARTED")
        self.assertFalse(observed["automatic_retry_authorized"])

    def test_crash_after_start_intent_is_manual_review(self):
        self.record("START_INTENT")
        observed = self.check()
        self.assertEqual(observed["states"][TABLE], "STARTED_UNCERTAIN")
        self.assertTrue(observed["manual_review_required"])
        self.assertFalse(observed["automatic_retry_authorized"])
        with self.assertRaisesRegex(ValueError, "transition refused"):
            self.record("START_INTENT")

    def test_crash_after_job_submission_is_manual_review(self):
        self.record("START_INTENT")
        self.record("JOB_SUBMITTED", JOB)
        observed = self.check()
        self.assertEqual(observed["states"][TABLE], "SUBMITTED_UNCERTAIN")
        self.assertEqual(observed["job_ids"][TABLE], JOB)
        self.assertTrue(observed["manual_review_required"])
        self.assertFalse(observed["automatic_retry_authorized"])
        with self.assertRaisesRegex(ValueError, "transition refused"):
            self.record("START_INTENT")

    def test_post_metadata_verification_not_automatically_retried(self):
        self.record("START_INTENT")
        self.record("JOB_SUBMITTED", JOB)
        self.record("METADATA_VERIFIED", JOB)
        observed = self.check()
        self.assertEqual(observed["states"][TABLE], "METADATA_VERIFIED")
        self.assertFalse(observed["manual_review_required"])
        self.assertFalse(observed["automatic_retry_authorized"])
        with self.assertRaisesRegex(ValueError, "transition refused"):
            self.record("START_INTENT")

    def test_job_mismatch_refused(self):
        self.record("START_INTENT")
        self.record("JOB_SUBMITTED", JOB)
        with self.assertRaisesRegex(ValueError, "job ID mismatch"):
            self.record("METADATA_VERIFIED", "different-job-id")
        self.assertTrue(self.check()["manual_review_required"])

    def test_corrupt_journal_fails_closed(self):
        self.record("START_INTENT")
        first = next(self.journal.iterdir())
        first.write_bytes(b'{"corrupt":true}')
        with self.assertRaisesRegex(ValueError, "Invalid journal event"):
            self.check()

    def test_wrong_generation_fails_closed(self):
        self.record("START_INTENT")
        with self.assertRaisesRegex(ValueError, "lineage/destination/count drift"):
            inspect(self.journal, generation="v_" + "c" * 24,
                    source_manifest_sha256=SOURCE_SHA,
                    table_targets=TARGETS, expected_rows=ROWS)

    def test_completed_cloud_job_metadata_is_not_retry_authority(self):
        destination = TARGETS[TABLE]
        class StubClient:
            def get_job(self, job_id, *, project, location):
                return SimpleNamespace(
                    job_id=job_id, project=project, location=location,
                    job_type="load", state="DONE", error_result=None, errors=None,
                    output_rows=1,
                    destination=SimpleNamespace(
                        project="project", dataset_id="versions",
                        table_id=destination.split(".")[-1]))
        # _job_report validates against the project's pinned identity, so
        # use its exact project and region in the stub.
        from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION
        full_destination = PROJECT + ".versions." + destination.split(".")[-1]
        class ProperClient:
            def get_job(self, job_id, *, project, location):
                return SimpleNamespace(
                    job_id=job_id, project=project, location=location,
                    job_type="load", state="DONE", error_result=None, errors=None,
                    output_rows=1,
                    destination=SimpleNamespace(
                        project=PROJECT, dataset_id="versions",
                        table_id=destination.split(".")[-1]))
        observed = _job_report(ProperClient(), JOB, full_destination, 1)
        self.assertEqual(observed["status"], "JOB_COMPLETED_METADATA_MATCH")
        self.assertNotIn("retry_authorized", observed)

    def test_job_not_done_remains_uncertain(self):
        from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION
        destination = PROJECT + ".versions." + TABLE + "__" + GENERATION
        class PendingClient:
            def get_job(self, job_id, *, project, location):
                return SimpleNamespace(
                    job_id=job_id, project=PROJECT, location=LOCATION,
                    job_type="load", state="RUNNING", error_result=None,
                    errors=None, output_rows=None,
                    destination=SimpleNamespace(
                        project=PROJECT, dataset_id="versions",
                        table_id=destination.split(".")[-1]))
        report = _job_report(PendingClient(), JOB, destination, 1)
        self.assertEqual(report["status"], "JOB_NOT_DONE_UNCERTAIN")


if __name__ == "__main__":
    unittest.main()
