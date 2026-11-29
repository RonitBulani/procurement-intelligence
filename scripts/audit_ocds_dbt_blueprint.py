"""Offline static audit of the inactive OCDS v1 dbt blueprint."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from jinja2 import Environment, StrictUndefined
import yaml
from scripts.plan_ocds_dbt_isolation import propose

TABLES = ("processes","release_events","lots","awards","contracts","parties","award_supplier_links","award_lot_links")
MODELS = tuple("stg_ocds_v1_"+x for x in TABLES) + ("int_ocds_v1_award_coverage_by_process","int_ocds_v1_contract_coverage_by_process","fct_ocds_v1_process_observations","fct_ocds_v1_record_quality")
def sha(b): return hashlib.sha256(b).hexdigest()

def fingerprint_matches(raw: bytes, expected: str) -> bool:
    """Verify manifest SHA256 while allowing Git's Windows CRLF checkout.

    The authoritative manifest hashes LF Git content. Windows core.autocrlf
    can change checkout bytes to CRLF without changing meaningful content.
    Accept only exact bytes or the same bytes with CRLF converted to LF.
    No other content changes are accepted.
    """
    if sha(raw) == expected:
        return True
    if b"\r\n" not in raw:
        return False
    return sha(raw.replace(b"\r\n", b"\n")) == expected


def audit(repo=Path("."), blueprint=Path("blueprints/ocds_v1_dbt"),
          candidate=Path("local_sources/analytical_staging/p0-p1-rows-1"),
          snapshot=Path("local_sources/reconstructed/p0-p1-consolidated-1"), verify_data=True):
    repo=repo.resolve()
    folder=(repo/blueprint).resolve()
    if not folder.is_relative_to(repo) or folder.is_relative_to((repo/"models").resolve()):
        raise ValueError("Blueprint is inside active model-paths or outside repo")
    project=yaml.safe_load((repo/"dbt_project.yml").read_text(encoding="utf-8"))
    if project.get("model-paths") != ["models"]:
        raise ValueError("Unexpected model-path configuration")
    manifest_raw=(folder/"manifest.json").read_bytes()
    manifest=json.loads(manifest_raw)
    if manifest.get("status")!="OCDS_V1_INACTIVE_DBT_BLUEPRINT":
        raise ValueError("Wrong blueprint status")
    files={p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    expected={("models/"+x+".sql") for x in MODELS}
    keys=("release_events","lots","awards","contracts","parties","award_supplier_links","award_lot_links")
    custom={("tests/assert_stg_ocds_v1_"+x+"_composite_key.sql") for x in keys}
    custom|={"tests/assert_ocds_v1_award_supplier_fk.sql","tests/assert_ocds_v1_award_lot_fk.sql","tests/assert_ocds_v1_contract_award_fk.sql","tests/assert_ocds_v1_numeric_cast_coverage.sql"}
    expected|=custom|{"models.yml","sources.yml","README.md","manifest.json"}
    if files!=expected or set(manifest.get("file_sha256",{}))!=files-{"manifest.json"}:
        raise ValueError("Blueprint inventory mismatch")
    for name, hash_value in manifest["file_sha256"].items():
        path=(folder/name).resolve()
        if not path.is_relative_to(folder) or not fingerprint_matches(path.read_bytes(), hash_value):
            raise ValueError("Blueprint checksum mismatch: "+name)
    sources=yaml.safe_load((folder/"sources.yml").read_text(encoding="utf-8"))["sources"]
    models=yaml.safe_load((folder/"models.yml").read_text(encoding="utf-8"))["models"]
    if len(sources)!=1 or sources[0]["name"]!="procurement_ocds_v1_landing" or sources[0]["schema"]!="procurement_ocds_landing_sandbox":
        raise ValueError("Unapproved source")
    if [x["name"] for x in sources[0]["tables"]]!=list(TABLES) or {x["name"] for x in models}!=set(MODELS) or len(models)!=12:
        raise ValueError("Unapproved models or tables")
    for model in models:
        ocid=[x for x in model.get("columns",[]) if x.get("name")=="ocid"]
        if len(ocid)!=1 or "not_null" not in ocid[0].get("data_tests",[]):
            raise ValueError("Missing OCID test")
    dependencies={}
    for file in (folder/"models").glob("*.sql"):
        seen_refs=[];seen_sources=[]
        def ref(n): seen_refs.append(n); return "test."+n
        def source(n,t): seen_sources.append((n,t)); return "test."+t
        rendered=Environment(undefined=StrictUndefined).from_string(file.read_text()).render(ref=ref,source=source,config=lambda **kw:"")
        clean="\n".join(x for x in rendered.splitlines() if not x.lstrip().startswith("--"))
        if re.search(r"\b(?:INSERT|UPDATE|DELETE|MERGE|DROP|CREATE|TRUNCATE|SUM)\s*\(?",clean,re.I):
            raise ValueError("Unsafe SQL in "+file.name)
        if not re.search(r"\bSELECT\b",clean,re.I):
            raise ValueError("Missing SELECT in "+file.name)
        if any(n not in MODELS for n in seen_refs) or any(n!="procurement_ocds_v1_landing" or t not in TABLES for n,t in seen_sources):
            raise ValueError("Cross-pipeline model or source reference")
        dependencies[file.stem]=(seen_refs,seen_sources)
    for name in TABLES:
        refs,sources_used=dependencies["stg_ocds_v1_"+name]
        if refs or sources_used!=[("procurement_ocds_v1_landing",name)]:
            raise ValueError("Staging isolation failure")
    for t,columns in {"release_events":"ocid, release_id","lots":"ocid, lot_id","awards":"ocid, award_id","contracts":"ocid, contract_id","parties":"ocid, party_id","award_supplier_links":"ocid, award_id, supplier_id","award_lot_links":"ocid, award_id, lot_id"}.items():
        body=(folder/"tests"/("assert_stg_ocds_v1_"+t+"_composite_key.sql")).read_text()
        if "SELECT "+columns not in body or "GROUP BY "+columns not in body or "HAVING COUNT(*) > 1" not in body:
            raise ValueError("Missing composite uniqueness: "+t)
    cast=(folder/"tests/assert_ocds_v1_numeric_cast_coverage.sql").read_text()
    for tier in ("tender","lot","award","contract"):
        for side in ("net","gross"):
            if "published_"+tier+"_"+side+"_text IS NOT NULL" not in cast or "published_"+tier+"_"+side+"_numeric IS NULL" not in cast:
                raise ValueError("Missing cast coverage: "+tier+" "+side)
    expected_deps={
      "int_ocds_v1_award_coverage_by_process":{"stg_ocds_v1_awards"},
      "int_ocds_v1_contract_coverage_by_process":{"stg_ocds_v1_contracts"},
      "fct_ocds_v1_process_observations":{"stg_ocds_v1_processes","int_ocds_v1_award_coverage_by_process","int_ocds_v1_contract_coverage_by_process"},
      "fct_ocds_v1_record_quality":{"stg_ocds_v1_processes","int_ocds_v1_award_coverage_by_process","int_ocds_v1_contract_coverage_by_process"},
    }
    for name, required in expected_deps.items():
        refs,sources_used=dependencies[name]
        if set(refs)!=required or len(refs)!=len(required) or sources_used:
            raise ValueError("Invalid dependency boundary: "+name)
    data=propose(repo,candidate,snapshot) if verify_data else None
    if data and (data["status"]!="OCDS_DBT_ISOLATION_DESIGN_PASS" or data["proposed_dbt_model_names"]!=list(MODELS)):
        raise ValueError("Isolated warehouse preflight differs")
    return {"status":"OCDS_INACTIVE_DBT_BLUEPRINT_AUDIT_PASS","mode":"offline-read-only","saved":False,"dbt_deployed":False,"models":12,"landing_sources":8,"custom_sql_tests":11,"verified_blueprint_files":len(manifest["file_sha256"]),"candidate_rows_reconciled":data["sample_entity_rows"] if data else None,"source_compiled_sha256":data["source_compiled_sha256"] if data else None,"caveat":"Static validation only; no BigQuery or dbt execution."}
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--repo-root",type=Path,default=Path("."))
    p.add_argument("--blueprint-dir",type=Path,default=Path("blueprints/ocds_v1_dbt"))
    p.add_argument("--candidate-dir",type=Path,default=Path("local_sources/analytical_staging/p0-p1-rows-1"))
    p.add_argument("--snapshot-dir",type=Path,default=Path("local_sources/reconstructed/p0-p1-consolidated-1"))
    a=p.parse_args()
    try: print(json.dumps(audit(a.repo_root,a.blueprint_dir,a.candidate_dir,a.snapshot_dir),indent=2))
    except Exception as exc: p.exit(1,"Blueprint audit failed: "+str(exc)+"\n")
if __name__=="__main__":main()
