"""Execute narrowly adapted OCDS v1 dbt SQL in an in-memory SQLite rehearsal.

NOT a BigQuery compile or build. The immutable input and inactive blueprint
are integrity-checked before any SQL; no cloud, disk DB or source writes.
"""
from __future__ import annotations
import argparse
import json
import re
import sqlite3
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from jinja2 import Environment, StrictUndefined
from scripts.audit_ocds_dbt_blueprint import audit as audit_blueprint
from scripts.plan_ocds_warehouse_landing import plan as preflight
from scripts.reconcile_ocds_dbt_marts_offline import fingerprint, mart_reference, read_rows

TABLES=("processes","release_events","lots","awards","contracts","parties","award_supplier_links","award_lot_links")
MODEL_ORDER=tuple("stg_ocds_v1_"+x for x in TABLES)+(
    "int_ocds_v1_award_coverage_by_process","int_ocds_v1_contract_coverage_by_process",
    "fct_ocds_v1_process_observations","fct_ocds_v1_record_quality")
SAFE_CAST=re.compile(r"\bSAFE_CAST\s*\(\s*([A-Za-z_][A-Za-z_0-9.]*)\s+AS\s+NUMERIC\s*\)",re.I)
IDENTIFIER=re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")
BOOL_COLUMNS={
 "fct_ocds_v1_process_observations":{"has_published_tender_net"},
 "fct_ocds_v1_record_quality":{"is_latest_compiled_buyer_missing","is_top_level_classification_missing","only_one_available_release"},
}

def ident(value):
    if not isinstance(value,str) or not IDENTIFIER.fullmatch(value):
        raise ValueError("Unsafe SQL identifier")
    return '"'+value+'"'

class CountIf:
    def __init__(self):self.count=0
    def step(self,value):self.count+=bool(value)
    def finalize(self):return self.count

def safe_numeric(value):
    if value is None:return None
    try:number=Decimal(str(value))
    except (InvalidOperation,TypeError):return None
    if not number.is_finite():return None
    # Only zero/one comparison is used for these columns. BigQuery precision
    # and scale are separately checked against the verified source.
    return float(number)

def adapt_bigquery(sql):
    transformed=SAFE_CAST.sub(r"SAFE_NUMERIC(\1)",sql)
    if re.search(r"\bSAFE_CAST\s*\(",transformed,re.I):
        raise ValueError("Unsupported SAFE_CAST expression; no approximation allowed")
    if re.search(r"\b(?:ARRAY_AGG|QUALIFY|UNNEST|STRUCT|PARSE_DATE|SAFE_DIVIDE)\s*\(?",transformed,re.I):
        raise ValueError("Unreviewed BigQuery-only construct")
    if re.search(r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|MERGE|TRUNCATE)\b",transformed,re.I):
        raise ValueError("SQL rehearsal accepts read-only statements only")
    return transformed

def render_sql(path):
    def source(name,table):
        if name!="procurement_ocds_v1_landing" or table not in TABLES:
            raise ValueError("SQL refers to a non-isolated source")
        return ident("landing_"+table)
    def ref(name):
        if name not in MODEL_ORDER:raise ValueError("SQL refers to an unapproved model")
        return ident(name)
    rendered=Environment(undefined=StrictUndefined).from_string(
        path.read_text(encoding="utf-8")).render(
            source=source,ref=ref,config=lambda **kwargs:"")
    return adapt_bigquery(rendered)

def connect_in_memory():
    db=sqlite3.connect(":memory:")
    db.row_factory=sqlite3.Row
    db.create_aggregate("COUNTIF",1,CountIf)
    db.create_function("SAFE_NUMERIC",1,safe_numeric)
    return db

def load_tables(db,candidate):
    spec=json.loads((candidate/"logical-schema.json").read_bytes())
    counts={}
    for table in TABLES:
        columns=spec["tables"][table]["columns"]
        sql_types={k:("INTEGER" if typ in ("integer","boolean") else "TEXT")
                   for k,typ in columns.items()}
        db.execute(f"CREATE TABLE {ident('landing_'+table)} ("+
            ", ".join(f"{ident(k)} {typ}" for k,typ in sql_types.items())+")")
        rows=read_rows(candidate/(table+".jsonl"))
        insert=(f"INSERT INTO {ident('landing_'+table)} ("+
            ", ".join(ident(k) for k in columns)+") VALUES ("+
            ", ".join("?" for _ in columns)+")")
        def transform(v,kind):
            if kind=="array_string":return json.dumps(v,separators=(",",":"))
            if kind=="boolean":return None if v is None else int(v)
            return v
        db.executemany(insert,[
            tuple(transform(row[k],kind) for k,kind in columns.items())
            for row in rows])
        counts[table]=len(rows)
    return counts

