"""Read-only real-merge audit checks with a synthetic database."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.audit_real_ocds_compilation import audit_real_compilation, ordering_problem
from scripts.smoke_test_ocds_compiler import controlled_releases
from tests_python.test_ocds_compiler_smoke import fake_artifact
from tests_python.test_process_preparation import setup_db


class StubMerger:
    def create_compiled_release(self, releases):
        return {
            "ocid": releases[0]["ocid"], "tag": ["compiled"],
            "tender": {"id": "t-1", "title": "Latest"},
            "awards": [{"id": "a-1", "status": "active"}],
        }


class RealCompilationAuditTests(unittest.TestCase):
    def test_read_only_repeated_compilation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "releases.sqlite"
            setup_db(db, controlled_releases())
            schema = fake_artifact(root)
            before = hashlib.sha256(db.read_bytes()).hexdigest()
            with patch("scripts.audit_real_ocds_compilation.version", return_value="0.8.0"):
                report = audit_real_compilation(db, schema, StubMerger)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["processes_compiled_run_1"], 1)
            self.assertEqual(report["processes_compiled_run_2"], 1)
            self.assertEqual(report["releases_ready"], 3)
            self.assertEqual(report["compiled_sha256_run_1"], report["compiled_sha256_run_2"])
            self.assertEqual(before, hashlib.sha256(db.read_bytes()).hexdigest())
            self.assertEqual(sorted(p.name for p in root.iterdir()),
                             ["manifest.json", "release-schema.json", "releases.sqlite"])

    def test_failure_does_not_mark_pass(self):
        class BrokenMerger:
            def create_compiled_release(self, releases):
                raise ValueError("Invalid release from publisher")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "releases.sqlite"
            setup_db(db, controlled_releases())
            schema = fake_artifact(root)
            with patch("scripts.audit_real_ocds_compilation.version", return_value="0.8.0"):
                report = audit_real_compilation(db, schema, BrokenMerger)
            self.assertEqual(report["status"], "REVIEW_REQUIRED")
            self.assertEqual(report["compilation_errors"], 2)
            self.assertEqual(report["processes_compiled_run_1"], 0)

    def test_nonchronological_offsets_are_blocked(self):
        releases = [
            {"date": "2026-11-01T11:30:00Z"},
            {"date": "2026-11-01T12:00:00+02:00"},
        ]
        self.assertIn("Lexical", ordering_problem(releases))

    def test_duplicate_compiled_ids_are_flagged(self):
        from scripts.audit_real_ocds_compilation import check_compiled_process
        payload = {"ocid": "a", "tag": ["compiled"],
                   "awards": [{"id": "x"}, {"id": "x"}]}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            check_compiled_process(payload, "a")


if __name__ == "__main__":
    unittest.main()
