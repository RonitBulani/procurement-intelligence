"""Local tests for source-verified, read-only OCDS warehouse landing."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.plan_ocds_warehouse_landing import (
    check_bq_numeric, table_schema, plan, digest,
)
from scripts.prepare_ocds_analytical_rows import make_candidate
from tests_python.test_plan_ocds_analytical_grains import mock_snapshot


class WarehouseLandingTests(unittest.TestCase):
    def setup_fixtures(self, root):
        snapshot=root/'snapshot';snapshot.mkdir()
        mock_snapshot(snapshot)
        candidate=root/'candidate'
        make_candidate(snapshot,candidate,True)
        return candidate,snapshot

    def test_numeric_cast_no_rounding(self):
        for value in ['0','0.000000001','99999999999999999999999999999.999999999','120.50']:
            self.assertTrue(check_bq_numeric(value))
        for value in ['0.0000000001','1e999','100000000000000000000000000000','Infinity','abc']:
            self.assertFalse(check_bq_numeric(value))

    def test_schema_keeps_amount_as_string(self):
        mapping=table_schema({'columns':{'amount_decimal':'decimal_string_nullable','tags':'array_string','date':'timestamp_utc','count':'integer'}})
        self.assertEqual({m['name']:(m['type'],m['mode']) for m in mapping}, {
            'amount_decimal':('STRING','NULLABLE'),'tags':('STRING','REPEATED'),
            'date':('TIMESTAMP','REQUIRED'),'count':('INT64','REQUIRED')})

    def test_dry_run_checks_exact_source_and_no_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);candidate,snapshot=self.setup_fixtures(root)
            before={p:p.stat().st_mtime_ns for p in (*candidate.iterdir(),*snapshot.iterdir())}
            result=plan(candidate,snapshot)
            self.assertEqual(result['status'],'OCDS_WAREHOUSE_LANDING_PREFLIGHT_PASS')
            self.assertEqual(result['total_rows'],9)
            self.assertEqual(result['numeric_values_requiring_rounding_or_out_of_range'],0)
            self.assertEqual(before,{p:p.stat().st_mtime_ns for p in before})

    def test_bad_checksum_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            candidate,snapshot=self.setup_fixtures(Path(tmp))
            (candidate/'awards.jsonl').write_bytes(b'INVALID')
            with self.assertRaisesRegex(ValueError,'Fingerprint mismatch'):
                plan(candidate,snapshot)

    def test_bad_source_snapshot_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            candidate,snapshot=self.setup_fixtures(Path(tmp))
            (snapshot/'prepared-processes.json').write_bytes(b'[]')
            with self.assertRaisesRegex(ValueError,'Source file fingerprint mismatch'):
                plan(candidate,snapshot)

    def test_nonmatching_published_amount_blocked_even_with_updated_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            candidate,snapshot=self.setup_fixtures(Path(tmp))
            path=candidate/'contracts.jsonl'
            rows=[json.loads(x) for x in path.read_text().splitlines()]
            rows[0]['amount_decimal']='9876'
            payload=b''.join((json.dumps(row,sort_keys=True,separators=(',',':'))+'\n').encode() for row in rows)
            path.write_bytes(payload)
            meta_path=candidate/'manifest.json';meta=json.loads(meta_path.read_bytes())
            meta['file_sha256'][path.name]=digest(payload)
            meta_path.write_bytes((json.dumps(meta,sort_keys=True)+'\n').encode())
            with self.assertRaisesRegex(ValueError,'Published numeric value changed'):
                plan(candidate,snapshot)

    def test_tampered_source_pointer_blocked_with_updated_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            candidate,snapshot=self.setup_fixtures(Path(tmp))
            path=candidate/'release_events.jsonl'
            rows=[json.loads(x) for x in path.read_text().splitlines()]
            rows[0]['source_json_pointer']='/0/releases/1'
            payload=b''.join((json.dumps(row,sort_keys=True,separators=(',',':'))+'\n').encode() for row in rows)
            path.write_bytes(payload)
            meta_path=candidate/'manifest.json';meta=json.loads(meta_path.read_bytes())
            meta['file_sha256'][path.name]=digest(payload)
            meta_path.write_bytes((json.dumps(meta,sort_keys=True)+'\n').encode())
            with self.assertRaisesRegex(ValueError,'Source pointer identity mismatch'):
                plan(candidate,snapshot)


if __name__=='__main__':
    unittest.main()
