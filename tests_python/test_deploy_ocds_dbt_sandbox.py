"""Fail-closed mocked tests for the approved OCDS dbt sandbox build.

No cloud access; unittest discover loads real repository modules.
"""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts import deploy_ocds_dbt_sandbox as deployment
from scripts.audit_ocds_dbt_blueprint import MODELS, TABLES


class DeploymentSafetyTests(unittest.TestCase):
    def cloud_client(self, *, populated=False, wrong_region=False, wrong_count=False):
        client = Mock()
        client.project = deployment.PROJECT

        def dataset(full):
            name = full.split(".")[-1]
            return SimpleNamespace(
                project=deployment.PROJECT, dataset_id=name,
                location="US" if wrong_region else deployment.LOCATION,
                default_table_expiration_ms=deployment.DEFAULT_TABLE_EXPIRATION_MS,
                reference=name)

        def tables(ref):
            if ref == deployment.TRANSFORM:
                return [SimpleNamespace(table_id="existing", table_type="VIEW")] if populated else []
            return [SimpleNamespace(table_id=name, table_type="TABLE") for name in TABLES]

        client.get_dataset.side_effect = dataset
        client.list_tables.side_effect = tables
        client.get_table.side_effect = lambda ref: SimpleNamespace(
            num_rows=deployment.EXPECTED_ROWS[ref.split(".")[-1]] + int(wrong_count))
        return client

    def test_exact_source_and_empty_target(self):
        info = deployment.inspect_cloud(self.cloud_client())
        self.assertEqual(info["source_tables"], 8)
        self.assertEqual(info["source_rows"], 4398)
        self.assertEqual(info["destination_objects"], 0)

    def test_nonempty_target_fails(self):
        with self.assertRaisesRegex(ValueError, "no replacement"):
            deployment.inspect_cloud(self.cloud_client(populated=True))

    def test_wrong_region_and_row_count_fail(self):
        with self.assertRaises(ValueError):
            deployment.inspect_cloud(self.cloud_client(wrong_region=True))
        with self.assertRaisesRegex(ValueError, "row count changed"):
            deployment.inspect_cloud(self.cloud_client(wrong_count=True))

    def test_other_project_fails(self):
        client = self.cloud_client()
        client.project = "other-project"
        with self.assertRaisesRegex(ValueError, "wrong project"):
            deployment.inspect_cloud(client)

    def test_dbt_results_must_contain_every_node(self):
        nodes = {
            **{f"model.x.{i}": {"resource_type": "model"} for i in range(12)},
            **{f"test.x.{i}": {"resource_type": "test"} for i in range(28)}
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "target").mkdir()
            target = root / "target" / "run_results.json"
            for kind, count, success in (("model", 12, "success"), ("test", 28, "pass")):
                rows = [{"unique_id": f"{kind}.x.{i}", "status": success,
                         "failures": 0} for i in range(count)]
                target.write_text(json.dumps({"results": rows}))
                self.assertEqual(
                    deployment.verify_artifact_results(root, {"nodes": nodes}, kind), count)
                rows[0]["status"] = "warn"
                target.write_text(json.dumps({"results": rows}))
                with self.assertRaisesRegex(ValueError, "failed or warned"):
                    deployment.verify_artifact_results(root, {"nodes": nodes}, kind)

    def test_subprocess_fixed_scope_and_failure_halts(self):
        with patch.object(deployment.shutil, "which", return_value="dbt"), \
             patch.object(deployment.subprocess, "run",
                          return_value=SimpleNamespace(returncode=0)) as run:
            deployment.run_dbt(Path("/tmp/isolated"), "run")
            args, kwargs = run.call_args
            self.assertEqual(args[0][:2], ["dbt", "run"])
            self.assertIn("--fail-fast", args[0])
            self.assertFalse(kwargs.get("shell", False))
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            deployment.run_dbt(Path("/tmp/isolated"), "seed")
        with patch.object(deployment.shutil, "which", return_value="dbt"), \
             patch.object(deployment.subprocess, "run",
                          return_value=SimpleNamespace(returncode=1)):
            with self.assertRaisesRegex(ValueError, "DO NOT rerun"):
                deployment.run_dbt(Path("/tmp/isolated"), "run")

    def test_required_confirmation(self):
        with patch.object(deployment, "verify_local", return_value=({}, {}, {})), \
             patch.object(deployment, "check_billing_disabled"), \
             patch.object(deployment, "inspect_cloud", return_value={}):
            with self.assertRaisesRegex(ValueError, "Explicit execution scope"):
                deployment.process("execute", Path("."), Path("."),
                                   Path("."), Path("."), Path("."),
                                   client=self.cloud_client())

    def test_created_objects_exactly_twelve_views(self):
        client = self.cloud_client()
        client.list_tables.side_effect = lambda _: [
            SimpleNamespace(table_id=model, table_type="VIEW") for model in MODELS]
        self.assertEqual(deployment.inspect_created_views(client), 12)
        client.list_tables.side_effect = lambda _: [
            SimpleNamespace(table_id=model, table_type="TABLE") for model in MODELS]
        with self.assertRaisesRegex(ValueError, "differ"):
            deployment.inspect_created_views(client)

    def test_bounded_mart_queries_and_reference(self):
        reference = {label: [{"ocid": "sample"}]
                     for label in deployment.MARTS.values()}
        client = Mock()
        client.query.side_effect = lambda query, **kwargs: (
            SimpleNamespace(total_bytes_processed=42) if kwargs["job_config"].dry_run
            else SimpleNamespace(job_id="mock-query", result=lambda: [dict(ocid="sample")]))
        class QueryConfig:
            def __init__(self, dry_run=False, **kwargs):
                self.dry_run = dry_run
                self.kwargs = kwargs
        with patch.object(deployment, "fingerprint", return_value="same"):
            result = deployment.verify_live_marts(
                client, SimpleNamespace(QueryJobConfig=QueryConfig), reference)
        self.assertEqual(set(result), set(deployment.MARTS.values()))
        self.assertEqual(client.query.call_count, 4)


if __name__ == "__main__":
    unittest.main()