def execute_models_and_tests(db,blueprint):
    model_counts={}
    for name in MODEL_ORDER:
        sql=render_sql(blueprint/"models"/(name+".sql"))
        if not re.search(r"\bSELECT\b",sql,re.I):raise ValueError("Model missing SELECT: "+name)
        db.execute(f"CREATE TEMP VIEW {ident(name)} AS {sql}")
        model_counts[name]=db.execute(f"SELECT COUNT(*) FROM {ident(name)}").fetchone()[0]
    tests=[]
    for path in sorted((blueprint/"tests").glob("*.sql")):
        sql=render_sql(path)
        failures=db.execute(f"SELECT COUNT(*) FROM ({sql})").fetchone()[0]
        if failures:raise ValueError(f"Singular SQL test {path.name} failed for {failures} rows")
        tests.append(path.stem)
    if len(tests)!=11:raise ValueError("Did not execute all 11 reviewed SQL tests")
    return model_counts,tests

def compare_marts(db,candidate):
    reference=mart_reference({
        name:read_rows(candidate/(name+".jsonl"))
        for name in ("processes","awards","contracts")})
    result={}
    for table,label in (("fct_ocds_v1_process_observations","process_observations"),
                        ("fct_ocds_v1_record_quality","record_quality")):
        actual=[dict(row) for row in db.execute(
            f"SELECT * FROM {ident(table)} ORDER BY ocid").fetchall()]
        for row in actual:
            for column in BOOL_COLUMNS[table]:
                row[column]=bool(row[column]) if row[column] is not None else None
        intended=reference[label]
        if len(actual)!=len(intended):raise ValueError("Mart row-count mismatch: "+table)
        for real,expected in zip(actual,intended):
            if real!=expected:
                differences={k:(real.get(k),expected.get(k))
                             for k in sorted(set(real)|set(expected))
                             if real.get(k)!=expected.get(k)}
                raise ValueError(f"SQL/reference mismatch in {table} OCID {expected['ocid']}: {str(differences)[:750]}")
        result[label]=fingerprint(actual)
        if result[label]!=fingerprint(intended):
            raise ValueError("Reference fingerprint mismatch: "+label)
    return result,reference["summary"]

def rehearse(repo,blueprint,candidate,snapshot):
    repo=repo.resolve()
    folder=(repo/blueprint).resolve()
    static=audit_blueprint(repo,blueprint,candidate,snapshot)
    landing=preflight(candidate,snapshot)
    if static["status"]!="OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS" or landing["status"]!="OCDS_WAREHOUSE_LANDING_PREFLIGHT_PASS":
        raise ValueError("Required blueprint/landing checks did not pass")
    with closing(connect_in_memory()) as db:
        counts=load_tables(db,candidate)
        if counts!=landing["row_counts"]:raise ValueError("Landing row-count conflict")
        model_counts,tests=execute_models_and_tests(db,folder)
        fingerprints,metrics=compare_marts(db,candidate)
    return {"status":"OCDS_SQLITE_LOGIC_REHEARSAL_PASS",
            "mode":"offline-sqlite-in-memory","saved":False,"cloud_changes":False,
            "bigquery_sql_executed":False,
            "candidate_manifest_sha256":landing["candidate_manifest_sha256"],
            "source_compiled_sha256":landing["source_compiled_sha256"],
            "landing_row_counts":counts,"model_row_counts":model_counts,
            "singular_sql_tests_passed":len(tests),
            "rehearsed_python_equivalent_mart_sha256":fingerprints,
            "reference_metrics":metrics,
            "limitations":"SQLite executes narrowly adapted BigQuery SQL; not BigQuery compilation, execution, type equivalence or approval to deploy."}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root",type=Path,default=Path("."))
    parser.add_argument("--blueprint",type=Path,default=Path("blueprints/ocds_v1_dbt"))
    parser.add_argument("--candidate",type=Path,default=Path("local_sources/analytical_staging/p0-p1-rows-1"))
    parser.add_argument("--snapshot",type=Path,default=Path("local_sources/reconstructed/p0-p1-consolidated-1"))
    args=parser.parse_args()
    try:print(json.dumps(rehearse(args.repo_root,args.blueprint,args.candidate,args.snapshot),indent=2))
    except (ValueError,sqlite3.Error,KeyError,OSError,TypeError,json.JSONDecodeError) as exc:
        parser.exit(1,"Offline SQLite rehearsal failed: "+str(exc)+"\n")
if __name__=="__main__":main()
