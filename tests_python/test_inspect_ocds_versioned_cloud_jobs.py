"""Offline mocked tests for cloud job metadata recovery inspection."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.inspect_ocds_versioned_cloud_jobs import inspect_cloud
from scripts.ocds_versioned_load_journal import initialize, append
from scripts.prepare_ocds_analytical_rows import TABLES

PROJECT = "ecommerce-growth-intelligence"


class FakeClient:
    project = PROJECT

    def __init__(self, plan, counts):
        self.plan = plan
        self.counts = counts
        self.jobs = {}
        self.lookups = []

    def get_table(self, reference):
        name = reference.split(".")[-1].split("__v_")[0]
        return SimpleNamespace(project=PROJECT,
                               dataset_id="procurement_ocds_incremental_versions",
                               table_id=reference.split(".")[-1],
                               table_type="TABLE", num_rows=self.counts[name],
                               streaming_buffer=None)

    def get_job(self, job_id, *, project, location):
        self.lookups.append((job_id, project, location))
        return self.jobs[job_id]


class RecoveryCloudTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.snapshot = self.root / "snapshot"
        self.journal = self.root / "journal"
        self.plan = {
            "generation": "v_" + "a" * 24,
            "source_manifest_sha256": "b" * 64,
            "proposed_dataset": PROJECT + ".procurement_ocds_incremental_versions",
            "table_targets": {
                name: PROJECT + ".procurement_ocds_incremental_versions."
                + name + "__v_" + "a" * 24 for name in TABLES
            }
        }
        self.rows = {t: [] for t in TABLES}
        self.rows["processes"] = [{"ocid": "one"}]
        self.counts = {t: len(self.rows[t]) for t in TABLES}
        self.client = FakeClient(self.plan, self.counts)
        for target, value in [
            ("scripts.inspect_ocds_versioned_cloud_jobs.plan_generation", self.plan),
            ("scripts.inspect_ocds_versioned_cloud_jobs.load_snapshot",
             ({}, self.rows, {})),
            ("scripts.inspect_ocds_versioned_cloud_jobs.inventory",
             {"missing_generation_tables": [], "existing_generation_tables": list(TABLES)}),
            ("scripts.inspect_ocds_versioned_cloud_jobs.actual_fields", []),
            ("scripts.inspect_ocds_versioned_cloud_jobs.expected_fields", []),
        ]:
            p = patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def event(self, kind, job_id=None):
        return append(self.journal, generation=self.plan["generation"],
                      source_manifest_sha256=self.plan["source_manifest_sha256"],
                      table_targets=self.plan["table_targets"],
                      expected_rows=self.counts, table="processes",
                      event=kind, job_id=job_id)

    def add_job(self, *, table="processes", job_id="job-1", job_type="load",
                job_state="DONE", output_rows=1, error_result=None):
        name = self.plan["table_targets"][table].split(".")
        self.client.jobs[job_id] = SimpleNamespace(
            job_id=job_id, project=PROJECT, location="europe-west2",
            job_type=job_type, state=job_state, output_rows=output_rows,
            error_result=error_result, errors=None,
            destination=SimpleNamespace(project=name[0], dataset_id=name[1], table_id=name[2]))

    def test_legacy_absent_journal_does_not_connect_to_cloud(self):
        result = inspect_cloud(self.snapshot, self.journal, check=True, client=self.client)
        self.assertEqual(result["status"], "LEGACY_JOURNAL_ABSENT")
        self.assertEqual(self.client.lookups, [])

    def test_offline_plan_has_no_cloud_access(self):
        initialize(self.journal)
        self.event("START_INTENT")
        result = inspect_cloud(self.snapshot, self.journal, client=self.client)
        self.assertEqual(result["status"], "VERSIONED_LOAD_CLOUD_RECOVERY_OFFLINE_PLAN")
        self.assertEqual(self.client.lookups, [])

    def test_completed_verified_job_still_requires_content_check(self):
        initialize(self.journal)
        self.event("START_INTENT")
        self.event("JOB_SUBMITTED", "job-1")
        self.event("METADATA_VERIFIED", "job-1")
        self.add_job()
        result = inspect_cloud(self.snapshot, self.journal, check=True, client=self.client)
        self.assertEqual(result["jobs"]["processes"]["status"], "JOB_COMPLETED_METADATA_MATCH")
        self.assertEqual(result["manual_review_tables"], [])
        self.assertIn("full-content", result["next_action"])
        self.assertFalse(result["automatic_retry_authorized"])

    def test_wrong_job_destination_fails_closed(self):
        initialize(self.journal)
        self.event("START_INTENT")
        self.event("JOB_SUBMITTED", "job-1")
        self.add_job()
        self.client.jobs["job-1"].destination.table_id = "another_table"
        with self.assertRaisesRegex(ValueError, "destination mismatch"):
            inspect_cloud(self.snapshot, self.journal, check=True, client=self.client)

    def test_running_job_stays_uncertain(self):
        initialize(self.journal)
        self.event("START_INTENT")
        self.event("JOB_SUBMITTED", "job-1")
        self.add_job(job_state="RUNNING")
        result = inspect_cloud(self.snapshot, self.journal, check=True, client=self.client)
        self.assertIn("processes", result["manual_review_tables"])
        self.assertEqual(result["jobs"]["processes"]["status"], "JOB_NOT_DONE_UNCERTAIN")

    def test_unrecorded_job_id_stays_uncertain(self):
        initialize(self.journal)
        self.event("START_INTENT")
        result = inspect_cloud(self.snapshot, self.journal, check=True, client=self.client)
        self.assertIn("processes", result["manual_review_tables"])
        self.assertEqual(self.client.lookups, [])

    def test_job_output_mismatch_requires_review(self):
        initialize(self.journal)
        self.event("START_INTENT")
        self.event("JOB_SUBMITTED", "job-1")
        self.add_job(output_rows=2)
        result = inspect_cloud(self.snapshot, self.journal, check=True, client=self.client)
        self.assertEqual(result["jobs"]["processes"]["status"],
                         "JOB_OUTPUT_COUNT_MISMATCH_MANUAL_REVIEW")

    def test_nonstarted_source_rows_require_review(self):
        initialize(self.journal)
        result = inspect_cloud(self.snapshot, self.journal, check=True, client=self.client)
        self.assertIn("processes", result["manual_review_tables"])


if __name__ == "__main__":
    unittest.main()
