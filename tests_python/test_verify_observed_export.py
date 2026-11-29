"""Offline verification of observed OCDS export hashes and relationships."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.verify_observed_ocds_export import validate_export, serialized, sha


def make_fixture(folder):
    prepared = [{
        "ocid": "ocds-unit-1",
        "releases": [{"ocid": "ocds-unit-1", "id": "r1",
                      "tag": ["contractUpdate"], "date": "2026-11-27T00:00:00Z"}],
    }]
    compiled = [{
        "ocid": "ocds-unit-1",
        "compiled_release": {
            "ocid": "ocds-unit-1", "tag": ["compiled"],
            "tender": {"title": "Test"},
            "parties": [{"id": "b", "roles": ["buyer"]}],
            "contracts": [{"id": "c", "awardID": "a"}],
        },
    }]
    raw_prepared = serialized(prepared)
    raw_compiled = serialized(compiled)
    audit = {
        "status": "PASS", "repeatable": True,
        "compilation_errors": 0, "ordering_warnings": 0,
        "processes_quarantined": 0,
        "schema_sha256": "schema", "source_manifest_sha256": "source",
        "prepared_sha256": sha(raw_prepared),
        "compiled_sha256_run_1": sha(raw_compiled),
        "compiled_sha256_run_2": sha(raw_compiled),
        "processes_ready": 1, "releases_ready": 1,
        "processes_compiled_run_1": 1, "processes_compiled_run_2": 1,
        "histories_with_one_release": 1, "histories_with_multiple_releases": 0,
    }
    raws = {
        "prepared-processes.json": raw_prepared,
        "compiled-processes.json": raw_compiled,
        "audit.json": serialized(audit),
    }
    manifest = {
        "status": "AUDITED_OBSERVED_HISTORY_EXPORT",
        "schema_sha256": "schema", "source_manifest_sha256": "source",
        "compiled_sha256": sha(raw_compiled), "prepared_sha256": sha(raw_prepared),
        "processes": 1, "releases": 1,
        "histories_with_one_release": 1, "histories_with_multiple_releases": 0,
        "file_sha256": {k: sha(v) for k, v in raws.items()},
    }
    raws["manifest.json"] = serialized(manifest)
    for name, raw in raws.items():
        (folder / name).write_bytes(raw)


class ExportVerificationTests(unittest.TestCase):
    def test_report_missingness_without_blocking_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_fixture(folder)
            before = {p.name: sha(p.read_bytes()) for p in folder.iterdir()}
            result = validate_export(folder)
            self.assertEqual(result["status"], "INTEGRITY_PASS_WITH_QUALITY_OBSERVATIONS")
            self.assertEqual(result["observations"]["compiled_processes_missing_top_level_buyer"], 1)
            self.assertEqual(result["observations"]["contracts_with_unresolved_award_reference"], 1)
            self.assertEqual(result["observations"]["one_release_processes_with_update_or_cancellation_tags"], 1)
            self.assertEqual({p.name: sha(p.read_bytes()) for p in folder.iterdir()}, before)

    def test_tampered_compiled_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_fixture(folder)
            target = folder / "compiled-processes.json"
            target.write_bytes(target.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                validate_export(folder)

    def test_changed_ids_fail_despite_updated_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_fixture(folder)
            target = folder / "compiled-processes.json"
            rows = json.loads(target.read_bytes())
            rows[0]["ocid"] = "ocds-different"
            raw = serialized(rows)
            target.write_bytes(raw)
            manifest = json.loads((folder / "manifest.json").read_bytes())
            manifest["file_sha256"][target.name] = sha(raw)
            manifest["compiled_sha256"] = sha(raw)
            (folder / "manifest.json").write_bytes(serialized(manifest))
            audit = json.loads((folder / "audit.json").read_bytes())
            audit["compiled_sha256_run_1"] = sha(raw)
            audit["compiled_sha256_run_2"] = sha(raw)
            (folder / "audit.json").write_bytes(serialized(audit))
            manifest["file_sha256"]["audit.json"] = sha((folder / "audit.json").read_bytes())
            (folder / "manifest.json").write_bytes(serialized(manifest))
            with self.assertRaisesRegex(ValueError, "process IDs do not match"):
                validate_export(folder)

    def test_missing_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_fixture(folder)
            (folder / "audit.json").unlink()
            with self.assertRaisesRegex(ValueError, "Missing required"):
                validate_export(folder)


if __name__ == "__main__":
    unittest.main()
