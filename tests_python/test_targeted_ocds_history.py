"""Unit tests for one-OCID-at-a-time targeted historical retrieval."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.plan_ocds_history_backfill import save_plan
from scripts.retrieve_targeted_ocds_history import (
    MAX_PAGE_BYTES, inspect_release_package, resource_url, retrieve_batch,
)
from scripts.prepare_ocds_processes import stable_json
from tests_python.test_verify_observed_export import make_fixture


class TargetedBackfillTests(unittest.TestCase):
    def inputs(self, root):
        export = root / "export"
        export.mkdir()
        make_fixture(export)
        plan = root / "plan.json"
        save_plan(export, plan)
        return export, plan

    def response(self):
        return stable_json({"version": "1.1", "releases": [
            {"ocid": "ocds-unit-1", "id": "r1",
             "date": "2026-11-27T00:00:00Z", "tag": ["contractUpdate"]},
            {"ocid": "ocds-unit-1", "id": "r0",
             "date": "2026-11-25T00:00:00Z", "tag": ["contract"]},
        ]})

    def test_dry_run_no_network_or_disk_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export, plan = self.inputs(root)
            def explode(_):
                raise AssertionError("Dry run must not use the network")
            target = root / "destination"
            result = retrieve_batch(plan, export, target, fetcher=explode)
            self.assertEqual(result["status"], "TARGETED_BACKFILL_PREVIEW")
            self.assertEqual(result["targets"][0]["ocid"], "ocds-unit-1")
            self.assertFalse(target.exists())

    def test_execute_preserves_raw_bytes_hashes_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export, plan = self.inputs(root)
            target = root / "snapshots" / "p0-one"
            body = self.response()
            result = retrieve_batch(plan, export, target, execute=True,
                                    fetcher=lambda _: body)
            self.assertEqual(result["status"], "TARGETED_BACKFILL_CAPTURED")
            self.assertEqual(result["targets"][0]["new_release_ids"], ["r0"])
            self.assertEqual((target / "ocds-unit-1.json").read_bytes(), body)
            self.assertEqual(result["file_sha256"]["ocds-unit-1.json"],
                             hashlib.sha256(body).hexdigest())
            with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
                retrieve_batch(plan, export, target, execute=True,
                               fetcher=lambda _: body)

    def test_rejects_wrong_ocid_or_page_continuation(self):
        body = self.response()
        source = json.loads(body)
        source["releases"][0]["ocid"] = "ocds-other-1"
        with self.assertRaisesRegex(ValueError, "identity/date"):
            inspect_release_package(stable_json(source), "ocds-unit-1")
        source = json.loads(body)
        source["links"] = {"next": "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?cursor=x"}
        with self.assertRaisesRegex(ValueError, "pagination"):
            inspect_release_package(stable_json(source), "ocds-unit-1")

    def test_rejects_unexpected_shape_and_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError, "nonempty releases"):
            inspect_release_package(b'{"records":[]}', "ocds-unit-1")
        source = json.loads(self.response())
        source["releases"].append(dict(source["releases"][0]))
        with self.assertRaisesRegex(ValueError, "repeats"):
            inspect_release_package(stable_json(source), "ocds-unit-1")

    def test_guarded_bounds_and_bad_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export, plan = self.inputs(root)
            target = root / "target"
            with self.assertRaisesRegex(ValueError, "max-processes"):
                retrieve_batch(plan, export, target, max_processes=4)
            with self.assertRaisesRegex(ValueError, "exceeds"):
                retrieve_batch(plan, export, target, start_index=1)
            document = json.loads(plan.read_bytes())
            document["items"][0]["observed_release_ids"] = ["tampered"]
            plan.write_bytes(stable_json(document))
            with self.assertRaisesRegex(ValueError, "differs"):
                retrieve_batch(plan, export, target)

    def test_no_output_if_fetch_fails_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export, plan = self.inputs(root)
            target = root / "target"
            with self.assertRaisesRegex(ValueError, "nonempty releases"):
                retrieve_batch(plan, export, target, execute=True,
                               fetcher=lambda _: b'{"releases":[]}')
            self.assertFalse(target.exists())

    def test_url_rejects_invalid_ocid(self):
        self.assertEqual(resource_url("ocds-unit-1"),
                         "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages/ocds-unit-1")
        with self.assertRaisesRegex(ValueError, "Invalid OCID"):
            resource_url("../../example.org")

if __name__ == "__main__":
    unittest.main()
