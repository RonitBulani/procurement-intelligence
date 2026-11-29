"""Consolidate all audited P1 histories on top of immutable P0.

The default is a fully offline, read-only preflight. --execute writes a NEW,
non-overwriting P0+P1 analytical snapshot using an atomic staging directory.

The captured publisher responses and the P0 snapshot are not modified. The
one approved source numerical overflow is omitted only in the derived P1
analytical releases, with a per-release, source-linked omission ledger.
This does not establish full lifetime coverage, spend or final awards.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import tempfile
from pathlib import Path

from scripts.audit_ocds_numeric_interoperability import nonfinite_paths
from scripts.audit_real_ocds_compilation import (
    check_compiled_process, content_hash,
)
from scripts.audit_targeted_ocds_backfill import (
    audit_batch, inspect_history, quality,
)
from scripts.consolidate_p0_ocds_backfill import (
    add_release_identity, assess_processes, semantic_review_flags,
)
from scripts.plan_ocds_history_backfill import plan_backfill
from scripts.prepare_ocds_processes import stable_json
from scripts.project_ocds_numeric_for_analysis import safe_analytical_projection
from scripts.retrieve_targeted_ocds_history import sha
from scripts.store_ocds_releases import canonical_release
from scripts.verify_observed_ocds_export import validate_export


P1_BATCH_NAME = re.compile(r"^p1-start-(\d{3})-count-(\d{3})$")

P0_FILENAMES = frozenset({
    "prepared-processes.json", "compiled-processes.json",
    "process-provenance.json", "consolidation-audit.json",
})


def find_complete_p1_batches(batch_root: Path, total: int) -> list[Path]:
    """Reject missing, repeated, overlarge and out-of-range P1 selections."""
    if not batch_root.is_dir():
        raise ValueError(f"Missing targeted history root: {batch_root}")
    found = []
    coverage = {}
    for folder in sorted(batch_root.iterdir()):
        match = P1_BATCH_NAME.fullmatch(folder.name)
        if not match:
            continue
        if not folder.is_dir():
            raise ValueError(f"P1 selection is not a directory: {folder}")
        start, count = map(int, match.groups())
        if not 1 <= count <= 3 or start + count > total:
            raise ValueError(f"Invalid P1 batch selection: {folder.name}")
        for index in range(start, start + count):
            if index in coverage:
                raise ValueError(f"Overlapping P1 selection at index {index}")
            coverage[index] = folder
        found.append((start, folder))
    missing = sorted(set(range(total)) - set(coverage))
    if missing:
        raise ValueError(f"Incomplete P1 coverage, missing indices: {missing}")
    if not found:
        raise ValueError("No completed P1 batches found")
    return [folder for _, folder in sorted(found)]


def verified_p0_snapshot(p0_dir: Path, source: dict, plan: dict) -> tuple[list, list, list, dict]:
    """Check *all* P0 file bytes and lineage before using the old snapshot."""
    manifest_file = p0_dir / "manifest.json"
    manifest_raw = manifest_file.read_bytes()
    manifest = json.loads(manifest_raw)
    if manifest.get("status") != "P0_CONSOLIDATED_OBSERVED_HISTORY_EXPORT":
        raise ValueError("Input is not the audited immutable P0 snapshot")
    if (manifest.get("source_export_manifest_sha256") != source["manifest_sha256"]
            or manifest.get("source_backfill_plan_items_sha256") != plan["items_sha256"]
            or manifest.get("p0_processes") != plan["priority_counts"]["P0"]
            or manifest.get("all_processes") != source["processes"]
            or manifest.get("compiler") != "ocdsmerge==0.8.0"):
        raise ValueError("P0 manifest does not match the source export and plan")
    if set(manifest.get("file_sha256", {})) != P0_FILENAMES:
        raise ValueError("P0 checksum inventory has unexpected files")

    objects = {}
    for name in sorted(P0_FILENAMES):
        raw = (p0_dir / name).read_bytes()
        if sha(raw) != manifest["file_sha256"][name]:
            raise ValueError(f"P0 snapshot file fingerprint mismatch: {name}")
        objects[name] = json.loads(raw)
    if (sha((p0_dir / "prepared-processes.json").read_bytes())
            != manifest["prepared_sha256"]
            or sha((p0_dir / "compiled-processes.json").read_bytes())
            != manifest["compiled_sha256"]):
        raise ValueError("P0 prepared/compiled SHA-256 differs from its manifest")

    prepared = objects["prepared-processes.json"]
    compiled = objects["compiled-processes.json"]
    provenance = objects["process-provenance.json"]
    report = objects["consolidation-audit.json"]
    if (report.get("status") != "P0_CONSOLIDATION_VALIDATED"
            or report.get("consolidated_release_versions") != manifest.get("releases")
            or report.get("recovered_release_versions")
            != manifest.get("recovered_release_versions")
            or report.get("p0_processes") != len(provenance)
            or report.get("source_compiled_sha256") != source["compiled_sha256"]):
        raise ValueError("P0 consolidation audit/manifest disagree")
    if len(prepared) != source["processes"] or len(compiled) != source["processes"]:
        raise ValueError("P0 snapshot lost procurement processes")
    keys = [row["ocid"] for row in prepared]
    if (keys != sorted(set(keys))
            or keys != [row["ocid"] for row in compiled]):
        raise ValueError("P0 prepared/compiled process IDs disagree")
    if sum(len(row["releases"]) for row in prepared) != manifest["releases"]:
        raise ValueError("P0 stored release total differs from manifest")
    if assess_processes(prepared, compiled) != report["quality_after"]:
        raise ValueError("P0 saved process-quality summary is inconsistent")
    if len({row["ocid"] for row in provenance}) != len(provenance):
        raise ValueError("P0 provenance repeats a procurement process")
    return prepared, compiled, provenance, manifest


def p1_review_flags(releases: list[dict], compiled: dict,
                    omissions: list[dict]) -> list[str]:
    """Conservative review signals, not declarations of spend or correctness."""
    flags = set(semantic_review_flags(releases))
    if omissions:
        flags.add("derived_numeric_omissions_require_provenance")
    tender = compiled.get("tender") or {}
    if tender.get("status") in ("planning", "planned"):
        flags.add("planning_stage_not_confirmed_spend")
    if tender.get("status") == "active":
        flags.add("active_tender_not_confirmed_spend")
    if any(a.get("status") == "pending" for a in compiled.get("awards", [])
           if isinstance(a, dict)):
        flags.add("pending_award_requires_follow_up")
    if any(
        r.get("tag") and (set(r["tag"]) & {
            "contractUpdate", "contractAmendment", "awardUpdate"
        })
        for r in releases
    ):
        flags.add("award_or_contract_update_requires_version_review")
    if any(isinstance(c, dict) and c.get("amendments")
           for c in compiled.get("contracts", [])):
        flags.add("contract_amendment_values_not_additive")
    value = tender.get("value") or {}
    if (isinstance(value, dict) and value.get("amount") in (0, 1)
            and tender.get("status") in ("planned", "planning")):
        flags.add("nominal_planning_value_requires_review")
    classification = tender.get("classification") or {}
    item_cpv = any(
        a.get("scheme") == "CPV"
        for item in tender.get("items", []) if isinstance(item, dict)
        for a in item.get("additionalClassifications", []) if isinstance(a, dict)
    )
    if not (isinstance(classification, dict) and classification.get("id")) and item_cpv:
        flags.add("item_cpv_present_top_level_classification_missing")
    if any(
        "already been awarded" in str(a.get("description", "")).lower()
        for r in releases for a in (r.get("tender") or {}).get("amendments", [])
        if isinstance(a, dict)
    ) and not compiled.get("awards"):
        flags.add("narrative_only_award_without_structured_award")
    return sorted(flags)


def build_combined_p0_p1(batch_root: Path, plan_path: Path,
                         source_dir: Path, p0_dir: Path, schema: Path,
                         *, merger_factory=None) -> tuple[dict, dict[str, bytes]]:
    """Verify every batch, preserve every P0 version, and compile safe P1 copies."""
    source = validate_export(source_dir)
    plan = plan_backfill(source_dir)
    saved_plan_raw = plan_path.read_bytes()
    if json.loads(saved_plan_raw) != plan:
        raise ValueError("Saved historical-backfill plan differs from verified original")
    p0_prepared, p0_compiled, p0_provenance, p0_manifest = verified_p0_snapshot(
        p0_dir, source, plan
    )
    source_manifest = json.loads((source_dir / "manifest.json").read_bytes())
    if (p0_manifest["schema_sha256"] != source_manifest["schema_sha256"]
            or p0_manifest["schema_source_manifest_sha256"]
            != source_manifest["source_manifest_sha256"]):
        raise ValueError("P0 schema lineage differs from original source export")

    orig_rows = json.loads((source_dir / "prepared-processes.json").read_bytes())
    orig_compiled = json.loads((source_dir / "compiled-processes.json").read_bytes())
    orig_release_map = {row["ocid"]: row["releases"] for row in orig_rows}
    orig_compiled_map = {row["ocid"]: row["compiled_release"] for row in orig_compiled}
    p0_release_map = {row["ocid"]: row["releases"] for row in p0_prepared}
    p0_compiled_map = {row["ocid"]: row["compiled_release"] for row in p0_compiled}
    p0_targets = {x["ocid"] for x in plan["items"] if x["priority"] == "P0"}
    p1_items = [x for x in plan["items"] if x["priority"] == "P1"]
    p1_targets = {x["ocid"] for x in p1_items}
    if (set(orig_release_map) != set(p0_release_map)
            or set(p0_compiled_map) != set(orig_compiled_map)
            or p0_targets != {r["ocid"] for r in p0_provenance}):
        raise ValueError("P0 snapshot process population/provenance differs from original")
    for ocid in orig_release_map:
        original_versions = {
            r["id"]: canonical_release(r)[2] for r in orig_release_map[ocid]
        }
        current_versions = {
            r["id"]: canonical_release(r)[2] for r in p0_release_map[ocid]
        }
        if any(current_versions.get(rid) != fingerprint
               for rid, fingerprint in original_versions.items()):
            raise ValueError(f"P0 snapshot failed to preserve baseline versions: {ocid}")
        if ocid not in p0_targets:
            if current_versions != original_versions or (
                content_hash(p0_compiled_map[ocid])
                != content_hash(orig_compiled_map[ocid])
            ):
                raise ValueError(f"P0 unexpectedly changed a non-P0 process: {ocid}")

    identities = {}
    for group in p0_prepared:
        for release in group["releases"]:
            if not add_release_identity(identities, release):
                raise ValueError(f"Repeated P0 snapshot release: {group['ocid']}")
    batches = find_complete_p1_batches(batch_root, len(p1_items))
    if merger_factory is None:
        import ocdsmerge
        merger_factory = lambda: ocdsmerge.Merger(schema=str(schema.resolve()))

    changed_prepared = {}
    changed_compiled = {}
    processed = {}
    batch_provenance = []
    total_omissions = 0
    for batch in batches:
        audit = audit_batch(batch, plan_path, source_dir, schema, merger_factory)
        if (audit["status"] != "BACKFILL_CANDIDATE_AUDIT_PASS"
                or audit["source_export_manifest_sha256"] != source["manifest_sha256"]
                or audit["source_compiled_sha256"] != source["compiled_sha256"]
                or audit["schema_sha256"] != p0_manifest["schema_sha256"]
                or audit["source_manifest_sha256"] != p0_manifest["schema_source_manifest_sha256"]
                or audit["compiler"] != p0_manifest["compiler"]
                or not audit["analytical_compiled_strict_json_safe"]):
            raise ValueError(f"P1 batch has different provenance or failed audit: {batch}")
        manifest_raw = (batch / "manifest.json").read_bytes()
        manifest = json.loads(manifest_raw)
        if (manifest.get("priority") != "P1"
                or len(audit["details"]) != len(manifest.get("targets", []))):
            raise ValueError(f"Unexpected P1 batch contents: {batch}")
        batch_provenance.append({
            "directory": batch.name,
            "manifest_sha256": sha(manifest_raw),
            "processes": audit["processes_audited"],
            "new_release_versions": audit["new_release_versions"],
            "analytical_projection_omissions": audit["analytical_projection_omissions"],
        })
        for detail in audit["details"]:
            ocid = detail["ocid"]
            if ocid not in p1_targets or ocid in processed:
                raise ValueError(f"Unexpected or repeated P1 process: {ocid}")
            if p0_release_map[ocid] != orig_release_map[ocid]:
                raise ValueError(f"P1 original input altered in P0: {ocid}")
            raw = (batch / f"{ocid}.json").read_bytes()
            source_releases, inspected = inspect_history(orig_release_map[ocid], raw, ocid)
            if (inspected["new_release_ids"] != detail["new_release_ids"]
                    or len(source_releases) != detail["returned_releases"]):
                raise ValueError(f"P1 captured releases changed since audit: {ocid}")
            added = sum(int(add_release_identity(identities, release))
                        for release in source_releases)
            if added != detail["new_release_versions"]:
                raise ValueError(f"New release identities do not reconcile: {ocid}")

            derived_releases, ledger = safe_analytical_projection(source_releases, raw)
            if ledger != detail["analytical_projection_omissions"]:
                raise ValueError(f"Numerical omission ledger disagrees with audit: {ocid}")
            rebuilt = merger_factory().create_compiled_release(
                copy.deepcopy(derived_releases)
            )
            check_compiled_process(rebuilt, ocid)
            if content_hash(rebuilt) != detail["analytical_compiled_sha256"]:
                raise ValueError(f"Derived merge differs from audited version: {ocid}")
            if nonfinite_paths(rebuilt) or nonfinite_paths(derived_releases):
                raise ValueError(f"Nonfinite numeric remains in derived process: {ocid}")
            if not detail["new_release_versions"] and not ledger:
                if content_hash(rebuilt) != content_hash(p0_compiled_map[ocid]):
                    raise ValueError(f"Single-release P1 was unexpectedly altered: {ocid}")
            json.dumps(rebuilt, allow_nan=False)
            json.dumps(derived_releases, allow_nan=False)
            changed_prepared[ocid] = derived_releases
            changed_compiled[ocid] = rebuilt
            total_omissions += len(ledger)
            processed[ocid] = {
                "ocid": ocid,
                "priority": "P1",
                "batch": batch.name,
                "raw_capture_sha256": sha(raw),
                "batch_manifest_sha256": sha(manifest_raw),
                "original_release_count": detail["previously_observed_releases"],
                "consolidated_release_count": len(derived_releases),
                "new_release_ids": detail["new_release_ids"],
                "original_compiled_sha256": content_hash(p0_compiled_map[ocid]),
                "recompiled_sha256": content_hash(rebuilt),
                "original_quality": quality(p0_compiled_map[ocid]),
                "consolidated_quality": quality(rebuilt),
                "analytical_projection_omissions": ledger,
                "semantic_review_flags": p1_review_flags(
                    source_releases, rebuilt, ledger
                ),
            }

    if set(processed) != p1_targets:
        raise ValueError("Not all P1 processes have been independently audited")
    prepared = [
        {"ocid": row["ocid"],
         "releases": changed_prepared.get(row["ocid"], row["releases"])}
        for row in p0_prepared
    ]
    compiled = [
        {"ocid": row["ocid"],
         "compiled_release": changed_compiled.get(row["ocid"], row["compiled_release"])}
        for row in p0_compiled
    ]
    p1_recovered = sum(len(row["new_release_ids"]) for row in processed.values())
    final_total = sum(len(row["releases"]) for row in prepared)
    if (len(prepared) != source["processes"]
            or len(compiled) != source["processes"]
            or final_total != p0_manifest["releases"] + p1_recovered
            or len(identities) != final_total):
        raise ValueError("P0+P1 total process/release identity reconciliation failed")
    for row in prepared:
        if len({release["id"] for release in row["releases"]}) != len(row["releases"]):
            raise ValueError(f"Duplicate derived release ID in {row['ocid']}")
    before = assess_processes(p0_prepared, p0_compiled)
    after = assess_processes(prepared, compiled)
    if (after["processes_missing_top_level_buyer"] > before["processes_missing_top_level_buyer"]
            or after["unresolved_contract_award_references"]
            > before["unresolved_contract_award_references"]):
        raise ValueError("Combined snapshot introduced a buyer/award-reference defect")

    p1_provenance = [processed[ocid] for ocid in sorted(processed)]
    provenance = sorted(p0_provenance + p1_provenance, key=lambda r: r["ocid"])
    flagged = [
        {"ocid": row["ocid"], "priority": row.get("priority", "P0"),
         "flags": row["semantic_review_flags"],
         "batch": row["batch"]}
        for row in provenance if row.get("semantic_review_flags")
    ]
    summary = {
        "status": "P0_P1_CONSOLIDATION_VALIDATED",
        "source_export_manifest_sha256": source["manifest_sha256"],
        "source_prepared_sha256": source["prepared_sha256"],
        "source_compiled_sha256": source["compiled_sha256"],
        "source_backfill_plan_sha256": sha(saved_plan_raw),
        "source_backfill_plan_items_sha256": plan["items_sha256"],
        "p0_source_manifest_sha256": sha((p0_dir / "manifest.json").read_bytes()),
        "p0_source_prepared_sha256": p0_manifest["prepared_sha256"],
        "p0_source_compiled_sha256": p0_manifest["compiled_sha256"],
        "schema_sha256": p0_manifest["schema_sha256"],
        "schema_source_manifest_sha256": p0_manifest["schema_source_manifest_sha256"],
        "compiler": p0_manifest["compiler"],
        "original_processes": source["processes"],
        "p0_processes": len(p0_provenance),
        "p1_processes": len(processed),
        "p1_batches": len(batches),
        "baseline_observed_releases": source["releases"],
        "p0_recovered_release_versions": p0_manifest["recovered_release_versions"],
        "p1_recovered_release_versions": p1_recovered,
        "combined_release_versions": final_total,
        "p1_processes_with_no_new_release": sum(
            not row["new_release_ids"] for row in p1_provenance
        ),
        "analytical_projection_omissions": total_omissions,
        "semantic_review_processes": len(flagged),
        "quality_before_p1": before,
        "quality_after_p1": after,
        "p1_batches_provenance": batch_provenance,
        "limitations": [
            "This is a derived analytical snapshot; the raw publisher data is unchanged.",
            "The two known 1e9999 overflow fields may only be omitted with audit provenance.",
            "All source histories are limited to API availability; lifetime coverage is unproven.",
            "Tender estimates, framework maxima, award values and paid expenditure differ.",
            "Revised, pending, cancelled, amended and narrative-only awards need human review.",
            "No contract value, amendment or release was treated as spend or added together.",
            "No SQLite, P0, cloud platform, dashboard or main-branch data was modified.",
        ],
    }
    payloads = {
        "prepared-processes.json": prepared,
        "compiled-processes.json": compiled,
        "process-provenance.json": provenance,
        "semantic-review.json": flagged,
        "consolidation-audit.json": summary,
    }
    for name, item in payloads.items():
        json.dumps(item, allow_nan=False)
    files = {name: stable_json(item) for name, item in payloads.items()}
    manifest = {
        "status": "P0_P1_CONSOLIDATED_OBSERVED_HISTORY_EXPORT",
        "source_export_manifest_sha256": summary["source_export_manifest_sha256"],
        "p0_source_manifest_sha256": summary["p0_source_manifest_sha256"],
        "source_backfill_plan_items_sha256": plan["items_sha256"],
        "schema_sha256": summary["schema_sha256"],
        "schema_source_manifest_sha256": summary["schema_source_manifest_sha256"],
        "compiler": summary["compiler"],
        "p0_processes": len(p0_provenance),
        "p1_processes": len(processed),
        "all_processes": len(prepared),
        "releases": final_total,
        "p0_recovered_release_versions": p0_manifest["recovered_release_versions"],
        "p1_recovered_release_versions": p1_recovered,
        "analytical_projection_omissions": total_omissions,
        "p1_batches_provenance": batch_provenance,
        "prepared_sha256": sha(files["prepared-processes.json"]),
        "compiled_sha256": sha(files["compiled-processes.json"]),
        "file_sha256": {
            name: sha(raw) for name, raw in sorted(files.items())
        },
        "caveat": "Versioned derived analytical candidate, not complete lifetime "
                  "coverage, verified spend, or proof that awards are signed.",
    }
    files["manifest.json"] = stable_json(manifest)
    summary["combined_prepared_sha256"] = manifest["prepared_sha256"]
    summary["combined_compiled_sha256"] = manifest["compiled_sha256"]
    return summary, files


def consolidate_p0_p1(batch_root: Path, plan_path: Path, source_dir: Path,
                      p0_dir: Path, schema: Path, output: Path,
                      *, execute: bool = False, merger_factory=None) -> dict:
    if output.exists():
        raise ValueError(f"Refusing to overwrite existing combined output: {output}")
    summary, files = build_combined_p0_p1(
        batch_root, plan_path, source_dir, p0_dir, schema,
        merger_factory=merger_factory,
    )
    if execute:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".p0-p1-", dir=output.parent) as temp:
            stage = Path(temp) / "validated"
            stage.mkdir()
            for name, raw in files.items():
                with (stage / name).open("xb") as handle:
                    handle.write(raw)
                if sha((stage / name).read_bytes()) != sha(raw):
                    raise ValueError(f"Staged file integrity mismatch: {name}")
            if output.exists():
                raise ValueError(f"Refusing to overwrite existing combined output: {output}")
            stage.rename(output)
    return {**summary,
            "mode": "execute" if execute else "dry-run",
            "saved": bool(execute),
            "output_directory": str(output) if execute else None}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-root", type=Path, default=Path(
        "local_sources") / "targeted_backfill")
    parser.add_argument("--plan-file", type=Path, default=Path(
        "local_sources") / "backfill_plans" / "observed-2026-11-27-28.json")
    parser.add_argument("--source-dir", type=Path, default=Path(
        "local_sources") / "reconstructed" / "observed-processes-1")
    parser.add_argument("--p0-dir", type=Path, default=Path(
        "local_sources") / "reconstructed" / "p0-consolidated-1")
    parser.add_argument("--schema", type=Path, default=Path(
        "local_sources") / "schemas" / "verified-release-schema-1" / "release-schema.json")
    parser.add_argument("--output-dir", type=Path, default=Path(
        "local_sources") / "reconstructed" / "p0-p1-consolidated-1")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        result = consolidate_p0_p1(
            args.batch_root, args.plan_file, args.source_dir,
            args.p0_dir, args.schema, args.output_dir, execute=args.execute,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"P0+P1 consolidation failed: {exc}\n")


if __name__ == "__main__":
    main()
