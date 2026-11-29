"""Schema conflict diagnostics tests using synthetic verified assets."""
import tempfile
import unittest
from pathlib import Path

from scripts.diagnose_ocds_schema_conflicts import diagnose
from tests_python.test_candidate_schema_build import fixture


class SchemaConflictDiagnosisTests(unittest.TestCase):
    def test_semantic_conflict_explained_with_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root, conflict=True)
            report = diagnose(root)
            self.assertEqual(report["status"], "CONFLICT_DIAGNOSIS")
            self.assertGreater(report["schema_semantic_changes"], 0)
            entry = next(x for x in report["conflicts"]
                         if x["path"].endswith("/type"))
            self.assertEqual({entry["first_value"], entry["second_value"]},
                             {"string", "number"})

    def test_nonconflicting_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            report = diagnose(root)
            self.assertEqual(report["status"], "CANDIDATE_BUILT")
            self.assertEqual(report["conflict_count"], 0)


if __name__ == "__main__":
    unittest.main()
