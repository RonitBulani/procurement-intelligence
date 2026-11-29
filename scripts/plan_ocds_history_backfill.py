"""Prioritize historical OCDS backfill using a verified, immutable local export.

Dry-run is read-only. --execute writes only a new local plan JSON, never
touching SQLite, archived releases, network, BigQuery, or Power BI.
A single observed release is a coverage signal, NOT proof of missing history.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from collections import Counter
from pathlib import Path

from scripts.prepare_ocds_processes import stable_json
from scripts.verify_observed_ocds_export import UPDATE_TAGS, validate_export


def classify(releases: list[dict], compiled: dict) -> tuple[str, list[str], bool]:
    """Return mutually exclusive priority and all relevant reason flags."""
    if not releases:
        raise ValueError("Empty observed process history")
    buyer = compiled.get("buyer")
    buyer_missing = not isinstance(buyer, dict) or not buyer.get("id")
    award_ids = {
        json.dumps(a.get("id"), sort_keys=True)
        for a in compiled.get("awards", [])
        if isinstance(a, dict) and a.get("id") is not None
    }
    unresolved_award = any(
        json.dumps(contract["awardID"], sort_keys=True) not in award_ids
        for contract in compiled.get("contracts", [])
        if isinstance(contract, dict) and contract.get("awardID") is not None
    )
    only_update = (
        len(releases) == 1
        and bool(UPDATE_TAGS.intersection(releases[0].get("tag", [])))
    )
    reasons = []
    if unresolved_award:
        reasons.append("unresolved_contract_award_reference")
    if buyer_missing:
        reasons.append("missing_top_level_buyer")
    if only_update:
        reasons.append("single_release_update_or_cancellation")
    if len(releases) == 1:
        reasons.append("only_one_release_observed")
    if unresolved_award or buyer_missing:
        priority = "P0"
    elif only_update:
        priority = "P1"
    elif len(releases) == 1:
        priority = "P2"
    else:
        priority = "P3"
    classification = compiled.get("tender", {}).get("classification", {})
    missing_classification = (
        not isinstance(classification, dict) or not classification.get("id")
    )
    return priority, reasons, missing_classification


def plan_backfill(export_dir: Path) -> dict:
    """Validate all files and produce deterministic per-OCID priority metadata."""
    verified = validate_export(export_dir)
    manifest = json.loads((export_dir / "manifest.json").read_bytes())
    prepared = json.loads((export_dir / "prepared-processes.json").read_bytes())
    compiled = json.loads((export_dir / "compiled-processes.json").read_bytes())
    compiled_map = {item["ocid"]: item["compiled_release"] for item in compiled}
    items = []
    for package in prepared:
        ocid = package["ocid"]
        releases = package["releases"]
        current = compiled_map[ocid]
        priority, reasons, missing_classification = classify(releases, current)
        dates = sorted(
            (release["date"] for release in releases if isinstance(release.get("date"), str))
        )
        tags = sorted({
            tag for release in releases for tag in release.get("tag", [])
            if isinstance(tag, str)
        })
        items.append({
            "ocid": ocid,
            "priority": priority,
            "reasons": reasons,
            "observed_release_count": len(releases),
            "observed_release_ids": [release["id"] for release in releases],
            "earliest_observed_release_date": dates[0] if dates else None,
            "latest_observed_release_date": dates[-1] if dates else None,
            "observed_tags": tags,
            "missing_tender_classification_id": missing_classification,
        })

    rank = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    items.sort(key=lambda item: (rank[item["priority"]], item["ocid"]))
    counts = Counter(item["priority"] for item in items)
    counts_by_reason = Counter(reason for item in items for reason in item["reasons"])
    if len(items) != verified["processes"] or sum(
        item["observed_release_count"] for item in items
    ) != verified["releases"]:
        raise ValueError("Backfill plan coverage differs from verified export")

    if (counts_by_reason["single_release_update_or_cancellation"]
            != verified["observations"]["one_release_processes_with_update_or_cancellation_tags"]
            or counts_by_reason["missing_top_level_buyer"]
            != verified["observations"]["compiled_processes_missing_top_level_buyer"]
            or counts_by_reason["unresolved_contract_award_reference"]
            != len({
                x["ocid"] for x in items if
                "unresolved_contract_award_reference" in x["reasons"]
            })):
        raise ValueError("Backfill reason counts differ from verified export")
    if sum(item["missing_tender_classification_id"] for item in items) != (
            verified["observations"]["compiled_processes_without_top_level_tender_classification_id"]):
        raise ValueError("Tender classification counts differ from verified export")

    return {
        "status": "VERIFIED_BACKFILL_PLAN",
        "source_export_manifest_sha256": verified["manifest_sha256"],
        "prepared_sha256": manifest["prepared_sha256"],
        "compiled_sha256": manifest["compiled_sha256"],
        "unique_ocids": len(items),
        "priority_counts": {p: counts[p] for p in ("P0", "P1", "P2", "P3")},
        "priority_reasons": {
            reason: counts_by_reason[reason] for reason in sorted(counts_by_reason)
        },
        "classification_missing_flagged_not_prioritized":
            verified["observations"]["compiled_processes_without_top_level_tender_classification_id"],
        "items_sha256": hashlib.sha256(stable_json(items)).hexdigest(),
        "items": items,
        "limitations": [
            "P0/P1 is an investigation priority, not proof earlier releases exist.",
            "A one-release process may legitimately have only one published release.",
            "Do not fill missing buyer, award or classification fields by inference.",
            "This plan makes no API calls, and never updates source data.",
        ],
    }


def save_plan(export_dir: Path, target: Path) -> dict:
    if target.exists():
        raise ValueError(f"Backfill plan already exists, refusing overwrite: {target}")
    report = plan_backfill(export_dir)
    raw = stable_json(report)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Atomic single-file promotion. Exclusive create avoids accidental overwrite.
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=target.parent, prefix=".backfill-plan-",
        suffix=".tmp", delete=False
    ) as temp:
        temporary = Path(temp.name)
        temp.write(raw)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        if target.exists():
            raise ValueError(f"Backfill plan already exists: {target}")
        # Avoid replacing an existing file even in the event of an external race.
        with target.open("xb") as handle:
            handle.write(temporary.read_bytes())
            handle.flush()
            os.fsync(handle.fileno())
        if hashlib.sha256(target.read_bytes()).digest() != hashlib.sha256(raw).digest():
            raise ValueError("Written plan hash differs from validated plan")
    except Exception:
        target.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export-dir", type=Path,
        default=Path("local_sources") / "reconstructed" / "observed-processes-1",
    )
    parser.add_argument(
        "--output-file", type=Path,
        default=Path("local_sources") / "backfill_plans" / "observed-2026-11-27-28.json",
    )
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        report = (save_plan(args.export_dir, args.output_file)
                  if args.execute else plan_backfill(args.export_dir))
        preview = {
            key: report[key] for key in (
                "status", "source_export_manifest_sha256", "unique_ocids",
                "priority_counts", "priority_reasons",
                "classification_missing_flagged_not_prioritized", "items_sha256",
            )
        }
        preview.update({
            "mode": "execute" if args.execute else "dry-run",
            "saved": bool(args.execute),
            "output_file": str(args.output_file) if args.execute else None,
            "priority_p0_ocids": [
                item["ocid"] for item in report["items"]
                if item["priority"] == "P0"
            ],
            "note": "All 434 OCIDs are included in the plan; a priority is not "
                    "evidence of missing source history. No network or warehouse access.",
        })
        print(json.dumps(preview, indent=2))
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Backfill planning failed: {exc}\n")


if __name__ == "__main__":
    main()
