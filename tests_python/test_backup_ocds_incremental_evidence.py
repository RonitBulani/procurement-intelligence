"""Tests for local-only checksum evidence backup and isolated restoration."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.backup_ocds_incremental_evidence import (
    SOURCE_DIRS, backup, restore, verify,
)


class EvidenceBackupTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        self.source = self.root / "source"
        self.source.mkdir()
        for i, name in enumerate(SOURCE_DIRS):
            directory = self.source / name
            directory.mkdir(parents=True)
            (directory / ("sample-%02d.txt" % i)).write_text(
                "test evidence %02d" % i, encoding="utf-8")
        self.package = self.root / "package"
        self.restore_dir = self.root / "restored"

    def test_dry_run_no_changes(self):
        plan = backup(self.source, self.package)
        self.assertEqual(plan["status"], "OCDS_EVIDENCE_BACKUP_OFFLINE_PLAN")
        self.assertEqual(plan["file_count"], 10)
        self.assertFalse(self.package.exists())

    def test_copy_verifies_and_restores(self):
        saved = backup(self.source, self.package, execute=True)
        self.assertEqual(saved["status"], "OCDS_EVIDENCE_BACKUP_VERIFIED")
        self.assertEqual(saved["file_count"], 10)
        self.assertEqual(verify(self.package)["file_count"], 10)
        planned = restore(self.package, self.restore_dir)
        self.assertEqual(planned["status"], "OCDS_EVIDENCE_RESTORE_OFFLINE_PLAN")
        self.assertFalse(self.restore_dir.exists())
        result = restore(self.package, self.restore_dir, execute=True)
        self.assertEqual(result["status"], "OCDS_EVIDENCE_RESTORED_ISOLATED")
        for folder in SOURCE_DIRS:
            originals = list((self.source / folder).iterdir())
            restored = self.restore_dir / folder / originals[0].name
            self.assertEqual(restored.read_bytes(), originals[0].read_bytes())

    def test_tampered_payload_rejected(self):
        backup(self.source, self.package, execute=True)
        target = next((self.package / "payload").rglob("*.txt"))
        target.write_text("changed")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            verify(self.package)
        with self.assertRaises(ValueError):
            restore(self.package, self.restore_dir, execute=True)
        self.assertFalse(self.restore_dir.exists())

    def test_extra_payload_rejected(self):
        backup(self.source, self.package, execute=True)
        (self.package / "payload" / "unexpected.txt").write_text("unexpected")
        with self.assertRaisesRegex(ValueError, "Unexpected or missing"):
            verify(self.package)

    def test_missing_directory_rejected(self):
        import shutil
        shutil.rmtree(self.source / SOURCE_DIRS[0])
        with self.assertRaisesRegex(ValueError, "Required evidence directory missing"):
            backup(self.source, self.package)

    def test_existing_destinations_rejected(self):
        self.package.mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            backup(self.source, self.package, execute=True)
        self.package.rmdir()
        backup(self.source, self.package, execute=True)
        self.restore_dir.mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            restore(self.package, self.restore_dir, execute=True)

    def test_manifest_path_traversal_rejected(self):
        backup(self.source, self.package, execute=True)
        path = self.package / "backup-manifest.json"
        data = json.loads(path.read_bytes())
        data["files"][0]["path"] = "../outside.txt"
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            verify(self.package)


if __name__ == "__main__":
    unittest.main()
