"""Tests for immutable local exports of audited, observed OCDS histories."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.export_observed_ocds_processes import export_observed
from scripts.smoke_test_ocds_compiler import controlled_releases
from tests_python.test_ocds_compiler_smoke import fake_artifact
from tests_python.test_process_preparation import setup_db
from tests_python.test_real_compilation_audit import StubMerger


class ObservedExportTests(unittest.TestCase):
    def inputs(self, root):
        db = root / "source.sqlite"
        schema = fake_artifact(root)
        setup_db(db, controlled_releases())
        return db, schema

    def export(self, db, schema, target, execute=False, factory=StubMerger):
        with patch("scripts.audit_real_ocds_compilation.version", return_value="0.8.0"):
            return export_observed(db, schema, target, execute=execute,
                                   compiler_factory=factory)

    def test_dry_run_no_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db, schema = self.inputs(root)
            target = root / "observed"
            before = hashlib.sha256(db.read_bytes()).hexdigest()
            report = self.export(db, schema, target)
            self.assertEqual(report["status"], "AUDITED_OBSERVED_HISTORY_EXPORT")
            self.assertFalse(report["saved"])
            self.assertFalse(target.exists())
            self.assertEqual(before, hashlib.sha256(db.read_bytes()).hexdigest())

    def test_execute_hashes_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db, schema = self.inputs(root)
            target = root / "new-parent" / "observed"
            report = self.export(db, schema, target, execute=True)
            self.assertTrue(report["saved"])
            self.assertEqual(sorted(p.name for p in target.iterdir()),
                             ["audit.json", "compiled-processes.json",
                              "manifest.json", "prepared-processes.json"])
            manifest = json.loads((target / "manifest.json").read_text())
            self.assertEqual(report["compiled_sha256"], manifest["compiled_sha256"])
            for name, digest in manifest["file_sha256"].items():
                self.assertEqual(hashlib.sha256((target / name).read_bytes()).hexdigest(),
                                 digest)
            with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
                self.export(db, schema, target, execute=True)

    def test_compilation_failure_prevents_new_directory(self):
        class FailingCompiler:
            def create_compiled_release(self, releases):
                raise ValueError("Invalid publisher input")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db, schema = self.inputs(root)
            target = root / "results"
            with self.assertRaisesRegex(ValueError, "audit did not pass"):
                self.export(db, schema, target, execute=True,
                            factory=FailingCompiler)
            self.assertFalse(target.exists())

    def test_repeatable_fingerprints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db, schema = self.inputs(root)
            a = self.export(db, schema, root / "unused-a")
            b = self.export(db, schema, root / "unused-b")
            self.assertEqual(a["compiled_sha256"], b["compiled_sha256"])
            self.assertEqual(a["prepared_sha256"], b["prepared_sha256"])


if __name__ == "__main__":
    unittest.main()
