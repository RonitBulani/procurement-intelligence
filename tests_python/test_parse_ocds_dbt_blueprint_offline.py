"""Offline tests for temporary dbt manifest validation and staging."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from scripts.parse_ocds_dbt_blueprint_offline import (
    MODELS, TABLES, TESTS, validate_manifest, make_scratch, run_parse
)


def example():
    nodes={}
    for m in MODELS:
        nodes["model."+m]={"name":m,"resource_type":"model",
                            "package_name":"ocds_v1_parse_only",
                            "config":{"materialized":"view"}}
    for t in TESTS:
        nodes["test."+t]={"name":t,"resource_type":"test",
                          "package_name":"ocds_v1_parse_only",
                          "original_file_path":"tests/"+t+".sql"}
    return {"metadata":{"dbt_version":"1.12.7"},"nodes":nodes,
            "sources":{"source."+t:{"source_name":"procurement_ocds_v1_landing",
                                    "name":t} for t in TABLES}}


class DisposableParseTests(unittest.TestCase):
    def test_valid_manifest(self):
        self.assertEqual(validate_manifest(example())["singular_sql_tests"],11)
    def test_missing_model_rejected(self):
        x=example()
        x["nodes"].pop("model."+MODELS[0])
        with self.assertRaisesRegex(ValueError,"model inventory"):
            validate_manifest(x)
    def test_2025_source_rejected(self):
        x=example()
        next(iter(x["sources"].values()))["source_name"]="procurement_raw"
        with self.assertRaisesRegex(ValueError,"source inventory"):
            validate_manifest(x)
    def test_missing_test_rejected(self):
        x=example()
        x["nodes"].pop("test."+sorted(TESTS)[0])
        with self.assertRaisesRegex(ValueError,"singular SQL tests"):
            validate_manifest(x)
    def test_scratch_is_separate_from_blueprint(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            src=root/"blueprint"
            (src/"models").mkdir(parents=True)
            (src/"tests").mkdir()
            (src/"models"/"a.sql").write_text("SELECT 1")
            (src/"tests"/"x.sql").write_text("SELECT 2")
            for y in ("models.yml","sources.yml"):
                (src/y).write_text("version: 2")
            dst=root/"scratch"
            dst.mkdir()
            make_scratch(src,dst)
            self.assertEqual((src/"models/a.sql").read_bytes(),
                             (dst/"models/a.sql").read_bytes())
            self.assertNotIn("procurement_raw",(dst/"dbt_project.yml").read_text())
    def test_mocked_parse_checks_manifest_and_deletes_scratch(self):
        location={}
        def fake_runner(args,**kw):
            location["folder"]=kw["cwd"]
            self.assertIn("--no-partial-parse",args)
            self.assertEqual(kw["env"]["DBT_SEND_ANONYMOUS_USAGE_STATS"],"false")
            path=kw["cwd"]/"target"
            path.mkdir()
            (path/"manifest.json").write_text(json.dumps(example()))
            return SimpleNamespace(returncode=0,stdout="",stderr="")
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            bp=root/"blueprint"
            (bp/"models").mkdir(parents=True)
            (bp/"tests").mkdir()
            for y in ("models.yml","sources.yml"):
                (bp/y).write_text("version: 2")
            with patch("scripts.parse_ocds_dbt_blueprint_offline.audit",
                       return_value={"status":"OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS",
                                     "source_compiled_sha256":"s","candidate_rows_reconciled":4398}):
                report=run_parse(root,Path("blueprint"),Path("c"),Path("s"),
                                 command="fake-dbt",runner=fake_runner)
            self.assertEqual(report["status"],"OCDS_DISPOSABLE_DBT_PARSE_PASS")
            self.assertFalse(location["folder"].exists())
    def test_parse_failure_is_not_marked_pass(self):
        def fail(*a,**k):
            return SimpleNamespace(returncode=2,stdout="bad SQL",stderr="")
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            bp=root/"blueprint"
            (bp/"models").mkdir(parents=True)
            (bp/"tests").mkdir()
            for y in ("models.yml","sources.yml"):
                (bp/y).write_text("version: 2")
            with patch("scripts.parse_ocds_dbt_blueprint_offline.audit",
                       return_value={"status":"OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS"}):
                with self.assertRaisesRegex(ValueError,"dbt parse failed"):
                    run_parse(root,Path("blueprint"),Path("c"),Path("s"),
                              command="fake-dbt",runner=fail)
