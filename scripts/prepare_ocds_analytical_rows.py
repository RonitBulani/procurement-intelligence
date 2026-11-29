"""Project a verified P0+P1 snapshot into grain-safe, source-traceable NDJSON.

Dry-run by default; --execute writes a fresh immutable local staging directory.
Does not change original sources, the consolidated snapshot, SQLite or cloud.
No published amount in this candidate is interpreted as paid expenditure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from scripts.plan_ocds_analytical_grains import profile_grains, verify_snapshot


TABLES = (
    "processes", "release_events", "lots", "awards", "contracts",
    "parties", "award_supplier_links", "award_lot_links",
)
KEYS = {
    "processes": ("ocid",),
    "release_events": ("ocid", "release_id"),
    "lots": ("ocid", "lot_id"),
    "awards": ("ocid", "award_id"),
    "contracts": ("ocid", "contract_id"),
    "parties": ("ocid", "party_id"),
    "award_supplier_links": ("ocid", "award_id", "supplier_id"),
    "award_lot_links": ("ocid", "award_id", "lot_id"),
}


def stable_json(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def iso_utc(value, label):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Invalid {label}: {value}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"Timezone absent from {label}: {value}")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def decimal_string(value, label):
    """Decimal representation of the *verified JSON value*, not missing source precision."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a JSON number")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value at {label}") from exc
    if not number.is_finite():
        raise ValueError(f"Nonfinite numeric value at {label}")
    return format(number, "f")


def money_fields(value, pointer):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError(f"Expected value object at {pointer}")
    currency = value.get("currency")
    if currency is not None and not isinstance(currency, str):
        raise ValueError(f"Invalid currency at {pointer}")
    return {
        "amount_decimal": decimal_string(value.get("amount"), pointer + "/amount"),
        "amount_gross_decimal": decimal_string(
            value.get("amountGross"), pointer + "/amountGross"
        ),
        "currency": currency,
    }


def optional_text(value, name):
    if value is not None and not isinstance(value, str):
        raise ValueError(f"Expected string for {name}")
    return value


def logical_schema():
    """Portable field contract; warehouse NUMERIC casts are separate future work."""
    shared = {"source_file": "string", "source_json_pointer": "string"}
    money = {
        "amount_decimal": "decimal_string_nullable",
        "amount_gross_decimal": "decimal_string_nullable",
        "currency": "string_nullable",
        "value_kind": "string",
    }
    tables = {
        "processes": {
            "ocid": "string",
            "buyer_id": "string_nullable",
            "buyer_name": "string_nullable",
            "tender_id": "string_nullable",
            "title": "string_nullable",
            "tender_status": "string_nullable",
            "procurement_method": "string_nullable",
            "main_procurement_category": "string_nullable",
            "top_level_classification_scheme": "string_nullable",
            "top_level_classification_id": "string_nullable",
            "source_release_versions": "integer",
            "first_available_release_at_utc": "timestamp_utc",
            "last_available_release_at_utc": "timestamp_utc",
            **money, **shared,
        },
        "release_events": {
            "ocid": "string", "release_id": "string",
            "published_at_utc": "timestamp_utc",
            "tags": "array_string", **shared,
        },
        "lots": {
            "ocid": "string", "lot_id": "string",
            "title": "string_nullable", "status": "string_nullable",
            **money, **shared,
        },
        "awards": {
            "ocid": "string", "award_id": "string",
            "title": "string_nullable", "status": "string_nullable",
            "award_date_utc": "timestamp_utc_nullable",
            **money, **shared,
        },
        "contracts": {
            "ocid": "string", "contract_id": "string",
            "award_id": "string_nullable", "title": "string_nullable",
            "status": "string_nullable",
            "date_signed_utc": "timestamp_utc_nullable",
            "has_reported_amendments": "boolean",
            **money, **shared,
        },
        "parties": {
            "ocid": "string", "party_id": "string",
            "name": "string_nullable", "roles": "array_string", **shared,
        },
        "award_supplier_links": {
            "ocid": "string", "award_id": "string",
            "supplier_id": "string", **shared,
        },
        "award_lot_links": {
            "ocid": "string", "award_id": "string",
            "lot_id": "string", **shared,
        },
    }
    return {
        "schema_version": 1,
        "tables": {
            name: {"key": list(KEYS[name]), "columns": tables[name]}
            for name in TABLES
        },
        "type_policy": {
            "decimal_string_nullable":
                "Published source amount encoded as nullable decimal string; cast separately",
            "timestamp_utc": "UTC ISO-8601 string validated from timezone-aware input",
            "timestamp_utc_nullable": "Nullable UTC ISO-8601 string",
            "array_string": "Array of strings",
            "string": "Non-null string",
            "string_nullable": "Nullable string",
            "integer": "Non-negative integer",
            "boolean": "Boolean",
        },
        "source_policy": (
            "Source pointers refer to the verified DERIVED compiled or prepared snapshot "
            "and do not identify a unique publisher notice for each compiled field. "
            "Amounts do not measure actual public expenditure."
        ),
    }


