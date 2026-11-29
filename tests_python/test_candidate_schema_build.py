"""Offline candidate-patch builder tests."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.build_candidate_ocds_schema import build_candidate, merge_patch

BASE = "https://standard.open-contracting.org/schema/1__1__5/release-schema.json"
ROOT = "https://raw.githubusercontent.com/example/root/main/extension.json"
CHILD = "https://raw.githubusercontent.com/example/child/main/extension.json"


def fixture(folder, *, conflict=False):
    docs = [
        (BASE, "core", {"properties": {}, "definitions": {}}),
        (ROOT, "metadata", {"schemas": ["release-schema.json"]}),
        (ROOT.replace("extension.json", "release-schema.json"), "patch",
         {"definitions": {"Tender": {"properties": {"field": {"type": "string"}}}}}),
        (CHILD, "metadata", {"schemas": ["release-schema.json"],
                            "dependencies": [] if conflict else [ROOT]}),
        (CHILD.replace("extension.json", "release-schema.json"), "patch",
         {"definitions": {"Tender": {"properties": {
             "field": {"type": "number"} if conflict else {"description": "new"}
         }}}}),
    ]
    entries = []
    for index, (url, kind, payload) in enumerate(docs):
        raw = json.dumps(payload).encode()
        filename = f"f{index}.json"
        (folder / filename).write_bytes(raw)
        entries.append({"file": filename, "source_url": url,
                        "kind": kind, "sha256": hashlib.sha256(raw).hexdigest(),
                        "bytes": len(raw)})
    (folder / "manifest.json").write_text(json.dumps({"files": entries}))


class CandidatePatchTests(unittest.TestCase):
    def test_rfc_merge_patch_null_and_nested(self):
        self.assertEqual(
            merge_patch({"a": {"x": 1, "y": 2}}, {"a": {"x": None, "z": 3}}),
            {"a": {"y": 2, "z": 3}},
        )

    def test_dependency_order_merges_nested_schema(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            fixture(folder)
            schema, report = build_candidate(folder)
            self.assertEqual(report["status"], "CANDIDATE_BUILT")
            self.assertEqual(report["release_patches_applied"], 2)
            field = schema["definitions"]["Tender"]["properties"]["field"]
            self.assertEqual(field["type"], "string")
            self.assertEqual(field["description"], "new")
            self.assertEqual(build_candidate(folder)[1], report)

    def test_unrelated_conflicting_edits_block(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            fixture(folder, conflict=True)
            schema, report = build_candidate(folder)
            self.assertIsNone(schema)
            self.assertEqual(report["status"], "BLOCKED_CONFLICTS")
            self.assertGreater(report["conflict_count"], 0)


if __name__ == "__main__":
    unittest.main()
