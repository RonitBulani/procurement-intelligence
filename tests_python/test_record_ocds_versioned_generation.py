"""Offline tests of a durable point-in-time verification receipt."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.record_ocds_versioned_generation import create_receipt, validate_receipt
from scripts.prepare_ocds_analytical_rows import TABLES


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.snapshot = self.root / "snapshot"
        self.snapshot.mkdir()
        self.output = self.root / "evidence"
        self.plan = {
            "generation": "v_" + "a" * 24,
            "source_manifest_sha256": "f" * 64,
            "proposed_dataset": "test-project.procurement_ocds_incremental_versions",
            "table_targets": {
                t: "test-project.procurement_ocds_incremental_versions." + t + "__v_" + "a" * 24
                for t in TABLES
            },
        }
        self.rows = {t: [] for t in TABLES}
        self.rows["processes"] = [{"ocid": "one"}]
        self.manifest = {
            "parent_manifest_sha256": None,
            "table_row_counts": {t: len(self.rows[t]) for t in TABLES},
        }
        self.report = {
            "status": "VERSIONED_GENERATION_FULL_CONTENT_VERIFIED",
            "generation": self.plan["generation"],
            "source_manifest_sha256": self.plan["source_manifest_sha256"],
            "target": self.plan["proposed_dataset"],
            "expected_rows": self.manifest["table_row_counts"],
            "total_rows": 1,
            "readback_job_id": "job-readback",
            "tables": {
                t: {"rows": len(self.rows[t]), "exact_content_match": True}
                for t in TABLES
            },
            "cloud_changes": False,
            "reporting_publication_authorized": False,
        }
        for target, result in [
            ("scripts.record_ocds_versioned_generation.plan_generation", self.plan),
            ("scripts.record_ocds_versioned_generation.load_snapshot",
             (self.manifest, self.rows, {})),
        ]:
            p = patch(target, return_value=result)
            p.start()
            self.addCleanup(p.stop)

    def test_offline_creates_no_files_or_queries(self):
        def no_verify(*args, **kwargs):
            self.fail("verifier called during offline planning")
        result = create_receipt(self.snapshot, self.output, verifier=no_verify)
        self.assertEqual(result["status"], "VERSIONED_GENERATION_RECEIPT_OFFLINE_PLAN")
        self.assertFalse(self.output.exists())

    def test_fresh_readback_creates_immutable_receipt(self):
        calls = []
        def verify(snapshot, check=False):
            calls.append((snapshot, check))
            return self.report
        result = create_receipt(self.snapshot, self.output, execute=True, verifier=verify)
        self.assertEqual(calls, [(self.snapshot, True)])
        self.assertEqual(result["status"], "VERSIONED_GENERATION_RECEIPT_SAVED")
        stored, fingerprint = validate_receipt(self.output, self.snapshot)
        self.assertEqual(result["receipt_sha256"], fingerprint)
        self.assertEqual(stored["readback_job_id"], "job-readback")
        self.assertFalse(stored["cloud_changes"])

    def test_existing_receipt_cannot_be_overwritten(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "exists"):
            create_receipt(self.snapshot, self.output, execute=True,
                           verifier=lambda *args, **kwargs: self.fail("called"))

    def test_mismatch_blocks_creation(self):
        bad = dict(self.report, total_rows=2)
        with self.assertRaisesRegex(ValueError, "does not match"):
            create_receipt(self.snapshot, self.output, execute=True,
                           verifier=lambda *args, **kwargs: bad)
        self.assertFalse(self.output.exists())

    def test_tampering_invalidates_receipt(self):
        create_receipt(self.snapshot, self.output, execute=True,
                       verifier=lambda *args, **kwargs: self.report)
        file = self.output / "receipt.json"
        data = json.loads(file.read_bytes())
        data["table_comparisons"]["processes"]["exact_content_match"] = False
        file.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "match invalid"):
            validate_receipt(self.output, self.snapshot)

    def test_false_positive_table_match_blocks_creation(self):
        bad = dict(self.report, tables={
            **self.report["tables"],
            "processes": {"rows": 1, "exact_content_match": False},
        })
        with self.assertRaisesRegex(ValueError, "table mismatch"):
            create_receipt(self.snapshot, self.output, execute=True,
                           verifier=lambda *args, **kwargs: bad)


if __name__ == "__main__":
    unittest.main()