def verify_row_contract(rows):
    spec = logical_schema()["tables"]
    if set(rows) != set(spec):
        raise ValueError("Projected tables disagree with logical schema")
    for table, records in rows.items():
        columns = spec[table]["columns"]
        for row in records:
            if set(row) != set(columns):
                raise ValueError(f"Field inventory drift in {table}")
            for key, typ in columns.items():
                value = row[key]
                if typ == "string":
                    good = isinstance(value, str)
                elif typ == "string_nullable":
                    good = value is None or isinstance(value, str)
                elif typ == "integer":
                    good = isinstance(value, int) and not isinstance(value, bool) and value >= 0
                elif typ == "boolean":
                    good = isinstance(value, bool)
                elif typ == "array_string":
                    good = isinstance(value, list) and all(
                        isinstance(x, str) for x in value)
                elif typ in ("timestamp_utc", "timestamp_utc_nullable"):
                    good = value is None and typ.endswith("_nullable")
                    if value is not None and isinstance(value, str) and value.endswith("Z"):
                        good = iso_utc(value, key) == value
                elif typ == "decimal_string_nullable":
                    good = value is None
                    if isinstance(value, str):
                        try:
                            number = Decimal(value)
                            good = number.is_finite() and format(number, "f") == value
                        except InvalidOperation:
                            good = False
                else:
                    raise ValueError(f"Unknown logical field type: {typ}")
                if not good:
                    raise ValueError(f"Invalid projected type for {table}.{key}: {typ}")
            if any(not row[k] for k in KEYS[table]):
                raise ValueError(f"Empty composite key in {table}")


