"""Local contract tests for offline analytical grain planning."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.plan_ocds_analytical_grains import (
    plan_snapshot, profile_grains, sha,
)


def compiled(ocid='ocds-a'):
    return [{
        'ocid': ocid,
        'compiled_release': {
            'ocid': ocid, 'tag': ['compiled'],
            'tender': {'status': 'active', 'value': {'amount': 120},
                       'lots': [{'id': 'lot1', 'value': {'amount': 120}}]},
            'awards': [{'id': 'award1', 'status': 'pending',
                        'relatedLots': ['lot1'],
                        'suppliers': [{'id': 'supplier1'}]}],
            'contracts': [{'id': 'contract1', 'awardID': 'award1',
                           'status': 'active', 'value': {'amount': 120}}],
            'parties': [{'id': 'supplier1', 'roles': ['supplier']}],
        },
    }]


def prepared(ocid='ocds-a'):
    return [{'ocid': ocid, 'releases': [
        {'ocid': ocid, 'id': 'r1', 'tag': ['tender'], 'date': '2026-01-01T00:00:00Z'},
        {'ocid': ocid, 'id': 'r2', 'tag': ['award'], 'date': '2026-02-01T00:00:00Z'},
    ]}]


def mock_snapshot(root):
    docs = {
        'prepared-processes.json': prepared(),
        'compiled-processes.json': compiled(),
        'process-provenance.json': [{'ocid': 'ocds-a'}],
        'semantic-review.json': [],
        'consolidation-audit.json': {
            'status': 'P0_P1_CONSOLIDATION_VALIDATED',
            'combined_release_versions': 2, 'original_processes': 1,
        },
    }
    encoded = {name: (json.dumps(v, sort_keys=True) + '\n').encode()
               for name, v in docs.items()}
    m = {
        'status': 'P0_P1_CONSOLIDATED_OBSERVED_HISTORY_EXPORT',
        'all_processes': 1, 'releases': 2,
        'prepared_sha256': sha(encoded['prepared-processes.json']),
        'compiled_sha256': sha(encoded['compiled-processes.json']),
        'file_sha256': {k: sha(v) for k, v in encoded.items()},
    }
    encoded['manifest.json'] = (json.dumps(m, sort_keys=True) + '\n').encode()
    for name, raw in encoded.items():
        (root / name).write_bytes(raw)


class GrainPlanningTests(unittest.TestCase):
    def test_correct_entity_grains_and_statuses(self):
        x = profile_grains(prepared(), compiled())
        self.assertEqual(x['entity_row_counts'], {
            'processes': 1, 'release_events': 2,
            'lots': 1, 'awards': 1, 'contracts': 1, 'parties': 1,
            'award_lot_links': 1, 'award_supplier_links': 1,
        })
        self.assertEqual(x['status_row_counts']['award:pending'], 1)
        self.assertNotIn('awards_with_published_amount', x['amount_presence'])
        self.assertEqual(x['relationship_checks']['contract_award_links'], 1)

    def test_duplicate_release_id_is_quarantined(self):
        p = prepared()
        p[0]['releases'][1]['id'] = 'r1'
        with self.assertRaisesRegex(ValueError, 'repeated stable identifier'):
            profile_grains(p, compiled())

    def test_orphan_contract_reference_fails(self):
        c = compiled()
        c[0]['compiled_release']['contracts'][0]['awardID'] = 'missing'
        with self.assertRaisesRegex(ValueError, 'missing award'):
            profile_grains(prepared(), c)

    def test_duplicate_supplier_in_award_fails(self):
        c = compiled()
        c[0]['compiled_release']['awards'][0]['suppliers'].append({'id': 'supplier1'})
        with self.assertRaisesRegex(ValueError, 'repeated stable identifier'):
            profile_grains(prepared(), c)

    def test_different_compiled_process_id_fails(self):
        with self.assertRaisesRegex(ValueError, 'population or ordering differs'):
            profile_grains(prepared(), compiled('ocds-b'))

    def test_invalid_hash_rejected_before_analysis(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            mock_snapshot(p)
            (p / 'compiled-processes.json').write_bytes(b'{}\n')
            with self.assertRaisesRegex(ValueError, 'Input fingerprint mismatch'):
                plan_snapshot(p)

    def test_complete_plan_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            mock_snapshot(p)
            before = {k.name: sha(k.read_bytes()) for k in p.iterdir()}
            report = plan_snapshot(p)
            self.assertEqual(report['status'], 'OCDS_ANALYTICAL_GRAINS_PLAN_PASS')
            self.assertFalse(report['saved'])
            self.assertEqual(report['entity_row_counts']['processes'], 1)
            self.assertEqual(before, {k.name: sha(k.read_bytes()) for k in p.iterdir()})


if __name__ == '__main__':
    unittest.main()
