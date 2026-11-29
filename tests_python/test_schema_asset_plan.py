"""Tests for verified, offline OCDS schema dependency plans."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.plan_ocds_schema_assets import plan_schema_assets


def fixture(directory: Path) -> None:
    core = {"properties": {}, "definitions": {}}
    ext = {
        "schemas": ["release-schema.json", "release-package-schema.json"],
        "dependencies": [
            "https://raw.githubusercontent.com/example/child/main/extension.json"
        ],
    }
    entries = []
    for name, url, data in (
        ("core-release-schema.json",
         "https://standard.open-contracting.org/schema/1__1__5/release-schema.json", core),
        ("extension-01.json",
         "https://raw.githubusercontent.com/example/parent/main/extension.json", ext),
    ):
        content = json.dumps(data).encode()
        (directory / name).write_bytes(content)
        entries.append({"file": name, "source_url": url, "sha256":
                        hashlib.sha256(content).hexdigest(), "bytes": len(content)})
    (directory / "manifest.json").write_text(
        json.dumps({"files": entries}), encoding="utf-8"
    )


class SchemaPlanTests(unittest.TestCase):
    def test_detects_dependency_and_patch_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            result = plan_schema_assets(folder)
            self.assertEqual(result["verified_files"], 2)
            self.assertEqual(result["dependencies_remaining_to_resolve"], 1)
            self.assertEqual(len(result["release_schema_patch_urls_from_known_extensions"]), 1)
            self.assertEqual(len(result["package_schema_patch_urls_from_known_extensions"]), 1)

    def test_rejects_tampered_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            (folder / "extension-01.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "checksum"):
                plan_schema_assets(folder)

    def test_rejects_untrusted_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            path = folder / "extension-01.json"
            obj = json.loads(path.read_text())
            obj["dependencies"] = ["https://example.org/extension.json"]
            contents = json.dumps(obj).encode()
            path.write_bytes(contents)
            manifest = json.loads((folder / "manifest.json").read_text())
            manifest["files"][1]["sha256"] = hashlib.sha256(contents).hexdigest()
            manifest["files"][1]["bytes"] = len(contents)
            (folder / "manifest.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "Untrusted"):
                plan_schema_assets(folder)


if __name__ == "__main__":
    unittest.main()
