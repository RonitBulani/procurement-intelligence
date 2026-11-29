"""Audit captured targeted OCDS histories against the immutable observed export.

Offline and read-only: validates all source fingerprints, compares existing
release identities, compiles chronologically twice, and measures whether
historical releases resolve identified quality gaps. Never imports to SQLite.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from scripts.audit_real_ocds_compilation import check_compiled_process, content_hash
from scripts.prepare_ocds_processes import stable_json
from scripts.retrieve_targeted_ocds_history import (
    inspect_release_package, resource_url, sha, verified_selection,
)
from scripts.audit_ocds_numeric_interoperability import (
    inspect_numeric_interoperability, nonfinite_paths,
)
from scripts.project_ocds_numeric_for_analysis import safe_analytical_projection
from scripts.smoke_test_ocds_compiler import verify_schema_artifact
from scripts.store_ocds_releases import canonical_release
from scripts.verify_observed_ocds_export import validate_export


def chronological(releases: list[dict]) -> list[dict]:
    """Sort by actual UTC instant, not lexicographic timezone representations."""
    def key(item):
        raw = item.get("date")
        if not isinstance(raw, str):
            raise ValueError("A release is missing its date")
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Unparseable OCDS release date") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("Release date is missing timezone information")
        return (parsed.astimezone(timezone.utc), item["id"])
    return sorted(releases, key=key)


def quality(compiled: dict) -> dict:
    buyer = compiled.get("buyer")
    missing_buyer = not isinstance(buyer, dict) or not buyer.get("id")
    award_ids = {
        json.dumps(award["id"], sort_keys=True)
        for award in compiled.get("awards", [])
        if isinstance(award, dict) and award.get("id") is not None
    }
    unresolved = sum(
        json.dumps(contract["awardID"], sort_keys=True) not in award_ids
        for contract in compiled.get("contracts", [])
        if isinstance(contract, dict) and contract.get("awardID") is not None
    )
    tender = compiled.get("tender") or {}
    classification = tender.get("classification") or {}
    return {
        "missing_top_level_buyer": missing_buyer,
        "unresolved_contract_award_references": unresolved,
        "missing_top_level_tender_classification_id":
            not isinstance(classification, dict) or not classification.get("id"),
    }


def inspect_history(old: list[dict], raw: bytes, ocid: str) -> tuple[list[dict], dict]:
    checked = inspect_release_package(raw, ocid)
    document = json.loads(raw)
    releases = document["releases"]
    known = {item["id"]: canonical_release(item)[2] for item in old}
    returned = {item["id"]: canonical_release(item)[2] for item in releases}
    absent = sorted(set(known) - set(returned))
    if absent:
        raise ValueError(f"Targeted response omits previously observed releases: {ocid} {absent}")
    changed = sorted(
        release_id for release_id in known
        if returned[release_id] != known[release_id]
    )
    if changed:
        raise ValueError(
            f"Conflicting previously observed release payload: {ocid} {changed}; "
            "quarantine rather than overwrite"
        )
    ordered = chronological(releases)
    additions = sorted(set(returned) - set(known))
    buyer_ids = sorted({
        rel["buyer"]["id"] for rel in ordered
        if isinstance(rel.get("buyer"), dict)
        and isinstance(rel["buyer"].get("id"), str)
    })
    tender_ids = sorted({
        rel["tender"]["id"] for rel in ordered
        if isinstance(rel.get("tender"), dict)
        and isinstance(rel["tender"].get("id"), str)
    })
    details = {
        "previously_observed_releases": len(old),
        "returned_releases": len(ordered),
        "new_release_versions": len(additions),
        "new_release_ids": additions,
        "confirmed_existing_release_versions": len(known),
        "all_returned_release_ids": checked["release_ids"],
        "earliest_returned_release_date": ordered[0]["date"],
        "latest_returned_release_date": ordered[-1]["date"],
        "distinct_buyer_ids_in_source_history": buyer_ids,
        "distinct_tender_ids_in_source_history": tender_ids,
        "source_package_uri": document.get("uri"),
    }
    return ordered, details


def audit_batch(batch: Path, plan_path: Path, export_dir: Path, schema: Path,
                merger_factory=None) -> dict:
    verified = validate_export(export_dir)
    provenance = verify_schema_artifact(schema)
    try:
        installed = version("ocdsmerge")
    except PackageNotFoundError as exc:
        raise ValueError("Install pinned compiler: python -m pip install ocdsmerge==0.8.0") from exc
    if installed != "0.8.0":
        raise ValueError(f"Expected ocdsmerge==0.8.0, found {installed}")
    if merger_factory is None:
        import ocdsmerge
        merger_factory = lambda: ocdsmerge.Merger(schema=str(schema.resolve()))

    manifest_path = batch / "manifest.json"
    manifest_raw = manifest_path.read_bytes()
    manifest = json.loads(manifest_raw)
    if (manifest.get("status") != "TARGETED_BACKFILL_CAPTURED"
            or manifest.get("saved") is not True
            or manifest.get("mode") != "execute"):
        raise ValueError("Input batch is not a completed captured-target manifest")
    priority = manifest["priority"]
    start_index, limit = manifest["start_index"], manifest["max_processes"]
    expected, selection = verified_selection(
        plan_path, export_dir, priority, start_index, limit
    )
    if any(manifest.get(key) != value for key, value in expected.items()):
        raise ValueError("Batch provenance differs from the verified backfill plan")
    if manifest.get("source_export_manifest_sha256") != verified["manifest_sha256"]:
        raise ValueError("Batch source export fingerprint differs")
    recorded = manifest.get("targets")
    if not isinstance(recorded, list) or len(recorded) != len(selection):
        raise ValueError("Batch target list differs from the verified plan")
    filenames = {f"{item['ocid']}.json" for item in selection}
    if set(manifest.get("file_sha256", {})) != filenames:
        raise ValueError("Batch file checksum inventory differs from selected OCIDs")

    prepared = json.loads((export_dir / "prepared-processes.json").read_bytes())
    compiled = json.loads((export_dir / "compiled-processes.json").read_bytes())
    prepared_map = {item["ocid"]: item["releases"] for item in prepared}
    compiled_map = {item["ocid"]: item["compiled_release"] for item in compiled}

    reports = []
    for item, recorded_target in zip(selection, recorded):
        ocid = item["ocid"]
        filename = f"{ocid}.json"
        if (recorded_target.get("ocid") != ocid
                or recorded_target.get("url") != resource_url(ocid)
                or recorded_target.get("observed_release_ids")
                != item["observed_release_ids"]
                or recorded_target.get("reasons") != item["reasons"]):
            raise ValueError("Batch target metadata differs from verified plan")
        raw = (batch / filename).read_bytes()
        if (sha(raw) != manifest["file_sha256"][filename]
                or sha(raw) != recorded_target.get("response_sha256")
                or len(raw) != recorded_target.get("response_bytes")):
            raise ValueError(f"Targeted response hash or size mismatch: {ocid}")
        # Inspect source tokens with Decimal so extremely large valid JSON
        # numbers cannot silently become floating-point infinity.
        numeric_source_findings = inspect_numeric_interoperability(raw)
        old = prepared_map[ocid]
        baseline = compiled_map[ocid]
        ordered, details = inspect_history(old, raw, ocid)
        if (details["all_returned_release_ids"]
                != recorded_target.get("returned_release_ids")
                or details["new_release_ids"] != recorded_target.get("new_release_ids")
                or details["returned_releases"] != recorded_target.get("returned_release_count")
                or recorded_target.get("observed_ids_not_returned") != []):
            raise ValueError("Targeted response and capture manifest disagree")

        original_sha = content_hash(ordered)
        # Check the merger against the previously exported baseline, rather
        # than assuming a new full-history result is correct on its own.
        baseline_compiled = merger_factory().create_compiled_release(copy.deepcopy(old))
        check_compiled_process(baseline_compiled, ocid)
        if content_hash(baseline_compiled) != content_hash(baseline):
            raise ValueError(f"Baseline compiler no longer reproduces saved process: {ocid}")
        merged_hashes = []
        merged_quality = None
        compiled_nonfinite_paths = []
        for _ in range(2):
            reconstructed = merger_factory().create_compiled_release(copy.deepcopy(ordered))
            check_compiled_process(reconstructed, ocid)
            merged_hashes.append(content_hash(reconstructed))
            merged_quality = quality(reconstructed)
            compiled_nonfinite_paths = nonfinite_paths(reconstructed)
        if merged_hashes[0] != merged_hashes[1]:
            raise ValueError(f"Targeted history compilation is not repeatable: {ocid}")
        if content_hash(ordered) != original_sha:
            raise ValueError("Targeted release input was mutated by compiler")

        # Derived analytical projection is separate from the verified raw source.
        safe_releases, omissions = safe_analytical_projection(ordered, raw)
        safe_hashes = []
        for _ in range(2):
            derived_compiled = merger_factory().create_compiled_release(
                copy.deepcopy(safe_releases)
            )
            check_compiled_process(derived_compiled, ocid)
            json.dumps(derived_compiled, allow_nan=False)
            safe_hashes.append(content_hash(derived_compiled))
        if safe_hashes[0] != safe_hashes[1]:
            raise ValueError(f"Derived compilation not repeatable: {ocid}")
        if not omissions and safe_hashes[0] != merged_hashes[0]:
            raise ValueError(f"Finite analytical projection altered the compiled result: {ocid}")

        before, after = quality(baseline), merged_quality
        reports.append({
            "ocid": ocid,
            "priority": item["priority"],
            **details,
            "baseline_compiled_sha256": content_hash(baseline),
            "reconstructed_compiled_sha256": merged_hashes[0],
            "compiled_twice_identically": True,
            "source_numeric_overflow_findings": numeric_source_findings,
            "compiled_nonfinite_number_paths": compiled_nonfinite_paths,
            "strict_json_export_safe": not (
                numeric_source_findings or compiled_nonfinite_paths
            ),
            "analytical_projection_omissions": omissions,
            "analytical_compiled_sha256": safe_hashes[0],
            "analytical_compiled_twice_identically": True,
            "analytical_compiled_strict_json_safe": True,
            "before": before,
            "after": after,
            "unresolved_award_references_resolved":
                max(0, before["unresolved_contract_award_references"]
                    - after["unresolved_contract_award_references"]),
            "missing_buyer_resolved":
                before["missing_top_level_buyer"] and not after["missing_top_level_buyer"],
        })
    new_total = sum(row["new_release_versions"] for row in reports)
    return {
        "status": "BACKFILL_CANDIDATE_AUDIT_PASS",
        "mode": "offline-read-only",
        "batch_manifest_sha256": sha(manifest_raw),
        "source_export_manifest_sha256": verified["manifest_sha256"],
        "source_compiled_sha256": verified["compiled_sha256"],
        **provenance,
        "compiler": f"ocdsmerge=={installed}",
        "processes_audited": len(reports),
        "previously_observed_releases": sum(
            row["previously_observed_releases"] for row in reports
        ),
        "new_release_versions": new_total,
        "releases_in_targeted_packages": sum(row["returned_releases"] for row in reports),
        "processes_with_resolved_award_references": sum(
            row["unresolved_award_references_resolved"] > 0 for row in reports
        ),
        "processes_with_restored_top_level_buyer": sum(
            row["missing_buyer_resolved"] for row in reports
        ),
        "processes_with_numeric_export_risks": sum(
            not row["strict_json_export_safe"] for row in reports
        ),
        "strict_json_export_safe": all(
            row["strict_json_export_safe"] for row in reports
        ),
        "analytical_projection_omissions": sum(
            len(row["analytical_projection_omissions"]) for row in reports
        ),
        "analytical_compiled_strict_json_safe": all(
            row["analytical_compiled_strict_json_safe"] for row in reports
        ),
        "details": reports,
        "limitations": (
            "In-memory reconstruction only. API snapshot does not prove complete "
            "historical coverage, and buyer/tender IDs can change across releases. "
            "Any source numeric overflows must be reviewed and handled before "
            "serialization into a consolidated JSON export. "
            "No existing SQLite data or reconstructed export was modified."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-dir", type=Path,
                        default=Path("local_sources") / "targeted_backfill"
                        / "p0-start-000-count-001")
    parser.add_argument("--plan-file", type=Path,
                        default=Path("local_sources") / "backfill_plans"
                        / "observed-2026-11-27-28.json")
    parser.add_argument("--export-dir", type=Path,
                        default=Path("local_sources") / "reconstructed"
                        / "observed-processes-1")
    parser.add_argument("--schema", type=Path,
                        default=Path("local_sources") / "schemas"
                        / "verified-release-schema-1" / "release-schema.json")
    args = parser.parse_args()
    try:
        print(json.dumps(audit_batch(
            args.batch_dir, args.plan_file, args.export_dir, args.schema,
        ), ensure_ascii=False, indent=2))
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Targeted history audit failed: {exc}\n")


if __name__ == "__main__":
    main()
