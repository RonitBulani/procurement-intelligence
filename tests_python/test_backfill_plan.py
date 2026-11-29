"""Offline tests for deterministic targeted historical backfill priorities."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from scripts.plan_ocds_history_backfill import classify, plan_backfill, save_plan
from tests_python.test_verify_observed_export import make_fixture


class BackfillPlanTests(unittest.TestCase):
    def test_overlap_is_not_double_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fixture(root)
            plan = plan_backfill(root)
            self.assertEqual(plan["unique_ocids"], 1)
            self.assertEqual(plan["priority_counts"],
                             {"P0": 1, "P1": 0, "P2": 0, "P3": 0})
            self.assertEqual(set(plan["items"][0]["reasons"]), {
                "only_one_release_observed", "missing_top_level_buyer",
                "unresolved_contract_award_reference",
                "single_release_update_or_cancellation",
            })

    def test_priority_classification(self):
        base = {"ocid": "test", "tag": ["tender"], "id": "r1"}
        healthy = {"buyer": {"id": "b"}, "tender": {
            "classification": {"id": "123"}
        }}
        p, _, _ = classify([base], healthy)
        self.assertEqual(p, "P2")
        p, _, _ = classify([base, dict(base, id="r2")], healthy)
        self.assertEqual(p, "P3")
        p, _, _ = classify([dict(base, tag=["awardUpdate"])], healthy)
        self.assertEqual(p, "P1")
        p, _, _ = classify([base], {**healthy, "contracts": [{"awardID": "missing"}]})
        self.assertEqual(p, "P0")

    def test_dry_run_is_deterministic_and_nonmutating(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fixture(root)
            before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in root.iterdir()}
            a = plan_backfill(root)
            b = plan_backfill(root)
            self.assertEqual(a, b)
            self.assertEqual(
                {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in root.iterdir()}, before
            )

    def test_save_plan_refuses_existing_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fixture(root)
            output = root / "plans" / "priority.json"
            a = save_plan(root, output)
            self.assertTrue(output.is_file())
            self.assertEqual(a["items_sha256"], plan_backfill(root)["items_sha256"])
            with self.assertRaisesRegex(ValueError, "refusing overwrite"):
                save_plan(root, output)

    def test_tampered_source_is_rejected_before_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fixture(root)
            target = root / "compiled-processes.json"
            target.write_bytes(target.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                plan_backfill(root)


if __name__ == "__main__":
    unittest.main()
