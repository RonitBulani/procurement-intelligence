"""Strict JSON analytical projection is scoped, explicit and non-mutating."""
import copy
import json
import unittest

from scripts.audit_ocds_numeric_interoperability import nonfinite_paths
from scripts.project_ocds_numeric_for_analysis import safe_analytical_projection


class NumericProjectionTests(unittest.TestCase):
    def test_known_sentinel_omits_only_derived_field(self):
        raw = (
            b'{"releases":[{"id":"new","tender":{"title":"Updated"}},'
            b'{"id":"old","tender":{"lotDetails":'
            b'{"maximumLotsBidPerSupplier":1e9999},'
            b'"value":{"amount":300000000,"currency":"GBP"}}}]}'
        )
        releases = list(reversed(json.loads(raw)["releases"]))
        original = copy.deepcopy(releases)
        projected, ledger = safe_analytical_projection(releases, raw)
        self.assertEqual(releases, original)
        self.assertEqual(len(ledger), 1)
        self.assertEqual(ledger[0]["release_id"], "old")
        self.assertEqual(
            ledger[0]["source_json_pointer"],
            "/releases/1/tender/lotDetails/maximumLotsBidPerSupplier",
        )
        self.assertEqual(projected[0]["tender"]["value"]["amount"], 300000000)
        self.assertNotIn(
            "maximumLotsBidPerSupplier", projected[0]["tender"]["lotDetails"]
        )
        self.assertEqual(nonfinite_paths(projected), [])
        json.dumps(projected, allow_nan=False)

    def test_unknown_numeric_field_fails_closed(self):
        raw = b'{"releases":[{"id":"r1","tender":{"value":{"amount":1e9999}}}]}'
        with self.assertRaisesRegex(ValueError, "Unapproved numeric overflow location"):
            safe_analytical_projection(json.loads(raw)["releases"], raw)

    def test_different_huge_limit_fails_closed(self):
        raw = (
            b'{"releases":[{"id":"r1","tender":{"lotDetails":'
            b'{"maximumLotsBidPerSupplier":2e9999}}}]}'
        )
        with self.assertRaisesRegex(ValueError, "Unapproved numeric overflow value"):
            safe_analytical_projection(json.loads(raw)["releases"], raw)

    def test_unreported_infinity_fails_closed(self):
        raw = b'{"releases":[{"id":"r1","tender":{"title":"ok"}}]}'
        modified = json.loads(raw)["releases"]
        modified[0]["other"] = float("inf")
        with self.assertRaisesRegex(ValueError, "Unapproved nonfinite"):
            safe_analytical_projection(modified, raw)

    def test_normal_finite_values_unmodified(self):
        raw = (
            b'{"releases":[{"id":"r1","tender":{"lotDetails":'
            b'{"maximumLotsBidPerSupplier":3},"value":{"amount":500}}}]}'
        )
        releases = json.loads(raw)["releases"]
        projected, ledger = safe_analytical_projection(releases, raw)
        self.assertEqual(projected, releases)
        self.assertIsNot(projected, releases)
        self.assertEqual(ledger, [])
        json.dumps(projected, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
