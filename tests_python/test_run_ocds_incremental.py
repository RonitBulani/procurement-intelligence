"""Offline tests for the bounded, fail-closed OCDS local orchestrator."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.run_ocds_incremental import run_window, window_name


class IncrementalPipelineTests(unittest.TestCase):
    FROM = "2026-11-27T00:00:00"
    TO = "2026-11-27T23:59:59"

    @staticmethod
    def page(next_url=None):
        package = {"releases": [{
            "ocid": "ocds-test-001",
            "id": "release-one",
            "date": "2026-11-27T09:00:00Z",
            "tender": {"id": "abc"},
        }]}
        if next_url:
            package["links"] = {"next": next_url}
        return json.dumps(package).encode("utf-8")

    def test_completed_window_idempotent_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / window_name(self.FROM, self.TO)
            database = root / "landing.sqlite"
            result = run_window(
                self.FROM, self.TO, directory=directory, database=database,
                max_pages=2, fetcher=lambda _url: self.page(),
            )
            self.assertEqual(result["status"], "COMPLETE_LOCAL_LANDING")
            self.assertEqual(result["landing"]["new_release_versions"], 1)
            self.assertEqual(result["delta"]["affected_ocids"], ["ocds-test-001"])
            self.assertEqual(result["delta"]["new_release_versions"], 1)
            self.assertTrue((directory / "local-run-report.json").is_file())
            with (directory / "pending-promotion.json").open(encoding="utf-8") as handle:
                journal = json.load(handle)
            with (directory / "local-run-report.json").open(encoding="utf-8") as handle:
                receipt = json.load(handle)
            self.assertEqual(journal["delta"]["affected_ocids"], ["ocds-test-001"])
            self.assertEqual(receipt["delta"]["affected_ocids"], ["ocds-test-001"])
            repeated = run_window(
                self.FROM, self.TO, directory=directory, database=database,
                max_pages=2, resume=True,
                fetcher=lambda _url: self.fail("Should not fetch a completed window"),
            )
            self.assertEqual(repeated["landing"]["new_release_versions"], 0)
            self.assertEqual(repeated["delta"]["affected_ocids"], ["ocds-test-001"])
            self.assertEqual(repeated["delta"]["new_release_versions"], 1)
            self.assertEqual(repeated["landing"]["new_pages_imported"], 0)

    def test_crash_after_import_preserves_delta_on_resume(self):
        from scripts.store_ocds_releases import import_pages as real_import
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / window_name(self.FROM, self.TO)
            database = root / "landing.sqlite"

            def crash_after_import(*args, **kwargs):
                real_import(*args, **kwargs)
                raise RuntimeError("Simulated crash after SQLite import")

            with patch("scripts.run_ocds_incremental.import_pages", crash_after_import):
                with self.assertRaisesRegex(RuntimeError, "Simulated crash"):
                    run_window(
                        self.FROM, self.TO, directory=directory,
                        database=database, max_pages=2,
                        fetcher=lambda _url: self.page(),
                    )

            self.assertTrue((directory / "pending-promotion.json").is_file())
            self.assertFalse((directory / "local-run-report.json").exists())
            restored = run_window(
                self.FROM, self.TO, directory=directory, database=database,
                max_pages=2, resume=True,
                fetcher=lambda _url: self.fail("Resume must reuse raw pages"),
            )
            self.assertEqual(restored["landing"]["new_release_versions"], 0)
            self.assertEqual(restored["delta"]["affected_ocids"], ["ocds-test-001"])
            self.assertEqual(restored["delta"]["new_release_versions"], 1)
            self.assertTrue(restored["pending_downstream_promotion"])
            self.assertTrue((directory / "local-run-report.json").exists())

    def test_tampered_journal_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / window_name(self.FROM, self.TO)
            database = root / "landing.sqlite"
            run_window(
                self.FROM, self.TO, directory=directory, database=database,
                max_pages=2, fetcher=lambda _url: self.page(),
            )
            journal_path = directory / "pending-promotion.json"
            journal = json.loads(journal_path.read_text(encoding="utf-8"))
            journal["identity_sha256"] = "tampered"
            journal_path.write_text(json.dumps(journal), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "promotion journal"):
                run_window(
                    self.FROM, self.TO, directory=directory, database=database,
                    max_pages=2, resume=True,
                )

    def test_partial_window_not_promoted_then_resumes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / window_name(self.FROM, self.TO)
            database = root / "landing.sqlite"
            next_url = (
                "https://www.find-tender.service.gov.uk/api/1.0/"
                "ocdsReleasePackages?updatedFrom=2026-11-27T00%3A00%3A00&page=2"
            )
            calls = []
            def fetcher(url):
                calls.append(url)
                return self.page(next_url if len(calls) == 1 else None)

            first = run_window(
                self.FROM, self.TO, directory=directory, database=database,
                max_pages=1, fetcher=fetcher,
            )
            self.assertEqual(first["status"], "INCOMPLETE_NOT_PROMOTED")
            self.assertFalse(database.exists())
            self.assertFalse((directory / "local-run-report.json").exists())
            second = run_window(
                self.FROM, self.TO, directory=directory, database=database,
                max_pages=1, resume=True, fetcher=fetcher,
            )
            self.assertEqual(second["status"], "COMPLETE_LOCAL_LANDING")
            self.assertEqual(second["landing"]["recorded_sightings"], 2)
            self.assertEqual(second["delta"]["affected_ocids"], ["ocds-test-001"])
            self.assertEqual(second["landing"]["unique_release_versions"], 1)

    def test_invalid_window_rejected_before_io(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "somewhere"
            with self.assertRaises(ValueError):
                run_window(self.TO, self.FROM, directory=directory,
                           database=directory / "store.sqlite", max_pages=1)
            self.assertFalse(directory.exists())


if __name__ == "__main__":
    unittest.main()
