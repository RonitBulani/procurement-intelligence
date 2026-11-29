"""Offline tests for recursive schema-asset snapshotting."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.snapshot_full_ocds_schema import discover_assets, snapshot_all


CORE = "https://standard.open-contracting.org/schema/1__1__5/release-schema.json"
ROOT = "https://raw.githubusercontent.com/example/root/main/extension.json"
DEP = "https://raw.githubusercontent.com/example/child/main/extension.json"
ROOT_PATCH = ROOT.replace("extension.json", "release-schema.json")
DEP_PATCH = DEP.replace("extension.json", "release-schema.json")


def fixture(path):
    path.mkdir()
    files = []
    for name, url, payload in [
        ("core-release-schema.json", CORE, {"properties": {}, "definitions": {}}),
        ("extension-01.json", ROOT, {
            "schemas": ["release-schema.json"], "dependencies": [DEP],
        }),
    ]:
        raw = json.dumps(payload).encode()
        (path / name).write_bytes(raw)
        files.append({"file": name, "source_url": url, "sha256":
                      hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})
    (path / "manifest.json").write_text(json.dumps({"files": files}))


class FullSchemaSnapshotTests(unittest.TestCase):
    def fake_fetch(self, url):
        data = {
            DEP: {"schemas": ["release-schema.json"], "dependencies": []},
            ROOT_PATCH: {"definitions": {"Root": {}}},
            DEP_PATCH: {"definitions": {"Child": {}}},
        }
        return json.dumps(data[url]).encode()

    def test_recursive_metadata_and_patches(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "first"
            fixture(folder)
            manifest, payloads = discover_assets(folder, self.fake_fetch)
            self.assertEqual(manifest["extension_metadata_files"], 2)
            self.assertEqual(manifest["runtime_dependencies"], 1)
            self.assertEqual(manifest["schema_patches"], 2)
            self.assertEqual(len(payloads), 5)

    def test_deterministic_manifest_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "first"
            fixture(folder)
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            result_a = snapshot_all(folder, a, self.fake_fetch)
            result_b = snapshot_all(folder, b, self.fake_fetch)
            self.assertEqual(result_a, result_b)
            self.assertEqual((a / "manifest.json").read_bytes(),
                             (b / "manifest.json").read_bytes())
            with self.assertRaisesRegex(ValueError, "refusing overwrite"):
                snapshot_all(folder, a, self.fake_fetch)

    def test_missing_patch_leaves_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "first"
            fixture(folder)
            output = Path(tmp) / "second"
            def fail_patch(url):
                if url == ROOT_PATCH:
                    raise OSError("mock HTTP 404")
                return self.fake_fetch(url)
            with self.assertRaises(OSError):
                snapshot_all(folder, output, fail_patch)
            self.assertFalse(output.exists())

    def test_modified_first_snapshot_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "first"
            fixture(folder)
            (folder / "extension-01.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                discover_assets(folder, self.fake_fetch)


if __name__ == "__main__":
    unittest.main()
