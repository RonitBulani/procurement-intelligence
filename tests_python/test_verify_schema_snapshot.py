"""Offline checks for schema snapshot validation."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.verify_ocds_schema_snapshot import audit_snapshot

CORE = "https://standard.open-contracting.org/schema/1__1__5/release-schema.json"
META = "https://raw.githubusercontent.com/example/root/main/extension.json"
PATCH = "https://raw.githubusercontent.com/example/root/main/release-schema.json"


def fixture(folder):
    entries = []
    for filename, kind, url, doc in [
        ("core.json", "core", CORE, {"properties": {}, "definitions": {}}),
        ("extension.json", "metadata", META, {"schemas": ["release-schema.json"]}),
        ("patch.json", "patch", PATCH, {"definitions": {"Example": {}}}),
    ]:
        raw = json.dumps(doc).encode()
        (folder / filename).write_bytes(raw)
        entries.append({"file": filename, "kind": kind, "source_url": url,
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "bytes": len(raw)})
    (folder / "manifest.json").write_text(json.dumps({"files": entries}))


class VerifySnapshotTests(unittest.TestCase):
    def test_full_closure_passes_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            one, two = audit_snapshot(root), audit_snapshot(root)
            self.assertEqual(one, two)
            self.assertEqual(one["status"], "PASS")
            self.assertEqual(one["release_schema_patches"], 1)

    def test_corrupt_patch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            (root / "patch.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "Checksum"):
                audit_snapshot(root)

    def test_missing_dependency_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            metadata_path = root / "extension.json"
            metadata = json.loads(metadata_path.read_text())
            metadata["dependencies"] = [
                "https://raw.githubusercontent.com/example/child/main/extension.json"
            ]
            raw = json.dumps(metadata).encode()
            metadata_path.write_bytes(raw)
            manifest_path = root / "manifest.json"
            manifest = json.loads(manifest_path.read_text())
            manifest["files"][1]["sha256"] = hashlib.sha256(raw).hexdigest()
            manifest["files"][1]["bytes"] = len(raw)
            manifest_path.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "closure failed"):
                audit_snapshot(root)


if __name__ == "__main__":
    unittest.main()
