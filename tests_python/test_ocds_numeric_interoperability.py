"""Regression tests for very large valid JSON numbers in OCDS releases."""
import json
import unittest

from scripts.audit_ocds_numeric_interoperability import (
    inspect_numeric_interoperability, nonfinite_paths,
)


class NumericInteroperabilityTests(unittest.TestCase):
    def test_large_publisher_number_is_reported_exactly(self):
        raw = (
            b'{"releases":[{"id":"r1","ocid":"ocds-unit-1","tender":'
            b'{"lotDetails":{"maximumLotsBidPerSupplier":1e9999}}}]}'
        )
        report = inspect_numeric_interoperability(raw)
        self.assertEqual(len(report), 1)
        self.assertEqual(report[0]["release_id"], "r1")
        self.assertEqual(
            report[0]["json_pointer"],
            "/releases/0/tender/lotDetails/maximumLotsBidPerSupplier",
        )
        self.assertEqual(report[0]["exact_decimal"], "1E+9999")
        self.assertEqual(
            nonfinite_paths(json.loads(raw)),
            ["/releases/0/tender/lotDetails/maximumLotsBidPerSupplier"],
        )

    def test_normal_finite_numbers_are_not_flagged(self):
        raw = (
            b'{"releases":[{"id":"r1","tender":{"value":{"amount":300000000,'
            b'"currency":"GBP"},"lotDetails":{"maximumLotsBidPerSupplier":15.5}}}]}'
        )
        self.assertEqual(inspect_numeric_interoperability(raw), [])
        self.assertEqual(nonfinite_paths(json.loads(raw)), [])

    def test_nonstandard_infinity_token_is_rejected(self):
        raw = b'{"releases":[{"id":"r1","value":Infinity}]}'
        with self.assertRaisesRegex(ValueError, "Non-standard JSON numeric"):
            inspect_numeric_interoperability(raw)

    def test_nested_pointers_are_escaped(self):
        raw = b'{"releases":[{"id":"r","a/b":{"~":1e9999}}]}'
        report = inspect_numeric_interoperability(raw)
        self.assertEqual(report[0]["json_pointer"], "/releases/0/a~1b/~0")


if __name__ == "__main__":
    unittest.main()
