"""Read-only BigQuery landing compatibility preflight for immutable OCDS NDJSON.

Verifies candidate SHA-256 hashes, eight table keys/types/relationships,
source pointers against P0+P1, and NUMERIC cast eligibility. Prints an
isolated landing schema plan. Never connects to BigQuery.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

EXPECTED = ('processes', 'release_events', 'lots', 'awards', 'contracts', 'parties',
            'award_supplier_links', 'award_lot_links')
NUMERIC_MAX = Decimal('9'*29 + '.' + '9'*9)
BQ_TYPES = {'string':'STRING','string_nullable':'STRING',
            'decimal_string_nullable':'STRING','timestamp_utc':'TIMESTAMP',
            'timestamp_utc_nullable':'TIMESTAMP','integer':'INT64',
            'boolean':'BOOL','array_string':'STRING'}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def parse(raw):
    def reject(v): raise ValueError('Nonstandard numeric JSON constant: ' + v)
    obj=json.loads(raw, parse_constant=reject)
    json.dumps(obj, allow_nan=False)
    return obj


def check_bq_numeric(text):
    if text is None: return True
    try: value=Decimal(text)
    except (InvalidOperation, TypeError): return False
    if not value.is_finite() or value.copy_abs()>NUMERIC_MAX: return False
    # Avoid Decimal's default precision rounding large valid numbers.
    with localcontext() as context:
        context.prec = 100
        return value == value.quantize(Decimal('0.000000001'))


def table_schema(spec):
    entries=[]
    for field, kind in spec['columns'].items():
        if kind not in BQ_TYPES: raise ValueError('Unknown logical type: '+kind)
        entries.append({'name':field,'type':BQ_TYPES[kind],
                        'mode':'REPEATED' if kind=='array_string'
                        else 'REQUIRED' if kind in ('string','integer','boolean','timestamp_utc')
                        else 'NULLABLE'})
    return entries


def check_value(value, kind):
    if kind=='string': return isinstance(value,str)
    if kind=='string_nullable':return value is None or isinstance(value,str)
    if kind=='boolean':return type(value) is bool
    if kind=='integer':return type(value) is int and value>=0
    if kind=='array_string':return isinstance(value,list) and all(isinstance(x,str) for x in value)
    if kind=='decimal_string_nullable':
        if value is None:return True
        try: x=Decimal(value)
        except (InvalidOperation, TypeError):return False
        return isinstance(value,str) and x.is_finite() and format(x,'f')==value
    if kind in ('timestamp_utc','timestamp_utc_nullable'):
        if value is None:return kind.endswith('nullable')
        if not isinstance(value,str) or not value.endswith('Z'):return False
        from datetime import datetime
        try: d=datetime.fromisoformat(value.replace('Z','+00:00'))
        except ValueError:return False
        return d.tzinfo is not None and d.utcoffset().total_seconds()==0
    raise ValueError('Unsupported type: '+kind)


def resolve(doc,pointer):
    item=doc
    if not isinstance(pointer,str) or not pointer.startswith('/'):
        raise ValueError('Non-absolute pointer')
    for token in pointer.split('/')[1:]:
        part=token.replace('~1','/').replace('~0','~')
        item=item[int(part)] if isinstance(item,list) else item[part]
    return item


def plan(candidate:Path, snapshot:Path):
    manifest_bytes=(candidate/'manifest.json').read_bytes()
    m=parse(manifest_bytes)
    if m.get('status')!='OCDS_ANALYTICAL_ROWS_CANDIDATE_MANIFEST':
        raise ValueError('Unexpected staging manifest status')
    expected_files={t+'.jsonl' for t in EXPECTED}|{'candidate-audit.json','logical-schema.json'}
    if set(m.get('file_sha256',{}))!=expected_files:
        raise ValueError('Unexpected candidate file inventory')
    blobs={}
    for filename,expected_hash in m['file_sha256'].items():
        raw=(candidate/filename).read_bytes()
        if digest(raw)!=expected_hash: raise ValueError('Fingerprint mismatch: '+filename)
        blobs[filename]=raw
    audit=parse(blobs['candidate-audit.json'])
    spec=parse(blobs['logical-schema.json'])
    if audit['status']!='OCDS_ANALYTICAL_ROWS_CANDIDATE_VALIDATED' or set(spec['tables'])!=set(EXPECTED):
        raise ValueError('Candidate audit/schema mismatch')
    source_m_bytes=(snapshot/'manifest.json').read_bytes()
    source_m=parse(source_m_bytes)
    if (source_m['status']!='P0_P1_CONSOLIDATED_OBSERVED_HISTORY_EXPORT'
            or digest(source_m_bytes)!=m['source_snapshot_manifest_sha256']
            or source_m['compiled_sha256']!=m['source_compiled_sha256']
            or audit['source_snapshot_manifest_sha256']!=m['source_snapshot_manifest_sha256']):
        raise ValueError('Source snapshot lineage mismatch')
    originals={}
    for filename in ('prepared-processes.json','compiled-processes.json'):
        raw=(snapshot/filename).read_bytes()
        if digest(raw)!=source_m['file_sha256'][filename]:
            raise ValueError('Source file fingerprint mismatch: '+filename)
        originals[filename]=parse(raw)
    data={};money_count=0;outlier=[]; currency=Counter();schema_out={}
    for name in EXPECTED:
        s=spec['tables'][name]
        schema_out[name]=table_schema(s)
        recs=[parse(line) for line in blobs[name+'.jsonl'].splitlines()]
        if len(recs)!=audit['table_row_counts'][name]:raise ValueError('Row count mismatch: '+name)
        seen=set()
        for row in recs:
            if set(row)!=set(s['columns']):raise ValueError('Field drift: '+name)
            for column,kind in s['columns'].items():
                if not check_value(row[column],kind):raise ValueError('Invalid field type: '+name+'.'+column)
            key=tuple(row[k] for k in s['key'])
            if any(not x for x in key) or key in seen:raise ValueError('Duplicate/blank key: '+name)
            seen.add(key)
            doc=originals[row['source_file']]
            try: resolved=resolve(doc,row['source_json_pointer'])
            except (KeyError,IndexError,TypeError,ValueError) as e:raise ValueError('Bad source pointer: '+name) from e
            if name == 'award_lot_links':
                if resolved != row['lot_id']:
                    raise ValueError('Award/lot source pointer identity mismatch')
            elif not isinstance(resolved, dict):
                raise ValueError('Source pointer target incorrect: '+name)
            else:
                field={'processes':'ocid','release_events':'release_id',
                       'lots':'lot_id','awards':'award_id','contracts':'contract_id',
                       'parties':'party_id','award_supplier_links':'supplier_id'}[name]
                if resolved.get('ocid' if name=='processes' else 'id') != row[field]:
                    raise ValueError('Source pointer identity mismatch: '+name)
                if name == 'release_events' and resolved.get('tag') != row['tags']:
                    raise ValueError('Release tags differ from source')
                source_money=(resolved.get('tender') or {}).get('value') if name=='processes' else resolved.get('value')
                if name in ('processes','lots','awards','contracts'):
                    source_money=source_money or {}
                    for col,srcfield in [('amount_decimal','amount'),('amount_gross_decimal','amountGross')]:
                        published=source_money.get(srcfield)
                        observed=row[col]
                        if (published is None) != (observed is None):
                            raise ValueError('Published numeric presence changed: '+name)
                        if published is not None and Decimal(str(published)) != Decimal(observed):
                            raise ValueError('Published numeric value changed: '+name)
                    if source_money.get('currency') != row['currency']:
                        raise ValueError('Published currency changed: '+name)
            for col in ('amount_decimal','amount_gross_decimal'):
                if col not in row or row[col] is None:continue
                money_count+=1
                if not check_bq_numeric(row[col]):outlier.append({'table':name,'key':key,'column':col})
            if row.get('currency'):currency[(name,row['currency'])]+=1
        data[name]=recs
    def ids(table,fields):return {tuple(r[x] for x in fields) for r in data[table]}
    process=ids('processes',('ocid',));awards=ids('awards',('ocid','award_id'));lots=ids('lots',('ocid','lot_id'));parties=ids('parties',('ocid','party_id'))
    for name in EXPECTED[1:]:
        if any((r['ocid'],) not in process for r in data[name]):
            raise ValueError('Orphan process in '+name)
    for name,parent,fields,pk in [
        ('award_lot_links',awards,('ocid','award_id'),'award'),
        ('award_lot_links',lots,('ocid','lot_id'),'lot'),
        ('award_supplier_links',awards,('ocid','award_id'),'award'),
        ('award_supplier_links',parties,('ocid','supplier_id'),'supplier')]:
        if any(tuple(r[k] for k in fields) not in parent for r in data[name]):
            raise ValueError('Orphan '+pk+' reference in '+name)
    if any((r['ocid'],r['award_id']) not in awards for r in data['contracts'] if r['award_id'] is not None):
        raise ValueError('Orphan contract award')
    if outlier:raise ValueError('NUMERIC casting outliers require quarantining')
    return {'status':'OCDS_WAREHOUSE_LANDING_PREFLIGHT_PASS','mode':'offline-read-only','saved':False,
            'candidate_manifest_sha256':digest(manifest_bytes),'source_compiled_sha256':m['source_compiled_sha256'],
            'row_counts':{n:len(data[n]) for n in EXPECTED},
            'total_rows':sum(map(len,data.values())),
            'non_null_published_monetary_values':money_count,
            'numeric_values_requiring_rounding_or_out_of_range':len(outlier),
            'currency_observations_by_table':{t:{c:v for (tt,c),v in currency.items() if tt==t} for t in ('processes','lots','awards','contracts')},
            'landing_schema':schema_out,
            'policy':['Isolated new landing tables only; existing 2025 models and dashboards are not touched.',
                      'Landing monetary decimals stay STRING until explicitly validated typed models.',
                      'No monetary fields are evidence of paid expenditure or additive across grains.',
                      'Physical BigQuery load, permissions, costs and dbt changes require separate approval.']}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--candidate-dir',type=Path,default=Path('local_sources/analytical_staging/p0-p1-rows-1'))
    p.add_argument('--snapshot-dir',type=Path,default=Path('local_sources/reconstructed/p0-p1-consolidated-1'))
    args=p.parse_args()
    try:print(json.dumps(plan(args.candidate_dir,args.snapshot_dir),indent=2))
    except (ValueError,KeyError,OSError,TypeError,json.JSONDecodeError) as e:p.exit(1,'Warehouse landing preflight failed: '+str(e)+'\n')
if __name__=='__main__':main()
