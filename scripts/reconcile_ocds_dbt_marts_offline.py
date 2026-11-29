"""Independent offline reference calculations for the OCDS v1 process-level dbt marts.

Consumes hash-verified NDJSON; never invokes dbt or BigQuery. Does not assert
that SQL has executed. Produces process-grain reference fingerprints that a
future sandbox build can compare against the live mart results.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from scripts.plan_ocds_warehouse_landing import plan as warehouse_preflight


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def fingerprint(rows: list[dict]) -> str:
    raw = b"".join((json.dumps(row, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
                   for row in rows)
    return hashlib.sha256(raw).hexdigest()


def count_if(rows: list[dict], test) -> int:
    return sum(bool(test(row)) for row in rows)


def numeric_nominal(row: dict) -> bool:
    value = row["amount_decimal"]
    return value is not None and Decimal(value) in (Decimal(0), Decimal(1))


def mart_reference(tables: dict[str, list[dict]]) -> dict:
    processes = tables["processes"]
    awards = tables["awards"]
    contracts = tables["contracts"]
    process_ids = [p["ocid"] for p in processes]
    if len(process_ids) != len(set(process_ids)):
        raise ValueError("Duplicate OCID in processes")
    process_set = set(process_ids)
    award_groups = defaultdict(list)
    contract_groups = defaultdict(list)
    for row in awards:
        if row["ocid"] not in process_set:
            raise ValueError("Orphan award OCID")
        award_groups[row["ocid"]].append(row)
    for row in contracts:
        if row["ocid"] not in process_set:
            raise ValueError("Orphan contract OCID")
        contract_groups[row["ocid"]].append(row)

    observations = []
    quality = []
    for p in sorted(processes, key=lambda x: x["ocid"]):
        ocid = p["ocid"]
        a = award_groups[ocid]
        c = contract_groups[ocid]
        award_records = len(a)
        active_awards = count_if(a, lambda x: x["status"] == "active")
        pending_awards = count_if(a, lambda x: x["status"] == "pending")
        award_amounts = count_if(a, lambda x: x["amount_decimal"] is not None)
        contract_records = len(c)
        active_contracts = count_if(c, lambda x: x["status"] == "active")
        signed_contracts = count_if(c, lambda x: x["date_signed_utc"] is not None)
        contract_amounts = count_if(c, lambda x: x["amount_decimal"] is not None)
        amended_contracts = count_if(c, lambda x: x["has_reported_amendments"])
        observations.append({
            "ocid": ocid,
            "buyer_id": p["buyer_id"], "buyer_name": p["buyer_name"],
            "tender_id": p["tender_id"], "tender_title": p["title"],
            "tender_status": p["tender_status"],
            "procurement_method": p["procurement_method"],
            "main_procurement_category": p["main_procurement_category"],
            "source_release_versions": p["source_release_versions"],
            "first_available_release_at_utc": p["first_available_release_at_utc"],
            "last_available_release_at_utc": p["last_available_release_at_utc"],
            "published_tender_currency": p["currency"],
            "has_published_tender_net": p["amount_decimal"] is not None,
            "published_tender_net_text": p["amount_decimal"],
            "published_tender_gross_text": p["amount_gross_decimal"],
            "source_file": p["source_file"],
            "source_json_pointer": p["source_json_pointer"],
            "award_records": award_records,
            "active_award_records": active_awards,
            "pending_award_records": pending_awards,
            "awards_with_published_net_amount": award_amounts,
            "contract_records": contract_records,
            "active_contract_records": active_contracts,
            "contracts_with_reported_signature_date": signed_contracts,
            "contracts_with_published_net_amount": contract_amounts,
            "contracts_with_reported_amendments": amended_contracts,
        })
        quality.append({
            "ocid": ocid, "tender_status": p["tender_status"],
            "is_latest_compiled_buyer_missing": p["buyer_id"] is None,
            "is_top_level_classification_missing": p["top_level_classification_id"] is None,
            "only_one_available_release": p["source_release_versions"] == 1,
            "award_records": award_records,
            "pending_award_records": pending_awards,
            "awards_without_published_net_amount": award_records - award_amounts,
            "awards_with_zero_or_nominal_one_net": count_if(a, numeric_nominal),
            "awards_with_numeric_cast_issue": 0,
            "contract_records": contract_records,
            "contracts_without_published_net_amount": contract_records - contract_amounts,
            "contracts_with_zero_or_nominal_one_net": count_if(c, numeric_nominal),
            "contracts_with_numeric_cast_issue": 0,
            "contracts_with_reported_amendments": amended_contracts,
            "source_file": p["source_file"],
            "source_json_pointer": p["source_json_pointer"],
        })
    metrics = {
        "processes": len(processes),
        "award_records": sum(x["award_records"] for x in observations),
        "pending_award_records": sum(x["pending_award_records"] for x in observations),
        "active_award_records": sum(x["active_award_records"] for x in observations),
        "awards_with_published_net_amount": sum(x["awards_with_published_net_amount"] for x in observations),
        "contracts": sum(x["contract_records"] for x in observations),
        "active_contract_records": sum(x["active_contract_records"] for x in observations),
        "contracts_with_reported_signature_date": sum(x["contracts_with_reported_signature_date"] for x in observations),
        "contracts_with_published_net_amount": sum(x["contracts_with_published_net_amount"] for x in observations),
        "contracts_with_reported_amendments": sum(x["contracts_with_reported_amendments"] for x in observations),
        "buyer_missing_processes": count_if(quality, lambda q: q["is_latest_compiled_buyer_missing"]),
        "top_level_classification_missing_processes": count_if(quality, lambda q: q["is_top_level_classification_missing"]),
        "single_release_processes": count_if(quality, lambda q: q["only_one_available_release"]),
        "tender_status_process_counts": dict(sorted(Counter(p["tender_status"] or "unknown" for p in processes).items())),
    }
    if metrics["award_records"] != len(awards) or metrics["contracts"] != len(contracts):
        raise ValueError("Reference mart incorrectly multiplies records")
    return {"process_observations": observations, "record_quality": quality,
            "summary": metrics}


def reconcile(candidate: Path, snapshot: Path) -> dict:
    verified = warehouse_preflight(candidate, snapshot)
    if verified["status"] != "OCDS_WAREHOUSE_LANDING_PREFLIGHT_PASS":
        raise ValueError("Warehouse landing checks have not passed")
    tables = {name: read_rows(candidate / (name + ".jsonl")) for name in
              ("processes", "awards", "contracts")}
    reference = mart_reference(tables)
    summary = reference["summary"]
    if (summary["processes"] != verified["row_counts"]["processes"]
            or summary["award_records"] != verified["row_counts"]["awards"]
            or summary["contracts"] != verified["row_counts"]["contracts"]):
        raise ValueError("Reference marts disagree with verified landing grain")
    if verified["numeric_values_requiring_rounding_or_out_of_range"]:
        raise ValueError("Cannot produce numeric-safe mart reference")
    return {
        "status": "OCDS_OFFLINE_MART_REFERENCE_PASS", "mode": "offline-read-only",
        "saved": False, "cloud_changes": False, "sql_executed": False,
        "candidate_manifest_sha256": verified["candidate_manifest_sha256"],
        "source_compiled_sha256": verified["source_compiled_sha256"],
        "expected_process_observation_rows": len(reference["process_observations"]),
        "expected_record_quality_rows": len(reference["record_quality"]),
        "expected_process_observation_sha256": fingerprint(reference["process_observations"]),
        "expected_record_quality_sha256": fingerprint(reference["record_quality"]),
        "reference_metrics": summary,
        "caveat": "Python reference only; it does not prove BigQuery SQL executes or produces these results. No published monetary values are treated as spend."
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, default=Path(
        "local_sources/analytical_staging/p0-p1-rows-1"))
    parser.add_argument("--snapshot-dir", type=Path, default=Path(
        "local_sources/reconstructed/p0-p1-consolidated-1"))
    opts = parser.parse_args()
    try:
        print(json.dumps(reconcile(opts.candidate_dir, opts.snapshot_dir), indent=2))
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Offline mart reconciliation failed: {exc}\n")


if __name__ == "__main__":
    main()
