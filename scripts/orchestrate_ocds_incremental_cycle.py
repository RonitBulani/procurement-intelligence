"""Plan or locally create the next immutable OCDS snapshot from verified deltas.

Reuses the existing reconciliation implementation. No network/BigQuery access.
Refuses no-op generations, duplicate OCIDs, stale candidates, or unverified
base lineage. --execute-local-only writes ONLY a NEW local snapshot directory.
It NEVER provisions/loads or publishes a cloud generation.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.audit_ocds_generation_checkpoints import audit as audit_checkpoints
from scripts.plan_ocds_incremental_warehouse import load_candidate, sha
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot, reconcile


def plan_cycle(base: Path, candidates: list[Path], output: Path,
               *, receipt_dir: Path, proposal_dir: Path, execute_local_only=False):
    if not candidates:
        raise ValueError("At least one validated analytical candidate required")
    if output.exists():
        raise ValueError("Refusing to overwrite existing snapshot directory")
    base_manifest, _, _ = load_snapshot(base)
    evidence = audit_checkpoints(base, receipt_dir, proposal_dir)
    if (len(evidence["checkpoints"]) != 3
            or any(item["status"] != "VALIDATED" for item in evidence["checkpoints"])):
        raise ValueError("Base snapshot lacks complete local verification evidence")
    base_hash = sha((base / "manifest.json").read_bytes())
    updates = {}
    for candidate in candidates:
        manifest, _, _ = load_candidate(candidate)
        ocid = manifest["ocid"]
        if ocid in updates:
            raise ValueError("Duplicate candidate OCID in one cycle: " + ocid)
        fingerprint = sha((candidate / "manifest.json").read_bytes())
        updates[ocid] = {"candidate_manifest_sha256": fingerprint,
                         "changed": base_manifest["ocid_sources"].get(ocid) != fingerprint}
    changed = sorted(ocid for ocid, entry in updates.items() if entry["changed"])
    unchanged = sorted(ocid for ocid, entry in updates.items() if not entry["changed"])
    report = {
        "status": "OCDS_INCREMENTAL_CYCLE_OFFLINE_PLAN",
        "base_snapshot_manifest_sha256": base_hash,
        "base_generation": evidence["generation"],
        "output_dir": str(output),
        "changed_ocids": changed,
        "unchanged_ocids": unchanged,
        "candidate_manifest_hashes": {k: updates[k]["candidate_manifest_sha256"]
                                      for k in sorted(updates)},
        "new_generation_required": bool(changed),
        "cloud_changes": False,
        "automatic_cloud_loading_authorized": False,
        "live_selection_changed": False,
        "reporting_publication_authorized": False,
    }
    if not changed:
        return {**report, "status": "OCDS_INCREMENTAL_CYCLE_NO_CHANGE",
                "next_action": "No new snapshot or BigQuery generation needed"}
    if not execute_local_only:
        dry = reconcile(base, candidates, output, execute=False)
        if (dry["parent_manifest_sha256"] != base_hash
                or sorted(dry["changed_ocids"]) != changed
                or sorted(dry["unchanged_ocids"]) != unchanged):
            raise ValueError("Dry-run reconciliation differs from planned candidate changes")
        return {**report, "planned_table_row_counts": dry["table_row_counts"],
                "next_action": "Optional --execute-local-only saves new snapshot; no cloud writes"}
    result = reconcile(base, candidates, output, execute=True)
    if (result["status"] != "LOCAL_OCDS_SNAPSHOT_SAVED"
            or result["parent_manifest_sha256"] != base_hash
            or sorted(result["changed_ocids"]) != changed):
        raise ValueError("Saved snapshot reconciliation differs from expected lineage")
    return {**report, "status": "OCDS_INCREMENTAL_CYCLE_LOCAL_SNAPSHOT_SAVED",
            "new_snapshot_manifest_sha256": sha((output / "manifest.json").read_bytes()),
            "table_row_counts": result["table_row_counts"],
            "next_action": "Prepare new versioned generation offline; separate authorization needed for every cloud write"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-snapshot", required=True, type=Path)
    parser.add_argument("--base-receipt", required=True, type=Path)
    parser.add_argument("--base-proposal", required=True, type=Path)
    parser.add_argument("--candidate-dir", action="append", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--execute-local-only", action="store_true",
                        help="Create a NEW local snapshot only, never BigQuery")
    args = parser.parse_args()
    try:
        print(json.dumps(plan_cycle(
            args.base_snapshot, args.candidate_dir, args.output_dir,
            receipt_dir=args.base_receipt, proposal_dir=args.base_proposal,
            execute_local_only=args.execute_local_only), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Incremental cycle planning stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
