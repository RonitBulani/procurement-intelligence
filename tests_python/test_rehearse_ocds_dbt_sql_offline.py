"""Guardrails for in-memory SQLite rehearsal of isolated OCDS dbt SQL."""
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from scripts.rehearse_ocds_dbt_sql_offline import (
    adapt_bigquery,compare_marts,connect_in_memory,execute_models_and_tests,
    load_tables,render_sql,safe_numeric,rehearse)
from scripts.prepare_ocds_analytical_rows import make_candidate
from tests_python.test_plan_ocds_analytical_grains import mock_snapshot

BLUEPRINT=Path(__file__).resolve().parents[1]/"blueprints/ocds_v1_dbt"

class OfflineSqlRehearsalTests(unittest.TestCase):
    def setup_candidate(self,root):
        snapshot=root/"snapshot";snapshot.mkdir()
        mock_snapshot(snapshot)
        candidate=root/"candidate"
        make_candidate(snapshot,candidate,True)
        return candidate,snapshot
    def test_sqlite_engine_executes_all_models_and_11_tests(self):
        with tempfile.TemporaryDirectory() as td:
            candidate,_=self.setup_candidate(Path(td))
            with closing(connect_in_memory()) as db:
                counts=load_tables(db,candidate)
                models,tests=execute_models_and_tests(db,BLUEPRINT)
                hashes,metrics=compare_marts(db,candidate)
            self.assertEqual(counts["release_events"],2)
            self.assertEqual(models["fct_ocds_v1_process_observations"],1)
            self.assertEqual(models["fct_ocds_v1_record_quality"],1)
            self.assertEqual(len(tests),11)
            self.assertEqual((metrics["award_records"],metrics["contracts"]),(1,1))
            self.assertEqual(len(hashes["record_quality"]),64)
    def test_source_files_remain_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            candidate,snapshot=self.setup_candidate(Path(td))
            before={p:p.read_bytes() for folder in (candidate,snapshot) for p in folder.iterdir()}
            with closing(connect_in_memory()) as db:
                load_tables(db,candidate);execute_models_and_tests(db,BLUEPRINT)
                compare_marts(db,candidate)
            self.assertEqual(before,{p:p.read_bytes() for p in before})
    def test_bigquery_safe_cast_only_narrow_translation(self):
        sql=adapt_bigquery("SELECT SAFE_CAST(amount_decimal AS NUMERIC) AS a, COUNTIF(flag) AS b FROM t")
        self.assertIn("SAFE_NUMERIC(amount_decimal)",sql)
        self.assertIn("COUNTIF(flag)",sql)
        with self.assertRaisesRegex(ValueError,"Unsupported SAFE_CAST"):
            adapt_bigquery("SELECT SAFE_CAST(ROUND(x,2) AS NUMERIC) FROM t")
    def test_rejects_mutation_sql(self):
        for sql in ("DROP TABLE foo","SELECT * FROM t; DELETE FROM t","ALTER TABLE t"):
            with self.assertRaisesRegex(ValueError,"read-only"):adapt_bigquery(sql)
    def test_rejects_unapproved_source_and_model(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"bad.sql"
            path.write_text("SELECT * FROM {{ source('procurement_raw','main_2025') }}")
            with self.assertRaisesRegex(ValueError,"non-isolated"):render_sql(path)
            path.write_text("SELECT * FROM {{ ref('fact_procurement') }}")
            with self.assertRaisesRegex(ValueError,"unapproved model"):render_sql(path)
    def test_countif_null_false_truthy(self):
        with closing(connect_in_memory()) as db:
            count=db.execute("SELECT COUNTIF(v) FROM (SELECT 1 v UNION ALL SELECT 0 UNION ALL SELECT NULL UNION ALL SELECT 2)").fetchone()[0]
            self.assertEqual(count,2)
    def test_safe_numeric_null_and_invalid(self):
        self.assertIsNone(safe_numeric(None))
        self.assertIsNone(safe_numeric("abc"))
        self.assertIsNone(safe_numeric("Infinity"))
        self.assertEqual(safe_numeric("0"),0.0)
        self.assertEqual(safe_numeric("1.000000001"),1.000000001)
    def test_invalid_cast_fails_sql_test(self):
        with tempfile.TemporaryDirectory() as td:
            candidate,_=self.setup_candidate(Path(td))
            path=candidate/"contracts.jsonl"
            rows=[json.loads(x) for x in path.read_text().splitlines()]
            rows[0]["amount_decimal"]="bad-value"
            path.write_text("".join(json.dumps(x)+"\n" for x in rows))
            with closing(connect_in_memory()) as db:
                load_tables(db,candidate)
                with self.assertRaisesRegex(ValueError,"numeric_cast_coverage"):
                    execute_models_and_tests(db,BLUEPRINT)
    def test_high_level_rehearsal_no_network_or_writes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);candidate,snapshot=self.setup_candidate(root)
            verified={"status":"OCDS_WAREHOUSE_LANDING_PREFLIGHT_PASS",
              "row_counts":{"processes":1,"release_events":2,"lots":1,"awards":1,
                            "contracts":1,"parties":1,"award_supplier_links":1,"award_lot_links":1},
              "candidate_manifest_sha256":"candidate","source_compiled_sha256":"source"}
            static={"status":"OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS"}
            with patch("scripts.rehearse_ocds_dbt_sql_offline.audit_blueprint",return_value=static),patch(
                "scripts.rehearse_ocds_dbt_sql_offline.preflight",return_value=verified):
                result=rehearse(Path(__file__).resolve().parents[1],Path("blueprints/ocds_v1_dbt"),candidate,snapshot)
            self.assertEqual(result["status"],"OCDS_SQLITE_LOGIC_REHEARSAL_PASS")
            self.assertFalse(result["cloud_changes"])
            self.assertFalse(result["bigquery_sql_executed"])
            self.assertEqual(result["singular_sql_tests_passed"],11)
            self.assertEqual(result["model_row_counts"]["fct_ocds_v1_record_quality"],1)
