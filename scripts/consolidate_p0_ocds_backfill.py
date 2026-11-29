"""Consolidate verified P0 OCDS history batches into a versioned local snapshot.

Default is an offline read-only dry run. --execute writes a new, non-overwriting
local snapshot after all P0 source batches and compiler hashes are checked.
No SQLite updates, no network, no BigQuery or Power BI changes.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import tempfile
from collections import Counter
from pathlib import Path

from scripts.audit_targeted_ocds_backfill import (
    audit_batch, chronological, inspect_history, quality,
)
from scripts.audit_real_ocds_compilation import check_compiled_process, content_hash
from scripts.plan_ocds_history_backfill import plan_backfill
from scripts.prepare_ocds_processes import stable_json
from scripts.retrieve_targeted_ocds_history import sha
from scripts.store_ocds_releases import canonical_release
from scripts.verify_observed_ocds_export import UPDATE_TAGS, validate_export

BATCH_NAME = re.compile(r"^p0-start-(\d{3})-count-(\d{3})$")


def find_complete_p0_batches(root: Path, total: int) -> list[Path]:
    """Reject gaps, out-of-range batches and overlapping selections."""
    if not root.is_dir():
        raise ValueError(f"Targeted backfill directory is missing: {root}")
    found: list[tuple[int, int, Path]] = []
    coverage: dict[int, Path] = {}
    for path in sorted(root.iterdir()):
        match = BATCH_NAME.fullmatch(path.name)
        if not match or not path.is_dir():
            continue
        start, count = map(int, match.groups())
        if count < 1 or count > 3 or start + count > total:
            raise ValueError(f"P0 batch exceeds allowed selection range: {path}")
        for index in range(start, start + count):
            if index in coverage:
                raise ValueError(f"Overlapping P0 batch selection at index {index}")
            coverage[index] = path
        found.append((start, count, path))
    missing = sorted(set(range(total)) - set(coverage))
    if missing:
        raise ValueError(f"Incomplete P0 coverage, missing indices: {missing}")
    if not found:
        raise ValueError("No captured P0 batches found")
    return [path for _, _, path in sorted(found)]


def add_release_identity(index: dict, release: dict) -> bool:
    """Record identical versions once; quarantine conflicting OCID/release IDs."""
    if not isinstance(release, dict):
        raise ValueError("Release must be an object")
    ocid, rid, digest, _ = canonical_release(release)
    key = (ocid, rid)
    if key in index and index[key] != digest:
        raise ValueError(f"Conflicting release identity across sources: {ocid}/{rid}")
    added = key not in index
    index[key] = digest
    return added


def semantic_review_flags(releases: list[dict]) -> list[str]:
    """Non-authoritative source flags for review, never automatic spend rules."""
    flags = set()
    for release in releases:
        if "tenderCancellation" in release.get("tag", []):
            flags.add("cancellation_notice")
        tender = release.get("tender") or {}
        if isinstance(tender, dict) and tender.get("status") == "cancelled":
            flags.add("cancelled_tender_status")
        for section in ("awards", "contracts"):
            for item in release.get(section, []) or []:
                if not isinstance(item, dict):
                    continue
                if item.get("status") == "cancelled":
                    flags.add("cancelled_award_or_contract")
                details = item.get("statusDetails")
                if isinstance(details, str):
                    details = details.lower()
                    if "supersed" in details or "replacement notice" in details:
                        flags.add("superseded_notice_requires_follow_up")
                    if "duplicate" in details:
                        flags.add("duplicate_notice_requires_follow_up")
    return sorted(flags)


def assess_processes(prepared: list[dict], compiled: list[dict]) -> dict:
    if len(prepared) != len(compiled):
        raise ValueError("Prepared/compiled process counts differ")
    observations = Counter({
        "processes_missing_top_level_buyer": 0,
        "unresolved_contract_award_references": 0,
        "processes_missing_top_level_tender_classification_id": 0,
        "single_release_processes": 0,
        "single_release_update_or_cancellation_processes": 0,
    })
    for p, c in zip(prepared, compiled):
        if p.get("ocid") != c.get("ocid"):
            raise ValueError("Prepared and compiled OCID ordering differs")
        before = quality(c["compiled_release"])
        observations["processes_missing_top_level_buyer"] += int(
            before["missing_top_level_buyer"]
        )
        observations["unresolved_contract_award_references"] += (
            before["unresolved_contract_award_references"]
        )
        observations["processes_missing_top_level_tender_classification_id"] += int(
            before["missing_top_level_tender_classification_id"]
        )
        releases = p["releases"]
        observations["single_release_processes"] += int(len(releases) == 1)
        observations["single_release_update_or_cancellation_processes"] += int(
            len(releases) == 1 and bool(UPDATE_TAGS.intersection(releases[0].get("tag", [])))
        )
    return dict(sorted(observations.items()))


def build_consolidated_p0(
    batch_root: Path, plan_path: Path, export_dir: Path, schema: Path,
    *, merger_factory=None,
) -> tuple[dict, dict[str, bytes]]:
    """Audit each complete batch, dedupe release identities and rebuild changed OCIDs."""
    original = validate_export(export_dir)
    plan = plan_backfill(export_dir)
    p0_items = [item for item in plan["items"] if item["priority"] == "P0"]
    if len(p0_items) != plan["priority_counts"]["P0"]:
        raise ValueError("Inconsistent P0 priority count")
    batches = find_complete_p0_batches(batch_root, len(p0_items))
    if merger_factory is None:
        import ocdsmerge
        merger_factory = lambda: ocdsmerge.Merger(schema=str(schema.resolve()))

    prepared_old = json.loads((export_dir / "prepared-processes.json").read_bytes())
    compiled_old = json.loads((export_dir / "compiled-processes.json").read_bytes())
    old_by_ocid = {row["ocid"]: row["releases"] for row in prepared_old}
    compiled_by_ocid = {row["ocid"]: row["compiled_release"] for row in compiled_old}
    identities: dict[tuple[str, str], str] = {}
    for package in prepared_old:
        for release in package["releases"]:
            if not add_release_identity(identities, release):
                raise ValueError(f"Duplicate identity in original export: {package['ocid']}")

    source_manifest = json.loads((export_dir / "manifest.json").read_bytes())
    processed: dict[str, dict] = {}
    schema_sha256 = None
    schema_source_manifest_sha256 = None
    compiler_version = None
    changed_releases: dict[str, list[dict]] = {}
    compiled_updates: dict[str, dict] = {}
    provenance_batches = []
    for batch in batches:
        # All batch-local fingerprints, source identities, compiler equivalence
        # and the source export are verified by the existing independent audit.
        outcome = audit_batch(batch, plan_path, export_dir, schema, merger_factory)
        if (outcome.get("status") != "BACKFILL_CANDIDATE_AUDIT_PASS"
                or outcome["source_export_manifest_sha256"] != original["manifest_sha256"]
                or outcome["source_compiled_sha256"] != original["compiled_sha256"]):
            raise ValueError(f"Batch failed provenance checks: {batch}")
        if (outcome["schema_sha256"] != source_manifest["schema_sha256"]
                or outcome["source_manifest_sha256"] != source_manifest["source_manifest_sha256"]):
            raise ValueError(f"Batch compiler schema provenance differs from original: {batch}")
        if schema_sha256 is not None and (
                outcome["schema_sha256"] != schema_sha256
                or outcome["source_manifest_sha256"] != schema_source_manifest_sha256
                or outcome["compiler"] != compiler_version):
            raise ValueError("Batch compiler provenance is inconsistent across batches")
        schema_sha256 = outcome["schema_sha256"]
        schema_source_manifest_sha256 = outcome["source_manifest_sha256"]
        compiler_version = outcome["compiler"]
        manifest_raw = (batch / "manifest.json").read_bytes()
        manifest = json.loads(manifest_raw)
        if manifest["priority"] != "P0":
            raise ValueError(f"Non-P0 batch included: {batch}")
        if len(outcome["details"]) != len(manifest["targets"]):
            raise ValueError("Batch manifest and audit cover different OCIDs")
        provenance_batches.append({
            "directory": batch.name,
            "manifest_sha256": sha(manifest_raw),
            "processes": outcome["processes_audited"],
            "new_release_versions": outcome["new_release_versions"],
        })
        for detail in outcome["details"]:
            ocid = detail["ocid"]
            if ocid in processed:
                raise ValueError(f"Process included more than once across batches: {ocid}")
            if ocid not in old_by_ocid:
                raise ValueError(f"P0 process missing from original export: {ocid}")
            raw = (batch / f"{ocid}.json").read_bytes()
            ordered, inspected = inspect_history(old_by_ocid[ocid], raw, ocid)
            if inspected["new_release_ids"] != detail["new_release_ids"]:
                raise ValueError(f"Batch new release list disagrees with audit: {ocid}")
            fresh = 0
            for release in ordered:
                fresh += int(add_release_identity(identities, release))
            if fresh != detail["new_release_versions"]:
                raise ValueError(f"New release identity count differs from batch: {ocid}")
            reconstructed = merger_factory().create_compiled_release(copy.deepcopy(ordered))
            check_compiled_process(reconstructed, ocid)
            if content_hash(reconstructed) != detail["reconstructed_compiled_sha256"]:
                raise ValueError(f"Recompilation differs from batch audit: {ocid}")
            changed_releases[ocid] = chronological(ordered)
            compiled_updates[ocid] = reconstructed
            processed[ocid] = {
                "ocid": ocid,
                "batch": batch.name,
                "new_release_ids": detail["new_release_ids"],
                "original_release_count": detail["previously_observed_releases"],
                "consolidated_release_count": detail["returned_releases"],
                "original_compiled_sha256": content_hash(compiled_by_ocid[ocid]),
                "recompiled_sha256": content_hash(reconstructed),
                "original_quality": quality(compiled_by_ocid[ocid]),
                "consolidated_quality": quality(reconstructed),
                "semantic_review_flags": semantic_review_flags(ordered),
            }

    if set(processed) != {row["ocid"] for row in p0_items}:
        raise ValueError("Not all P0 procurement processes were consolidated")
    prepared = [{"ocid": row["ocid"],
                 "releases": changed_releases.get(row["ocid"], row["releases"])}
                for row in prepared_old]
    compiled = [{"ocid": row["ocid"],
                 "compiled_release": compiled_updates.get(row["ocid"], row["compiled_release"])}
                for row in compiled_old]
    if len(prepared) != original["processes"] or len(compiled) != original["processes"]:
        raise ValueError("Consolidation altered total number of procurement processes")
    total_releases = sum(len(row["releases"]) for row in prepared)
    recovered = sum(len(row["new_release_ids"]) for row in processed.values())
    if total_releases != original["releases"] + recovered:
        raise ValueError("Consolidated release count fails reconciliation")

    before = assess_processes(prepared_old, compiled_old)
    after = assess_processes(prepared, compiled)
    if (after["processes_missing_top_level_buyer"] > before["processes_missing_top_level_buyer"]
            or after["unresolved_contract_award_references"] > before["unresolved_contract_award_references"]):
        raise ValueError("Consolidation introduced a new buyer or award-reference gap")
    summary = {
        "status": "P0_CONSOLIDATION_VALIDATED",
        "source_export_manifest_sha256": original["manifest_sha256"],
        "source_prepared_sha256": original["prepared_sha256"],
        "source_compiled_sha256": original["compiled_sha256"],
        "source_backfill_plan_items_sha256": plan["items_sha256"],
        "schema_sha256": schema_sha256,
        "schema_source_manifest_sha256": schema_source_manifest_sha256,
        "compiler": compiler_version,
        "p0_processes": len(processed),
        "batches": len(batches),
        "all_processes": len(prepared),
        "original_release_versions": original["releases"],
        "recovered_release_versions": recovered,
        "consolidated_release_versions": total_releases,
        "quality_before": before,
        "quality_after": after,
        "batches_provenance": provenance_batches,
        "processes_review_flagged": sum(bool(row["semantic_review_flags"])
                                        for row in processed.values()),
        "limitations": [
            "Captured histories are not guaranteed to be lifetime complete.",
            "Cancelled, pending and superseded notices must not be counted as paid contracts.",
            "No monetary values were aggregated or inferred.",
            "No source SQLite, original export, BigQuery or Power BI data was changed.",
        ],
    }
    files = {
        "prepared-processes.json": stable_json(prepared),
        "compiled-processes.json": stable_json(compiled),
        "process-provenance.json": stable_json([processed[key] for key in sorted(processed)]),
        "consolidation-audit.json": stable_json(summary),
    }
    manifest = {
        "status": "P0_CONSOLIDATED_OBSERVED_HISTORY_EXPORT",
        "source_export_manifest_sha256": summary["source_export_manifest_sha256"],
        "source_backfill_plan_items_sha256": summary["source_backfill_plan_items_sha256"],
        "schema_sha256": schema_sha256,
        "schema_source_manifest_sha256": schema_source_manifest_sha256,
        "compiler": compiler_version,
        "batches_provenance": provenance_batches,
        "p0_processes": len(processed),
        "all_processes": len(prepared),
        "releases": total_releases,
        "recovered_release_versions": recovered,
        "prepared_sha256": sha(files["prepared-processes.json"]),
        "compiled_sha256": sha(files["compiled-processes.json"]),
        "file_sha256": {name: sha(data) for name, data in sorted(files.items())},
        "caveat": "This is a versioned analytical candidate, not proof of complete lifetime "
                  "histories, active contracts or paid expenditure.",
    }
    files["manifest.json"] = stable_json(manifest)
    summary["consolidated_prepared_sha256"] = manifest["prepared_sha256"]
    summary["consolidated_compiled_sha256"] = manifest["compiled_sha256"]
    return summary, files


def consolidate_p0(batch_root: Path, plan_path: Path, export_dir: Path,
                   schema: Path, output: Path, *, execute: bool = False,
                   merger_factory=None) -> dict:
    if output.exists():
        raise ValueError(f"Refusing to overwrite existing consolidated output: {output}")
    summary, files = build_consolidated_p0(
        batch_root, plan_path, export_dir, schema, merger_factory=merger_factory)
    if execute:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".p0-consolidated-", dir=output.parent) as temp:
            staging = Path(temp) / "complete"
            staging.mkdir()
            for name, raw in files.items():
                with (staging / name).open("xb") as handle:
                    handle.write(raw)
                if sha((staging / name).read_bytes()) != sha(raw):
                    raise ValueError(f"Staged file integrity mismatch: {name}")
            if output.exists():
                raise ValueError(f"Refusing to overwrite existing consolidated output: {output}")
            staging.rename(output)
    return {**summary, "mode": "execute" if execute else "dry-run", "saved": execute,
            "output_directory": str(output) if execute else None}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-root", type=Path,
                        default=Path("local_sources") / "targeted_backfill")
    parser.add_argument("--plan-file", type=Path,
                        default=Path("local_sources") / "backfill_plans"
                        / "observed-2026-11-27-28.json")
    parser.add_argument("--export-dir", type=Path,
                        default=Path("local_sources") / "reconstructed" / "observed-processes-1")
    parser.add_argument("--schema", type=Path,
                        default=Path("local_sources") / "schemas"
                        / "verified-release-schema-1" / "release-schema.json")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("local_sources") / "reconstructed" / "p0-consolidated-1")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(consolidate_p0(
            args.batch_root, args.plan_file, args.export_dir, args.schema,
            args.output_dir, execute=args.execute), indent=2))
    except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"P0 consolidation failed: {exc}\n")


if __name__ == "__main__":
    main()
