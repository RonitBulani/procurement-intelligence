"""Offline tests for standalone OCDS dbt sandbox project preparation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.prepare_ocds_dbt_sandbox import (
    PROJECT, TRANSFORM, LANDING, LOCATION, MAX_BYTES_BILLED,
    SOURCE_PLACEHOLDER, plan_standalone, save_standalone,
)
from scripts.audit_ocds_dbt_blueprint import MODELS


class SandboxDynamicallyPreparedTests(unittest.TestCase):
    def fixture(self, root):
        folder = root / "blueprints" / "ocds_v1_dbt"
        (folder / "models").mkdir(parents=True)
        (folder / "tests").mkdir()
        for model in MODELS:
            (folder / "models" / (model + ".sql")).write_text("SELECT 1 AS ocid\n")
        for i in range(11):
            (folder / "tests" / (f"assert_{i}.sql")).write_text("SELECT 1\n")
        (folder / "models.yml").write_text("version: 2\nmodels: []\n")
        (folder / "sources.yml").write_text(
            "version: 2\nsources:\n - name: procurement_ocds_v1_landing\n"
            f"   {SOURCE_PLACEHOLDER}\n"
            f"   schema: {LANDING}\n"
        )
        report = {
            "status": "OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS",
            "dbt_deployed": False, "models": 12, "landing_sources": 8,
            "custom_sql_tests": 11, "source_compiled_sha256": "a" * 64,
        }
        return folder, report

    def plan(self, root, report):
        with patch("scripts.prepare_ocds_dbt_sandbox.audit", return_value=report):
            return plan_standalone(root, Path("blueprints/ocds_v1_dbt"),
                                   Path("candidate"), Path("snapshot"))

    def test_exact_isolation_model_and_source_inventory(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, report = self.fixture(root)
            plan, files = self.plan(root, report)
            self.assertEqual(plan["models"], 12)
            self.assertEqual(plan["singular_tests"], 11)
            self.assertEqual(plan["landing_sources"], 8)
            self.assertFalse(plan["dbt_build_authorized"])
            self.assertFalse(plan["cloud_connected"])
            self.assertEqual(len(files), 27)
            self.assertIn(f"project: {PROJECT}", files["profiles.yml"].decode())
            self.assertIn(f"dataset: {TRANSFORM}", files["profiles.yml"].decode())
            self.assertIn(f"location: {LOCATION}", files["profiles.yml"].decode())
            self.assertIn(f"maximum_bytes_billed: {MAX_BYTES_BILLED}",
                          files["profiles.yml"].decode())
            self.assertNotIn("procurement_raw", files["models/sources.yml"].decode())
            self.assertIn(f'database: "{PROJECT}"',
                          files["models/sources.yml"].decode())

    def test_prepared_directory_nonoverwriting_and_no_source_changes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder, report = self.fixture(root)
            before = (folder / "sources.yml").read_bytes()
            plan, files = self.plan(root, report)
            dest = root / "local_sources" / "dbt_live_sandbox" / "ocds-v1-1"
            save_standalone(plan, files, dest, root)
            self.assertTrue((dest / "dbt_project.yml").is_file())
            self.assertTrue((dest / "profiles.yml").is_file())
            self.assertTrue((dest / "sandbox-local-plan.json").is_file())
            self.assertEqual(before, (folder / "sources.yml").read_bytes())
            with self.assertRaisesRegex(ValueError, "overwrite"):
                save_standalone(plan, files, dest, root)

    def test_outside_local_sources_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, report = self.fixture(root)
            plan, files = self.plan(root, report)
            with self.assertRaisesRegex(ValueError, "child of local_sources"):
                save_standalone(plan, files, root / "models", root)
            self.assertFalse((root / "models").exists())

    def test_changed_routing_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder, report = self.fixture(root)
            path = folder / "sources.yml"
            path.write_text(path.read_text().replace(
                SOURCE_PLACEHOLDER, "database: procurement_raw"))
            with self.assertRaisesRegex(ValueError, "source project routing"):
                self.plan(root, report)

    def test_missing_model_blocks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder, report = self.fixture(root)
            (folder / "models" / (MODELS[0] + ".sql")).unlink()
            with self.assertRaisesRegex(ValueError, "twelve isolated"):
                self.plan(root, report)

    def test_invalid_audit_cannot_prepare(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, report = self.fixture(root)
            report["dbt_deployed"] = True
            with self.assertRaisesRegex(ValueError, "blueprint validation failed"):
                self.plan(root, report)


if __name__ == "__main__":
    unittest.main()
