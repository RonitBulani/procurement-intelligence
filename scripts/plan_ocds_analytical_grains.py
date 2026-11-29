"""Plan analytical record grains for a verified P0+P1 OCDS snapshot.

This is a fully offline, read-only structural assessment. Counts are entities in
ONE compiled process state, not paid spend, and source releases are historical
notice versions, not separate procurements.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


PAYLOADS = frozenset({
    'prepared-processes.json', 'compiled-processes.json',
    'process-provenance.json', 'semantic-review.json',
    'consolidation-audit.json',
})


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def safe_load(raw: bytes):
    def reject(v):
        raise ValueError(f'Nonstandard JSON numeric constant: {v}')
    value = json.loads(raw, parse_constant=reject)
    json.dumps(value, allow_nan=False)
    return value


def verify_snapshot(folder: Path) -> tuple[dict, dict]:
    manifest_raw = (folder / 'manifest.json').read_bytes()
    manifest = safe_load(manifest_raw)
    if manifest.get('status') != 'P0_P1_CONSOLIDATED_OBSERVED_HISTORY_EXPORT':
        raise ValueError('Snapshot is not a P0+P1 consolidated export')
    if set(manifest.get('file_sha256', {})) != PAYLOADS:
        raise ValueError('Unexpected manifest payload inventory')
    documents = {}
    for name in sorted(PAYLOADS):
        raw = (folder / name).read_bytes()
        if sha(raw) != manifest['file_sha256'][name]:
            raise ValueError(f'Input fingerprint mismatch: {name}')
        documents[name] = safe_load(raw)
    if (sha((folder / 'prepared-processes.json').read_bytes()) != manifest['prepared_sha256']
            or sha((folder / 'compiled-processes.json').read_bytes()) != manifest['compiled_sha256']):
        raise ValueError('Prepared/compiled fingerprints mismatch')
    audit = documents['consolidation-audit.json']
    if (audit.get('status') != 'P0_P1_CONSOLIDATION_VALIDATED'
            or audit.get('combined_release_versions') != manifest['releases']
            or audit.get('original_processes') != manifest['all_processes']):
        raise ValueError('Consolidation audit and manifest disagree')
    return manifest, documents


def unique_ids(items: list, kind: str, ocid: str) -> list[str]:
    if not isinstance(items, list):
        raise ValueError(f'{kind} is not an array for {ocid}')
    ids = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id']:
            raise ValueError(f'{kind} missing a stable identifier in {ocid}')
        ids.append(item['id'])
    if len(ids) != len(set(ids)):
        raise ValueError(f'{kind} repeated stable identifier in {ocid}')
    return ids


def profile_grains(prepared: list, compiled: list) -> dict:
    """Validate composite keys and relations; return profiling metrics, not spend."""
    if not isinstance(prepared, list) or not isinstance(compiled, list):
        raise ValueError('Expected prepared and compiled process arrays')
    ocids = [r['ocid'] for r in prepared]
    if (ocids != sorted(set(ocids))
            or ocids != [r['ocid'] for r in compiled]):
        raise ValueError('Process population or ordering differs')
    counts = Counter()
    statuses = Counter()
    amounts = Counter()
    refs = Counter()
    for a, b in zip(prepared, compiled):
        ocid = a['ocid']
        c = b['compiled_release']
        if c.get('ocid') != ocid or c.get('tag') != ['compiled']:
            raise ValueError(f'Unexpected compiled process: {ocid}')
        releases = a.get('releases')
        if not isinstance(releases, list) or not releases:
            raise ValueError(f'No release history for {ocid}')
        unique_ids(releases, 'release_events', ocid)
        counts['release_events'] += len(releases)
        if any(x.get('ocid') != ocid for x in releases):
            raise ValueError(f'Release from different OCID: {ocid}')
        tender = c.get('tender') or {}
        if not isinstance(tender, dict):
            raise ValueError(f'Malformed compiled tender: {ocid}')
        lots = tender.get('lots') or []
        awards = c.get('awards') or []
        contracts = c.get('contracts') or []
        parties = c.get('parties') or []
        for kind, items in (('lots', lots), ('awards', awards),
                            ('contracts', contracts), ('parties', parties)):
            unique_ids(items, kind, ocid)
            counts[kind] += len(items)
        award_ids = {r['id'] for r in awards}
        lot_ids = {r['id'] for r in lots}
        statuses[f'tender:{tender.get("status", "unknown")}'] += 1
        if (isinstance(tender.get('value'), dict)
                and isinstance(tender['value'].get('amount'), (int, float))
                and not isinstance(tender['value']['amount'], bool)):
            amounts['processes_with_published_tender_amount'] += 1
        for award in awards:
            statuses[f'award:{award.get("status", "unknown")}'] += 1
            value = award.get('value')
            if (isinstance(value, dict)
                    and isinstance(value.get('amount'), (int, float))
                    and not isinstance(value['amount'], bool)):
                amounts['awards_with_published_amount'] += 1
            suppliers = award.get('suppliers') or []
            supplier_ids = unique_ids(suppliers, 'award_suppliers', ocid)
            counts['award_supplier_links'] += len(supplier_ids)
            # Award-lot relationships are associations, not independent amounts.
            for lot_id in award.get('relatedLots') or []:
                counts['award_lot_links'] += 1
                if lot_id not in lot_ids:
                    refs['award_lot_ids_absent_from_compiled_tender'] += 1
        for contract in contracts:
            statuses[f'contract:{contract.get("status", "unknown")}'] += 1
            value = contract.get('value')
            if (isinstance(value, dict)
                    and isinstance(value.get('amount'), (int, float))
                    and not isinstance(value['amount'], bool)):
                amounts['contracts_with_published_amount'] += 1
            if contract.get('dateSigned'):
                amounts['contracts_with_reported_signature_date'] += 1
            if 'awardID' in contract:
                refs['contract_award_links'] += 1
                if contract['awardID'] not in award_ids:
                    refs['unresolved_contract_award_links'] += 1
        counts['processes'] += 1
    if refs['unresolved_contract_award_links']:
        raise ValueError('Compiled contract references a missing award')
    return {
        'entity_row_counts': dict(sorted(counts.items())),
        'status_row_counts': dict(sorted(statuses.items())),
        'amount_presence': dict(sorted(amounts.items())),
        'relationship_checks': dict(sorted(refs.items())),
        'proposed_grain_keys': {
            'processes': ['ocid'],
            'release_events': ['ocid', 'release_id'],
            'lots': ['ocid', 'lot_id'],
            'awards': ['ocid', 'award_id'],
            'contracts': ['ocid', 'contract_id'],
            'parties': ['ocid', 'party_id'],
            'award_supplier_links': ['ocid', 'award_id', 'supplier_id'],
            'award_lot_links': ['ocid', 'award_id', 'lot_id'],
        },
    }


def plan_snapshot(folder: Path) -> dict:
    manifest, files = verify_snapshot(folder)
    profile = profile_grains(files['prepared-processes.json'], files['compiled-processes.json'])
    if (profile['entity_row_counts']['processes'] != manifest['all_processes']
            or profile['entity_row_counts']['release_events'] != manifest['releases']):
        raise ValueError('Grain totals conflict with verified consolidated manifest')
    return {
        'status': 'OCDS_ANALYTICAL_GRAINS_PLAN_PASS',
        'mode': 'offline-read-only', 'saved': False,
        'source_manifest_sha256': sha((folder / 'manifest.json').read_bytes()),
        'source_compiled_sha256': manifest['compiled_sha256'],
        **profile,
        'policy': [
            'Each process is keyed by OCID, not tender.id or mutable buyer ID.',
            'Release events are historical notice versions, not unique transactions.',
            'One process may have many lots, awards, contracts and suppliers.',
            'Published tender, lot, award and contract amounts occupy different grains.',
            'Amounts and currency are preserved exactly as published; never summed across grains.',
            'Award and contract statuses are retained; neither implies payment.',
            'The 36 targeted review flags and dataset-wide semantic signals remain advisory.',
            'No external dataset, SQLite database, snapshot or cloud data was modified.',
        ],
        'next_step': 'Design typed, source-traceable rows offline before any warehouse load.',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot-dir', type=Path, default=Path(
        'local_sources') / 'reconstructed' / 'p0-p1-consolidated-1')
    args = parser.parse_args()
    try:
        print(json.dumps(plan_snapshot(args.snapshot_dir), indent=2))
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as e:
        parser.exit(1, f'Analytical grain planning failed: {e}\n')


if __name__ == '__main__':
    main()