def project_rows(prepared, compiled):
    """Reconcile source entity grains and derive strict typed logical rows."""
    profile = profile_grains(prepared, compiled)
    rows = {name: [] for name in TABLES}
    for i, (observed, process_row) in enumerate(zip(prepared, compiled)):
        ocid = observed["ocid"]
        current = process_row["compiled_release"]
        cp, pp = f"/{i}/compiled_release", f"/{i}/releases"
        tender = current.get("tender") or {}
        buyer = current.get("buyer") or {}
        if not isinstance(tender, dict) or not isinstance(buyer, dict):
            raise ValueError(f"Malformed buyer/tender in {ocid}")
        classification = tender.get("classification") or {}
        if not isinstance(classification, dict):
            raise ValueError(f"Malformed classification in {ocid}")
        dates = []
        for j, release in enumerate(observed["releases"]):
            ptr = pp + f"/{j}"
            instant = iso_utc(release.get("date"), ptr + "/date")
            if instant is None:
                raise ValueError(f"Release missing date in {ocid}")
            tags = release.get("tag")
            if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                raise ValueError(f"Malformed release tags in {ocid}")
            dates.append(instant)
            rows["release_events"].append({
                "ocid": ocid,
                "release_id": release["id"],
                "published_at_utc": instant,
                "tags": tags,
                "source_json_pointer": ptr,
            })
        rows["processes"].append({
            "ocid": ocid,
            "buyer_id": optional_text(buyer.get("id"), "buyer.id"),
            "buyer_name": optional_text(buyer.get("name"), "buyer.name"),
            "tender_id": optional_text(tender.get("id"), "tender.id"),
            "title": optional_text(tender.get("title"), "tender.title"),
            "tender_status": optional_text(tender.get("status"), "tender.status"),
            "procurement_method": optional_text(tender.get("procurementMethod"), "procurementMethod"),
            "main_procurement_category": optional_text(tender.get("mainProcurementCategory"), "mainProcurementCategory"),
            "top_level_classification_scheme": optional_text(classification.get("scheme"), "classification.scheme"),
            "top_level_classification_id": optional_text(classification.get("id"), "classification.id"),
            "source_release_versions": len(dates),
            "first_available_release_at_utc": min(dates),
            "last_available_release_at_utc": max(dates),
            **money_fields(tender.get("value"), cp + "/tender/value"),
            "value_kind": "published_tender_value_not_spend",
            "source_json_pointer": cp,
        })
        for j, lot in enumerate(tender.get("lots") or []):
            ptr = cp + f"/tender/lots/{j}"
            rows["lots"].append({
                "ocid": ocid,
                "lot_id": lot["id"],
                "title": optional_text(lot.get("title"), "lot.title"),
                "status": optional_text(lot.get("status"), "lot.status"),
                **money_fields(lot.get("value"), ptr + "/value"),
                "value_kind": "published_lot_value_not_spend",
                "source_json_pointer": ptr,
            })
        for j, award in enumerate(current.get("awards") or []):
            ptr = cp + f"/awards/{j}"
            rows["awards"].append({
                "ocid": ocid,
                "award_id": award["id"],
                "title": optional_text(award.get("title"), "award.title"),
                "status": optional_text(award.get("status"), "award.status"),
                "award_date_utc": iso_utc(award.get("date"), ptr + "/date"),
                **money_fields(award.get("value"), ptr + "/value"),
                "value_kind": "published_award_value_not_spend",
                "source_json_pointer": ptr,
            })
            for k, supplier in enumerate(award.get("suppliers") or []):
                rows["award_supplier_links"].append({
                    "ocid": ocid, "award_id": award["id"],
                    "supplier_id": supplier["id"],
                    "source_json_pointer": ptr + f"/suppliers/{k}",
                })
            for k, lot_id in enumerate(award.get("relatedLots") or []):
                if not isinstance(lot_id, str):
                    raise ValueError(f"Invalid award-lot link in {ocid}")
                rows["award_lot_links"].append({
                    "ocid": ocid, "award_id": award["id"],
                    "lot_id": lot_id,
                    "source_json_pointer": ptr + f"/relatedLots/{k}",
                })
        for j, contract in enumerate(current.get("contracts") or []):
            ptr = cp + f"/contracts/{j}"
            rows["contracts"].append({
                "ocid": ocid,
                "contract_id": contract["id"],
                "award_id": optional_text(contract.get("awardID"), "contract.awardID"),
                "title": optional_text(contract.get("title"), "contract.title"),
                "status": optional_text(contract.get("status"), "contract.status"),
                "date_signed_utc": iso_utc(contract.get("dateSigned"), ptr + "/dateSigned"),
                "has_reported_amendments": bool(contract.get("amendments")),
                **money_fields(contract.get("value"), ptr + "/value"),
                "value_kind": "published_contract_value_not_spend",
                "source_json_pointer": ptr,
            })
        for j, party in enumerate(current.get("parties") or []):
            ptr = cp + f"/parties/{j}"
            roles = party.get("roles") or []
            if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
                raise ValueError(f"Malformed party roles in {ocid}")
            rows["parties"].append({
                "ocid": ocid, "party_id": party["id"],
                "name": optional_text(party.get("name"), "party.name"),
                "roles": roles,
                "source_json_pointer": ptr,
            })

    for name in TABLES:
        filename = "prepared-processes.json" if name == "release_events" else "compiled-processes.json"
        for row in rows[name]:
            row["source_file"] = filename
        rows[name].sort(key=lambda row: tuple(row[k] for k in KEYS[name]))
        keys = [tuple(r[k] for k in KEYS[name]) for r in rows[name]]
        if len(keys) != len(set(keys)):
            raise ValueError(f"Duplicate composite key in {name}")
        if len(rows[name]) != profile["entity_row_counts"].get(name, 0):
            raise ValueError(f"Entity count disagrees with compiled profile: {name}")
    verify_row_contract(rows)
    parties = {(r["ocid"], r["party_id"]) for r in rows["parties"]}
    lots = {(r["ocid"], r["lot_id"]) for r in rows["lots"]}
    if any((r["ocid"], r["supplier_id"]) not in parties
           for r in rows["award_supplier_links"]):
        raise ValueError("Award supplier is absent from compiled parties")
    if any((r["ocid"], r["lot_id"]) not in lots for r in rows["award_lot_links"]):
        raise ValueError("Related award lot is absent from compiled tender")
    return rows, profile


