"""Offline mock tests for bounded publisher release-history change detection."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.probe_ocds_publisher_changes import probe
from scripts.prepare_ocds_analytical_rows import stable_json


OCID = "ocds-h6vhtk-07c63d"


def release(release_id, *, title="Original"):
    return {"ocid": OCID, "id": release_id, "date": "2026-12-01T00:00:00Z",
            "tender": {"title": title}}


class PublisherProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.original = release("r-1")
        (self.folder / "prepared-processes.json").write_bytes(
            stable_json([{"ocid": OCID, "releases": [self.original]}]))
        p = patch("scripts.probe_ocds_publisher_changes.load_candidate",
                  return_value=({"ocid": OCID}, {}, {}))
        p.start()
        self.addCleanup(p.stop)

    def fetch(self, records):
        calls = []
        def get(url):
            calls.append(url)
            return stable_json({"version": "1.1", "releases": records})
        return get, calls

    def test_offline_plan_does_not_fetch(self):
        result = probe(self.folder, fetcher=lambda _: self.fail("Unexpected network"))
        self.assertEqual(result["status"], "OCDS_PUBLISHER_CHANGE_PROBE_OFFLINE_PLAN")
        self.assertFalse(result["cloud_changes"])

    def test_unchanged_history_detects_no_new_version(self):
        fetcher, calls = self.fetch([self.original])
        result = probe(self.folder, check=True, fetcher=fetcher)
        self.assertFalse(result["publisher_change_detected"])
        self.assertEqual(result["new_or_changed_release_versions"], 0)
        self.assertEqual(len(calls), 1)

    def test_new_release_detected(self):
        fetcher, _ = self.fetch([self.original, release("r-2")])
        result = probe(self.folder, check=True, fetcher=fetcher)
        self.assertTrue(result["publisher_change_detected"])
        self.assertEqual(result["new_or_changed_release_versions"], 1)
        self.assertFalse(result["local_changes"])

    def test_modified_release_detected(self):
        fetcher, _ = self.fetch([release("r-1", title="Updated")])
        result = probe(self.folder, check=True, fetcher=fetcher)
        self.assertTrue(result["publisher_change_detected"])
        self.assertEqual(result["changed_release_ids"], ["r-1"])

    def test_missing_historical_release_is_not_assumed_deleted(self):
        fetcher, _ = self.fetch([release("r-2")])
        result = probe(self.folder, check=True, fetcher=fetcher)
        self.assertEqual(result["previous_versions_not_returned"], 1)
        self.assertIn("not evidence of deletion", result["note"])

    def test_invalid_publisher_ocid_rejected(self):
        fetcher, _ = self.fetch([{"ocid": "ocds-invalid-other", "id": "r-1",
                                  "date": "2026-12-01"}])
        with self.assertRaises(ValueError):
            probe(self.folder, check=True, fetcher=fetcher)


if __name__ == "__main__":
    unittest.main()
