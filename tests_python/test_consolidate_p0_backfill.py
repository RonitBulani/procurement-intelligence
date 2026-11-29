"""Fully local tests for versioned P0 historical-reconstruction consolidation."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.consolidate_p0_ocds_backfill import (
    add_release_identity, consolidate_p0, find_complete_p0_batches,
    semantic_review_flags,
)
from scripts.plan_ocds_history_backfill import save_plan
from scripts.prepare_ocds_processes import stable_json
from scripts.retrieve_targeted_ocds_history import retrieve_batch
from tests_python.test_audit_targeted_backfill import FixtureMerger
from tests_python.test_ocds_compiler_smoke import fake_artifact
from tests_python.test_verify_observed_export import make_fixture


class ConsolidatedP0Tests(unittest.TestCase):
    def inputs(self, root):
        export = root / "export"
        export.mkdir()
        make_fixture(export)
        schema = fake_artifact(root)
        schema_hash = hashlib.sha256(schema.read_bytes()).hexdigest()
        audit_path = export / "audit.json"
        export_manifest_path = export / "manifest.json"
        audit = json.loads(audit_path.read_bytes())
        export_manifest = json.loads(export_manifest_path.read_bytes())
        audit["schema_sha256"] = schema_hash
        audit["source_manifest_sha256"] = "fixture"
        audit_path.write_bytes(stable_json(audit))
        export_manifest["schema_sha256"] = schema_hash
        export_manifest["source_manifest_sha256"] = "fixture"
        export_manifest["file_sha256"]["audit.json"] = hashlib.sha256(
            audit_path.read_bytes()).hexdigest()
        export_manifest_path.write_bytes(stable_json(export_manifest))
        plan = root / "plan.json"
        save_plan(export, plan)
        root_batches = root / "batches"
        root_batches.mkdir()
        body = stable_json({"version": "1.1", "releases": [
            {"ocid": "ocds-unit-1", "id": "r1",
             "date": "2026-11-27T00:00:00Z", "tag": ["contractUpdate"]},
            {"ocid": "ocds-unit-1", "id": "r0",
             "date": "2026-11-26T00:00:00Z", "tag": ["award"],
             "awards": [{"id": "a", "status": "active"}]},
        ]})
        batch = root_batches / "p0-start-000-count-001"
        retrieve_batch(plan, export, batch, execute=True, fetcher=lambda _: body)
        return root_batches, plan, export, schema, batch

    def consolidate(self, data, output, *, execute=False):
        root_batches, plan, export, schema, _ = data
        with patch("scripts.audit_targeted_ocds_backfill.version", return_value="0.8.0"):
            return consolidate_p0(root_batches, plan, export, schema, output,
                                  execute=execute, merger_factory=FixtureMerger)

    def test_dry_run_reconciles_without_writing(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            data = self.inputs(root)
            files = {p: hashlib.sha256(p.read_bytes()).hexdigest()
                     for folder in (data[2], data[4]) for p in folder.iterdir()}
            target = root / "new"
            report = self.consolidate(data, target)
            self.assertEqual(report["status"], "P0_CONSOLIDATION_VALIDATED")
            self.assertFalse(report["saved"])
            self.assertEqual(report["p0_processes"], 1)
            self.assertEqual(report["original_release_versions"], 1)
            self.assertEqual(report["consolidated_release_versions"], 2)
            self.assertEqual(report["recovered_release_versions"], 1)
            self.assertEqual(report["quality_before"]["unresolved_contract_award_references"], 1)
            self.assertEqual(report["quality_after"]["unresolved_contract_award_references"], 0)
            self.assertFalse(target.exists())
            self.assertEqual(files, {
                p: hashlib.sha256(p.read_bytes()).hexdigest() for p in files
            })

    def test_execute_new_version_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            data = self.inputs(root)
            target = root / "snapshots" / "p0-consolidated-1"
            report = self.consolidate(data, target, execute=True)
            self.assertTrue(report["saved"])
            self.assertEqual(sorted(p.name for p in target.iterdir()), [
                "compiled-processes.json", "consolidation-audit.json", "manifest.json",
                "prepared-processes.json", "process-provenance.json",
            ])
            manifest = json.loads((target / "manifest.json").read_bytes())
            for filename, digest in manifest["file_sha256"].items():
                self.assertEqual(hashlib.sha256((target / filename).read_bytes()).hexdigest(),
                                 digest)
            self.assertEqual(manifest["recovered_release_versions"], 1)
            rows = json.loads((target / "prepared-processes.json").read_bytes())
            self.assertEqual([r["id"] for r in rows[0]["releases"]], ["r0", "r1"])
            with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
                self.consolidate(data, target, execute=True)

    def test_missing_batch_is_blocked(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            data = self.inputs(root)
            (data[4] / "manifest.json").unlink()
            # The directory is present, but a corrupted batch is not accepted.
            with self.assertRaises((FileNotFoundError, ValueError)):
                self.consolidate(data, root / "unused")
            empty = root / "empty"
            empty.mkdir()
            with self.assertRaisesRegex(ValueError, "Incomplete P0 coverage"):
                find_complete_p0_batches(empty, 1)

    def test_captured_response_tampering_is_blocked(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            data = self.inputs(root)
            payload = data[4] / "ocds-unit-1.json"
            payload.write_bytes(payload.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "hash or size mismatch"):
                self.consolidate(data, root / "unused")

    def test_conflicting_release_identity_is_quarantined(self):
        seen = {}
        a = {"ocid": "ocds-unit-1", "id": "r0", "date": "2026-11-25T00:00:00Z"}
        self.assertTrue(add_release_identity(seen, a))
        self.assertFalse(add_release_identity(seen, dict(a)))
        with self.assertRaisesRegex(ValueError, "Conflicting release identity"):
            add_release_identity(seen, {**a, "date": "2026-11-26T00:00:00Z"})

    def test_source_supersession_is_flagged_for_review(self):
        releases = [{
            "tag": ["tenderCancellation"],
            "contracts": [{"id": "1", "status": "cancelled",
                           "statusDetails": "Original notice superseded by replacement notices"}],
        }]
        self.assertEqual(semantic_review_flags(releases), [
            "cancellation_notice", "cancelled_award_or_contract",
            "superseded_notice_requires_follow_up",
        ])


if __name__ == "__main__":
    unittest.main()
