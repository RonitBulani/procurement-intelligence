"""Offline tests for bounded API collection and durable checkpoints."""
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

from scripts.collect_ocds_updates import (
    collect, inspect_page, safe_next_url, start_url,
)


def package(releases, next_url=None):
    return json.dumps({
        "releases": releases,
        "links": {"next": next_url},
    }).encode("utf-8")


class CollectionTests(unittest.TestCase):
    def test_constructs_fixed_window(self):
        url = start_url("2026-11-27T00:00:00", "2026-11-27T23:59:59", 100)
        self.assertIn("updatedFrom=2026-11-27T00%3A00%3A00", url)
        self.assertIn("updatedTo=2026-11-27T23%3A59%3A59", url)

    def test_rejects_invalid_window_and_limit(self):
        with self.assertRaises(ValueError):
            start_url("2026-11-28T00:00:00", "2026-11-27T00:00:00", 100)
        with self.assertRaises(ValueError):
            start_url("2026-11-27T00:00:00", "2026-11-27T01:00:00", 101)

    def test_pagination_must_stay_on_source(self):
        with self.assertRaises(ValueError):
            safe_next_url("https://example.com/steal")
        with self.assertRaises(ValueError):
            safe_next_url("http://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages")
        self.assertTrue(safe_next_url("?cursor=abc").endswith("cursor=abc"))

    def test_rejects_invalid_release(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            inspect_page(package([{"ocid": "a"}]))

    def test_collect_and_resume_preserves_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            next_url = safe_next_url("?cursor=second")
            requested = []
            def first_fetch(url):
                requested.append(url)
                return package([{"ocid": "a", "id": "one"}], next_url)
            result = collect(
                "2026-11-27T00:00:00", "2026-11-27T23:59:59", output,
                max_pages=1, fetcher=first_fetch,
            )
            self.assertFalse(result["completed"])
            self.assertEqual(result["total_releases"], 1)
            def second_fetch(url):
                requested.append(url)
                return package([{"ocid": "a", "id": "two"}])
            result = collect(
                "2026-11-27T00:00:00", "2026-11-27T23:59:59", output,
                max_pages=2, resume=True, fetcher=second_fetch,
            )
            self.assertTrue(result["completed"])
            self.assertEqual(result["total_releases"], 2)
            self.assertEqual(len(requested), 2)
            self.assertTrue((output / "page-00001.json").exists())
            self.assertTrue((output / "page-00002.json").exists())

    def test_resume_after_saved_page_but_before_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            next_url = safe_next_url("?cursor=second")
            collect("2026-11-27T00:00:00", "2026-11-27T23:59:59",
                    output, max_pages=1,
                    fetcher=lambda _: package([{"ocid": "a", "id": "one"}], next_url))
            (output / "page-00002.json").write_bytes(
                package([{"ocid": "a", "id": "two"}])
            )
            def no_network(_):
                raise AssertionError("Should recover saved page without refetching")
            resumed = collect(
                "2026-11-27T00:00:00", "2026-11-27T23:59:59",
                output, max_pages=1, resume=True, fetcher=no_network,
            )
            self.assertTrue(resumed["completed"])
            self.assertEqual(resumed["total_releases"], 2)

    def test_refuses_to_overwrite_or_mismatch_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            collect("2026-11-27T00:00:00", "2026-11-27T23:59:59",
                    output, fetcher=lambda _: package([]))
            with self.assertRaises(FileExistsError):
                collect("2026-11-27T00:00:00", "2026-11-27T23:59:59",
                        output, fetcher=lambda _: package([]))
            with self.assertRaisesRegex(ValueError, "parameters"):
                collect("2026-11-26T00:00:00", "2026-11-27T23:59:59",
                        output, resume=True)


if __name__ == "__main__":
    unittest.main()
