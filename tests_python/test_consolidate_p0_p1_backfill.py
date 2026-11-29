"""Local unit checks for the non-overwriting P0+P1 consolidation gates."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.consolidate_p0_p1_ocds_backfill import (
    find_complete_p1_batches, p1_review_flags, consolidate_p0_p1,
)


class P0P1ConsolidationTests(unittest.TestCase):
    def test_complete_p1_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for part in ("p1-start-000-count-001",
                         "p1-start-001-count-003",
                         "p1-start-004-count-002"):
                (root / part).mkdir()
            self.assertEqual(
                len(find_complete_p1_batches(root, 6)), 3
            )

    def test_missing_p1_index_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "p1-start-000-count-001").mkdir()
            (root / "p1-start-002-count-001").mkdir()
            with self.assertRaisesRegex(ValueError, "Incomplete P1 coverage"):
                find_complete_p1_batches(root, 3)

    def test_overlap_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "p1-start-000-count-002").mkdir()
            (root / "p1-start-001-count-002").mkdir()
            with self.assertRaisesRegex(ValueError, "Overlapping P1 selection"):
                find_complete_p1_batches(root, 3)

    def test_out_of_range_and_oversize_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "p1-start-000-count-004").mkdir()
            with self.assertRaisesRegex(ValueError, "Invalid P1 batch"):
                find_complete_p1_batches(root, 4)

    def test_p0_batches_ignored_in_p1_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "p0-start-000-count-001").mkdir()
            (root / "p1-start-000-count-001").mkdir()
            self.assertEqual(
                [p.name for p in find_complete_p1_batches(root, 1)],
                ["p1-start-000-count-001"],
            )

    def test_pending_and_amended_not_treated_as_spend(self):
        releases = [
            {"tag": ["awardUpdate", "contractUpdate"]},
        ]
        compiled = {
            "tender": {"status": "active"},
            "awards": [{"id": "a", "status": "pending"}],
            "contracts": [{"id": "c", "amendments": [{"id": "1"}]}],
        }
        flags = p1_review_flags(releases, compiled, [])
        self.assertIn("pending_award_requires_follow_up", flags)
        self.assertIn("contract_amendment_values_not_additive", flags)
        self.assertIn("award_or_contract_update_requires_version_review", flags)

    def test_narrative_only_award_is_flagged(self):
        releases = [
            {"tender": {"amendments": [
                {"description": "This contract has already been awarded via direct award"}
            ]}}
        ]
        compiled = {"tender": {"status": "active"}}
        flags = p1_review_flags(releases, compiled, [])
        self.assertIn("narrative_only_award_without_structured_award", flags)

    def test_numerical_ledger_is_explicit(self):
        self.assertIn(
            "derived_numeric_omissions_require_provenance",
            p1_review_flags([], {"tender": {}}, [{"release_id": "r0"}]),
        )

    def test_never_overwrite_preexisting_combined_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "existing"
            out.mkdir()
            with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
                consolidate_p0_p1(
                    root, root / "plan.json", root / "source",
                    root / "p0", root / "schema.json", out,
                    execute=True,
                )


if __name__ == "__main__":
    unittest.main()