def make_candidate(snapshot: Path, output: Path, execute: bool = False):
    if output.exists():
        raise ValueError(f"Refusing to overwrite an existing candidate: {output}")
    manifest, source = verify_snapshot(snapshot)
    rows, profile = project_rows(
        source["prepared-processes.json"], source["compiled-processes.json"]
    )
    files = {
        name + ".jsonl": b"".join(stable_json(row) for row in rows[name])
        for name in TABLES
    }
    files["logical-schema.json"] = stable_json(logical_schema())
    source_manifest_sha = sha((snapshot / "manifest.json").read_bytes())
    audit = {
        "status": "OCDS_ANALYTICAL_ROWS_CANDIDATE_VALIDATED",
        "source_snapshot_manifest_sha256": source_manifest_sha,
        "source_prepared_sha256": manifest["prepared_sha256"],
        "source_compiled_sha256": manifest["compiled_sha256"],
        "source_processes": manifest["all_processes"],
        "source_release_versions": manifest["releases"],
        "table_row_counts": {name: len(rows[name]) for name in TABLES},
        "table_sha256": {name: sha(files[name + ".jsonl"]) for name in TABLES},
        "structural_profile": profile,
        "limitations": [
            "Derived decimal strings preserve verified compiled JSON numeric values, not lost publisher precision.",
            "Published amounts at different grains are not additive or evidence of expenditure.",
            "Source JSON pointers trace to the derived prepared/compiled snapshot, not single publisher releases.",
            "No currencies or statuses were inferred or corrected.",
            "Complete lifetime history and paid spend are not established.",
        ],
    }
    files["candidate-audit.json"] = stable_json(audit)
    candidate_manifest = {
        "status": "OCDS_ANALYTICAL_ROWS_CANDIDATE_MANIFEST",
        "source_snapshot_manifest_sha256": source_manifest_sha,
        "source_compiled_sha256": manifest["compiled_sha256"],
        "file_sha256": {k: sha(raw) for k, raw in sorted(files.items())},
    }
    files["manifest.json"] = stable_json(candidate_manifest)
    if execute:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".ocds-rows-", dir=output.parent) as tmp:
            stage = Path(tmp) / "candidate"
            stage.mkdir()
            for name, raw in files.items():
                with (stage / name).open("xb") as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
                if sha((stage / name).read_bytes()) != sha(raw):
                    raise ValueError(f"Staged output integrity mismatch: {name}")
            if output.exists():
                raise ValueError(f"Refusing to overwrite an existing candidate: {output}")
            stage.rename(output)
    return {
        **audit,
        "mode": "execute" if execute else "dry-run",
        "saved": execute,
        "output_dir": str(output) if execute else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, default=Path(
        "local_sources") / "reconstructed" / "p0-p1-consolidated-1")
    parser.add_argument("--output-dir", type=Path, default=Path(
        "local_sources") / "analytical_staging" / "p0-p1-rows-1")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(make_candidate(
            args.snapshot_dir, args.output_dir, args.execute
        ), indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Analytical row projection failed: {exc}\n")


if __name__ == "__main__":
    main()
