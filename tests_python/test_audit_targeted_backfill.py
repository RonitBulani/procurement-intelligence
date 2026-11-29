"""Targeted history reconciliation tests, fully offline."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.audit_targeted_ocds_backfill import audit_batch, chronological
from scripts.retrieve_targeted_ocds_history import retrieve_batch
from scripts.prepare_ocds_processes import stable_json
from tests_python.test_verify_observed_export import make_fixture
from tests_python.test_ocds_compiler_smoke import fake_artifact
from scripts.plan_ocds_history_backfill import save_plan


class FixtureMerger:
    def create_compiled_release(self, releases):
        result = {
            "ocid": "ocds-unit-1", "tag": ["compiled"],
            "tender": {"title": "Test"},
            "parties": [{"id": "b", "roles": ["buyer"]}],
            "contracts": [{"id": "c", "awardID": "a"}],
        }
        if any(r.get("awards") for r in releases):
            result["awards"] = [{"id": "a", "status": "active"}]
        return result


class TargetedAuditTests(unittest.TestCase):
    def inputs(self, root, *, modify=None):
        export = root / "export"
        export.mkdir()
        make_fixture(export)
        plan = root / "plan.json"
        save_plan(export, plan)
        schema = fake_artifact(root)
        body = {"version": "1.1", "releases": [
            {"ocid": "ocds-unit-1", "id": "r1", "date": "2026-11-27T00:00:00Z",
             "tag": ["contractUpdate"]},
            {"ocid": "ocds-unit-1", "id": "r0", "date": "2026-11-26T00:00:00Z",
             "tag": ["award"], "awards": [{"id": "a"}]},
        ]}
        if modify:
            modify(body)
        batch = root / "batch"
        retrieve_batch(plan, export, batch, execute=True,
                       fetcher=lambda _: stable_json(body))
        return export, plan, schema, batch

    def audit(self, batch, plan, export, schema):
        with patch("scripts.audit_targeted_ocds_backfill.version", return_value="0.8.0"):
            return audit_batch(batch, plan, export, schema, FixtureMerger)

    def test_new_earlier_award_resolves_contract_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export, plan, schema, batch = self.inputs(root)
            before = {p: hashlib.sha256(p.read_bytes()).hexdigest()
                      for directory in (export, batch)
                      for p in directory.iterdir() if p.is_file()}
            report = self.audit(batch, plan, export, schema)
            self.assertEqual(report["status"], "BACKFILL_CANDIDATE_AUDIT_PASS")
            self.assertEqual(report["new_release_versions"], 1)
            self.assertEqual(report["releases_in_targeted_packages"], 2)
            self.assertEqual(report["processes_with_resolved_award_references"], 1)
            self.assertEqual(report["details"][0]["after"]["unresolved_contract_award_references"], 0)
            self.assertEqual(before, {
                p: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in before
            })

    def test_changed_existing_release_payload_is_quarantined(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export, plan, schema, batch = self.inputs(
                root, modify=lambda body: body["releases"][0].update(
                    {"tender": {"title": "different"}}
                )
            )
            with self.assertRaisesRegex(ValueError, "Conflicting previously observed"):
                self.audit(batch, plan, export, schema)

    def test_missing_observed_release_is_not_silently_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export, plan, schema, batch = self.inputs(
                root, modify=lambda body: body["releases"].pop(0)
            )
            with self.assertRaisesRegex(ValueError, "omits previously observed"):
                self.audit(batch, plan, export, schema)

    def test_tampered_batch_body_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export, plan, schema, batch = self.inputs(root)
            target = batch / "ocds-unit-1.json"
            target.write_bytes(target.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "hash or size mismatch"):
                self.audit(batch, plan, export, schema)

    def test_chronological_sort_uses_timezone_offsets(self):
        releases = [
            {"id": "later", "date": "2026-11-27T11:30:00Z"},
            {"id": "earlier", "date": "2026-11-27T12:00:00+02:00"},
        ]
        self.assertEqual([r["id"] for r in chronological(releases)],
                         ["earlier", "later"])


if __name__ == "__main__":
    unittest.main()
