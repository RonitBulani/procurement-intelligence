"""Smoke and fail-closed tests for offline analytical staging."""
import json
import tempfile
import unittest
from pathlib import Path
from scripts.prepare_ocds_analytical_rows import (
    project_rows, money_fields, decimal_string, iso_utc, make_candidate, verify_row_contract, sha
)
from tests_python.test_plan_ocds_analytical_grains import prepared, compiled, mock_snapshot

class AnalyticalRowTests(unittest.TestCase):
    def test_eight_grains_and_amount_semantics(self):
        rows, profile = project_rows(prepared(), compiled())
        self.assertEqual({k:len(v) for k,v in rows.items()},
            {"processes":1,"release_events":2,"lots":1,"awards":1,
             "contracts":1,"parties":1,"award_supplier_links":1,"award_lot_links":1})
        self.assertEqual(rows["awards"][0]["status"], "pending")
        self.assertIsNone(rows["awards"][0]["amount_decimal"])
        self.assertEqual(rows["contracts"][0]["amount_decimal"], "120")
        self.assertEqual(rows["contracts"][0]["value_kind"], "published_contract_value_not_spend")
        self.assertEqual(rows["release_events"][0]["source_file"], "prepared-processes.json")

    def test_decimal_zero_null_currency(self):
        self.assertEqual(decimal_string(0,"x"),"0")
        self.assertEqual(money_fields({"amount":0,"currency":"AED"},"x")["currency"],"AED")
        self.assertIsNone(money_fields(None,"x")["amount_decimal"])
        for value in [True,"100",float("inf")]:
            with self.assertRaises(ValueError):
                decimal_string(value,"x")

    def test_timestamps_reject_timezone_naive(self):
        self.assertEqual(iso_utc("2026-01-01T12:30:00+01:00","x"),
                         "2026-01-01T11:30:00Z")
        with self.assertRaisesRegex(ValueError,"Timezone absent"):
            iso_utc("2026-01-01T12:30:00","x")

    def test_broken_supplier_link_rejected(self):
        c=compiled()
        c[0]["compiled_release"]["awards"][0]["suppliers"][0]["id"]="missing"
        with self.assertRaisesRegex(ValueError,"supplier is absent"):
            project_rows(prepared(),c)

    def test_broken_lot_link_rejected(self):
        c=compiled()
        c[0]["compiled_release"]["awards"][0]["relatedLots"]=["missing"]
        with self.assertRaisesRegex(ValueError,"lot is absent"):
            project_rows(prepared(),c)

    def test_wrong_projected_type_rejected(self):
        rows,_=project_rows(prepared(),compiled())
        rows["contracts"][0]["amount_decimal"]=120.0
        with self.assertRaisesRegex(ValueError,"Invalid projected type"):
            verify_row_contract(rows)

    def test_source_pointers_resolve(self):
        rows,_=project_rows(prepared(),compiled())
        docs={"prepared-processes.json":prepared(),"compiled-processes.json":compiled()}
        for table in rows.values():
            for row in table:
                value=docs[row["source_file"]]
                for token in row["source_json_pointer"].split("/")[1:]:
                    value=value[int(token)] if isinstance(value,list) else value[token]
                self.assertIsNotNone(value)

    def test_repeatable_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"source";source.mkdir()
            mock_snapshot(source)
            before={p.name:sha(p.read_bytes()) for p in source.iterdir()}
            target=root/"candidate"
            first=make_candidate(source,target)
            self.assertEqual(first,make_candidate(source,target))
            self.assertFalse(first["saved"])
            self.assertFalse(target.exists())
            self.assertEqual(before,{p.name:sha(p.read_bytes()) for p in source.iterdir()})

    def test_execute_saves_manifest_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"source";source.mkdir()
            mock_snapshot(source);target=root/"candidate"
            report=make_candidate(source,target,True)
            self.assertTrue(report["saved"])
            manifest=json.loads((target/"manifest.json").read_bytes())
            self.assertEqual(len(manifest["file_sha256"]),10)
            for name,digest in manifest["file_sha256"].items():
                self.assertEqual(sha((target/name).read_bytes()),digest)
            with self.assertRaisesRegex(ValueError,"Refusing to overwrite"):
                make_candidate(source,target,True)

    def test_corrupted_source_blocks_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"source";source.mkdir()
            mock_snapshot(source)
            (source/"prepared-processes.json").write_bytes(b"[]\n")
            target=root/"candidate"
            with self.assertRaisesRegex(ValueError,"fingerprint mismatch"):
                make_candidate(source,target,True)
            self.assertFalse(target.exists())
