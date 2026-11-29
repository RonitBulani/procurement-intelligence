"""Inventory semantic and financial data-quality signals across *all* OCDS processes.

Offline, read-only. Operates on the immutable P0+P1 analytical snapshot and
checks every manifest-listed payload SHA before inspecting compiled processes.
This is a screening inventory, NOT a spend ledger or a VAT compliance audit.
No values are aggregated as spending, no source fields are corrected, and no
inputs are written or sent to external services.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path


FILES = frozenset({
    "prepared-processes.json", "compiled-processes.json",
    "process-provenance.json", "semantic-review.json",
    "consolidation-audit.json",
})
UPDATE_TAGS = frozenset({
    "tenderUpdate", "awardUpdate", "contractUpdate", "contractAmendment",
    "contractTermination", "tenderCancellation", "planningUpdate",
})
RATIO_REVIEW_THRESHOLD = Decimal("1.21")  # 21% uplift: heuristic only, not a tax rule.


def sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def strict_json(raw: bytes):
    def reject(value):
        raise ValueError(f"Non-JSON numeric token in consolidated export: {value}")
    parsed = json.loads(raw, parse_constant=reject)
    # json.loads may also map a valid enormous exponent (1e9999) to inf.
    # Strict re-serialization catches this without changing the input bytes.
    json.dumps(parsed, allow_nan=False)
    return parsed


def _money(value: dict, key: str) -> Decimal | None:
    number = value.get(key)
    if number is None:
        return None
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        return None
    try:
        dec = Decimal(str(number))
    except InvalidOperation:
        return None
    if not dec.is_finite():
        raise ValueError(f"Nonfinite financial field {key}")
    return dec


def _currency(value: dict) -> str | None:
    currency = value.get("currency")
    return currency if isinstance(currency, str) and currency else None


def process_signals(releases: list[dict], compiled: dict) -> set[str]:
    """Return distinct per-process review signals, never aggregate monetary values."""
    result = set()
    tender = compiled.get("tender") or {}
    if not isinstance(tender, dict):
        return result
    classification = tender.get("classification") or {}
    has_top_cpv = isinstance(classification, dict) and bool(classification.get("id"))
    items = [x for x in (tender.get("items") or []) if isinstance(x, dict)]
    item_has_cpv = any(
        isinstance(c, dict) and c.get("scheme") == "CPV" and c.get("id")
        for item in items
        for c in (item.get("additionalClassifications") or [])
    ) or any(
        isinstance(item.get("classification"), dict)
        and item["classification"].get("scheme") == "CPV"
        and item["classification"].get("id")
        for item in items
    )
    if not has_top_cpv:
        result.add("missing_top_level_tender_classification")
        result.add("item_cpv_available" if item_has_cpv else "no_item_cpv_in_compiled_tender")

    if len(releases) == 1 and UPDATE_TAGS.intersection(releases[0].get("tag", [])):
        result.add("one_release_update_or_cancellation")
    buyer_ids = {
        release["buyer"]["id"] for release in releases
        if isinstance(release.get("buyer"), dict)
        and isinstance(release["buyer"].get("id"), str)
        and release["buyer"]["id"]
    }
    if len(buyer_ids) > 1:
        result.add("historically_multiple_buyer_identifiers")
    if any("tenderCancellation" in release.get("tag", []) for release in releases):
        result.add("cancellation_notice_in_history")
    if tender.get("status") in {"planning", "planned"}:
        result.add("planning_procurement_not_paid_spend")
    elif tender.get("status") == "active":
        result.add("active_tender_not_paid_spend")

    awards = [x for x in (compiled.get("awards") or []) if isinstance(x, dict)]
    contracts = [x for x in (compiled.get("contracts") or []) if isinstance(x, dict)]
    if any(award.get("status") == "pending" for award in awards):
        result.add("pending_award_requires_review")
    if any(contract.get("amendments") for contract in contracts):
        result.add("contract_amendment_value_not_incremental_spend")
    for label, entries in (("award", awards), ("contract", contracts)):
        for entry in entries:
            val = entry.get("value")
            if not isinstance(val, dict):
                continue
            amount = _money(val, "amount")
            if amount == 0:
                result.add("published_zero_" + label + "_value_review")
            elif amount == 1:
                result.add("published_nominal_one_" + label + "_value_review")

    lots = [x for x in (tender.get("lots") or []) if isinstance(x, dict)]
    tender_value = tender.get("value") or {}
    tender_value = tender_value if isinstance(tender_value, dict) else {}
    lot_values = [lot.get("value") or {} for lot in lots]
    lot_values = [value if isinstance(value, dict) else {} for value in lot_values]
    tcurrency = _currency(tender_value)
    if tcurrency and any(
        _currency(v) and _currency(v) != tcurrency for v in lot_values
    ):
        result.add("tender_lot_currency_mismatch")

    # Identical tender and sum-of-lots values are a *granularity* warning, not
    # missingness or proof of multiple contracts. Sum is used only to COMPARE.
    top_net = _money(tender_value, "amount")
    if (top_net is not None and top_net > 0 and lot_values
            and tcurrency and all(
                _currency(v) == tcurrency and _money(v, "amount") is not None
                for v in lot_values
            )
            and sum((_money(v, "amount") for v in lot_values), Decimal(0))
            == top_net):
        result.add("tender_net_equals_lot_net_sum_do_not_double_count")

    ratios = []
    for value in [tender_value] + lot_values:
        net, gross = _money(value, "amount"), _money(value, "amountGross")
        if net is not None and gross is not None and net > 0:
            ratio = gross / net
            if ratio > RATIO_REVIEW_THRESHOLD:
                result.add("gross_to_net_ratio_above_1_21_review")
            if gross < net:
                result.add("gross_lower_than_net_review")
            ratios.append(ratio)
    if len(ratios) > 2 and max(ratios) - min(ratios) > Decimal("0.01"):
        result.add("mixed_gross_net_ratios_within_procurement")

    cancelled_lots = {lot.get("id") for lot in lots if lot.get("status") == "cancelled"}
    if cancelled_lots and any(
        award.get("status") == "active"
        and cancelled_lots.intersection(award.get("relatedLots") or [])
        for award in awards
    ):
        result.add("active_award_and_cancelled_lot_review")
    return result


def audit_snapshot(snapshot: Path) -> dict:
    manifest_raw = (snapshot / "manifest.json").read_bytes()
    manifest = strict_json(manifest_raw)
    if manifest.get("status") != "P0_P1_CONSOLIDATED_OBSERVED_HISTORY_EXPORT":
        raise ValueError("Expected immutable P0+P1 snapshot manifest")
    if set(manifest.get("file_sha256", {})) != FILES:
        raise ValueError("Manifest file hash inventory differs from expected payloads")
    data = {}
    for name in sorted(FILES):
        raw = (snapshot / name).read_bytes()
        if sha(raw) != manifest["file_sha256"][name]:
            raise ValueError(f"Manifest SHA mismatch: {name}")
        data[name] = strict_json(raw)
    prepared = data["prepared-processes.json"]
    compiled = data["compiled-processes.json"]
    provenance = data["process-provenance.json"]
    prior_flags = data["semantic-review.json"]
    report = data["consolidation-audit.json"]
    ocids = [row["ocid"] for row in prepared]
    provenance_ids = [row["ocid"] for row in provenance]
    if (report.get("status") != "P0_P1_CONSOLIDATION_VALIDATED"
            or ocids != sorted(set(ocids))
            or ocids != [row["ocid"] for row in compiled]
            or len(ocids) != manifest["all_processes"]
            or len(provenance) != manifest["p0_processes"] + manifest["p1_processes"]
            or len(provenance_ids) != len(set(provenance_ids))
            or not set(provenance_ids).issubset(ocids)
            or set(x["ocid"] for x in prior_flags)
            != {x["ocid"] for x in provenance if x["semantic_review_flags"]}):
        raise ValueError("Snapshot process order, provenance or prior review rows conflict")
    count = 0
    known_release_ids = set()
    flagged = {}
    for p, c in zip(prepared, compiled):
        ocid = p["ocid"]
        releases = p["releases"]
        if not releases:
            raise ValueError(f"No source releases for {ocid}")
        for rel in releases:
            key = (ocid, rel["id"])
            if rel.get("ocid") != ocid or key in known_release_ids:
                raise ValueError(f"Duplicate or foreign release identity: {ocid}")
            known_release_ids.add(key)
            count += 1
        signals = process_signals(releases, c["compiled_release"])
        if signals:
            flagged[ocid] = sorted(signals)
    if (count != manifest["releases"]
            or count != report["combined_release_versions"]):
        raise ValueError("Release count does not match approved snapshot audit")

    counts = Counter(flag for flags in flagged.values() for flag in flags)
    examples = {
        signal: [ocid for ocid in sorted(flagged) if signal in flagged[ocid]][:5]
        for signal in sorted(counts)
    }
    return {
        "status": "CONSOLIDATED_SEMANTIC_INVENTORY_PASS",
        "mode": "offline-read-only",
        "saved": False,
        "snapshot_manifest_sha256": sha(manifest_raw),
        "compiled_sha256": manifest["compiled_sha256"],
        "processes": len(ocids),
        "release_versions": count,
        "processes_with_any_inventory_signal": len(flagged),
        "prior_targeted_semantic_review_processes": len(prior_flags),
        "signal_counts_by_distinct_process": dict(sorted(counts.items())),
        "signal_example_ocids": examples,
        "caveat": (
            "Screening flags are not confirmed source errors, VAT judgments or paid spend. "
            "Tender, lot, award and contract values were not added as expenditure. "
            "The original 36-process review list covers only P0/P1 targets; "
            "this inventory examines all 434 compiled processes."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, default=Path(
        "local_sources") / "reconstructed" / "p0-p1-consolidated-1")
    args = parser.parse_args()
    try:
        print(json.dumps(audit_snapshot(args.snapshot_dir), indent=2))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Semantic inventory failed: {exc}\n")


if __name__ == "__main__":
    main()
