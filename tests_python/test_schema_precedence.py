"""Tests for offline validation-structure precedence analysis."""
import tempfile
import unittest
from pathlib import Path

from scripts.compare_ocds_schema_precedence import (
    build_in_order, compare_precedence, normalize_validation_schema, topological_order,
)
from tests_python.test_candidate_schema_build import fixture


class SchemaPrecedenceTests(unittest.TestCase):
    def test_normalization_strips_annotations_and_singleton_types_only(self):
        value = {"title": "A", "definitions": {"X": {
            "description": "A", "type": ["string"], "enum": ["a", "b"]
        }}}
        expected = {"definitions": {"X": {
            "type": "string", "enum": ["a", "b"]
        }}}
        self.assertEqual(normalize_validation_schema(value), expected)

    def test_preserves_title_and_description_named_properties(self):
        schema = {
            "properties": {
                "title": {"type": "string", "description": "annotation"},
                "description": {"type": ["string"]},
            },
            "definitions": {
                "description": {"title": "annotation", "type": "number"}
            },
        }
        normalized = normalize_validation_schema(schema)
        self.assertEqual(normalized["properties"]["title"], {"type": "string"})
        self.assertEqual(normalized["properties"]["description"], {"type": "string"})
        self.assertEqual(normalized["definitions"]["description"], {"type": "number"})

    def test_difference_in_title_named_field_is_not_hidden(self):
        first = {"properties": {"title": {"type": "string"}}}
        second = {"properties": {"title": {"type": "number"}}}
        self.assertNotEqual(normalize_validation_schema(first),
                            normalize_validation_schema(second))

    def test_dependency_respecting_orders_preserve_semantics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            report = compare_precedence(root)
            self.assertTrue(report["normalized_structure_equal"])
            self.assertEqual(report["status"], "VALIDATION_STRUCTURE_MATCH")

    def test_actual_conflicting_type_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root, conflict=True)
            report = compare_precedence(root)
            self.assertFalse(report["normalized_structure_equal"])
            self.assertEqual(report["status"], "BLOCKED_SEMANTIC_DIFFERENCE")

    def test_invalid_dependency_order_rejected(self):
        a = "https://example.org/a"
        b = "https://example.org/b"
        metadata = {a: {"dependencies": [b]}, b: {}}
        with self.assertRaisesRegex(ValueError, "Invalid extension dependency"):
            build_in_order({}, metadata, {}, [a, b])
        self.assertEqual(topological_order(metadata)[0], b)


if __name__ == "__main__":
    unittest.main()
