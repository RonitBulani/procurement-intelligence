"""Offline integrity tests for inactive OCDS dbt blueprint."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from scripts.audit_ocds_dbt_blueprint import audit, sha

SOURCE = Path(__file__).resolve().parents[1] / "blueprints/ocds_v1_dbt"

def setup_repo(root):
    (root/"models").mkdir()
    (root/"blueprints").mkdir()
    (root/"dbt_project.yml").write_text('model-paths: ["models"]\n')
    shutil.copytree(SOURCE,root/"blueprints/ocds_v1_dbt")

def refresh(root,path,new):
    folder=root/"blueprints/ocds_v1_dbt"
    (folder/path).write_text(new)
    manifest=folder/"manifest.json"
    data=json.loads(manifest.read_bytes())
    data["file_sha256"][path]=sha((folder/path).read_bytes())
    manifest.write_text(json.dumps(data,sort_keys=True)+"\n")

class BlueprintFingerprintPortabilityTests(unittest.TestCase):
    def test_crlf_checkout_matches_lf_manifest(self):
        from scripts.audit_ocds_dbt_blueprint import fingerprint_matches
        lf = b"SELECT 1\nSELECT 2\n"
        self.assertTrue(fingerprint_matches(lf, sha(lf)))
        self.assertTrue(fingerprint_matches(lf.replace(b"\n", b"\r\n"), sha(lf)))

    def test_changes_other_than_line_endings_are_rejected(self):
        from scripts.audit_ocds_dbt_blueprint import fingerprint_matches
        lf = b"SELECT 1\nSELECT 2\n"
        altered = b"SELECT 1\r\nSELECT 3\r\n"
        self.assertFalse(fingerprint_matches(altered, sha(lf)))


class OCDSBlueprintTests(unittest.TestCase):
    def check(self,root):
        return audit(root,Path("blueprints/ocds_v1_dbt"),Path("candidate"),Path("snapshot"),verify_data=False)
    def test_valid_blueprint_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);setup_repo(root)
            before={p.relative_to(root):sha(p.read_bytes()) for p in root.rglob("*") if p.is_file()}
            result=self.check(root)
            self.assertEqual(result["status"],"OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS")
            self.assertEqual((result["models"],result["custom_sql_tests"]),(12,11))
            self.assertEqual(before,{p.relative_to(root):sha(p.read_bytes()) for p in root.rglob("*") if p.is_file()})
    def test_tampered_file_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);setup_repo(root)
            p=root/"blueprints/ocds_v1_dbt/models/stg_ocds_v1_processes.sql"
            p.write_text(p.read_text()+"SELECT 1")
            with self.assertRaisesRegex(ValueError,"checksum mismatch"):self.check(root)
    def test_active_model_directory_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);setup_repo(root)
            shutil.copytree(SOURCE,root/"models/ocds_v1")
            with self.assertRaisesRegex(ValueError,"active model-paths"):
                audit(root,Path("models/ocds_v1"),Path("candidate"),Path("snapshot"),verify_data=False)
    def test_untracked_extra_file_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);setup_repo(root)
            (root/"blueprints/ocds_v1_dbt/models/extra.sql").write_text("SELECT 1")
            with self.assertRaisesRegex(ValueError,"inventory mismatch"):self.check(root)
    def test_cross_pipeline_source_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);setup_repo(root)
            refresh(root,"models/stg_ocds_v1_awards.sql","SELECT * FROM {{ source('procurement_raw','awards_2025') }}")
            with self.assertRaisesRegex(ValueError,"Cross-pipeline"):self.check(root)
    def test_unsafe_sum_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);setup_repo(root)
            refresh(root,"models/fct_ocds_v1_record_quality.sql","SELECT SUM(published_award_net_numeric) FROM {{ ref('stg_ocds_v1_awards') }}")
            with self.assertRaisesRegex(ValueError,"Unsafe SQL"):self.check(root)
    def test_composite_key_test_must_be_complete(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);setup_repo(root)
            refresh(root,"tests/assert_stg_ocds_v1_award_supplier_links_composite_key.sql","SELECT ocid FROM {{ ref('stg_ocds_v1_award_supplier_links') }} GROUP BY ocid HAVING COUNT(*) > 1")
            with self.assertRaisesRegex(ValueError,"composite uniqueness"):self.check(root)
    def test_modified_dbt_paths_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);setup_repo(root)
            (root/"dbt_project.yml").write_text('model-paths: ["models","blueprints"]')
            with self.assertRaisesRegex(ValueError,"Unexpected model-path"):self.check(root)
