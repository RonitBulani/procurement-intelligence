"""Select a new priority Find a Tender OCID absent from verified pilot snapshot.

Offline only. Revalidates the saved P0/P1 priority plan against immutable
source export, and excludes OCIDs already in the incremental snapshot.
Selection authorizes neither download nor local/cloud mutation.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.audit_ocds_generation_checkpoints import audit as audit_checkpoints
from scripts.plan_ocds_history_backfill import plan_backfill
from scripts.plan_ocds_incremental_warehouse import sha
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot
from scripts.retrieve_targeted_ocds_history import resource_url


def shortlist(snapshot: Path, receipt_dir: Path, proposal_dir: Path,
              plan_file: Path, export_dir: Path, *, limit: int = 3):
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 3:
        raise ValueError("Candidate limit must be 1-3")
    manifest, rows, _ = load_snapshot(snapshot)
    audit = audit_checkpoints(snapshot, receipt_dir, proposal_dir)
    if (len(audit["checkpoints"]) != 3
            or any(item["status"] != "VALIDATED" for item in audit["checkpoints"])):
        raise ValueError("Base generation local evidence incomplete")
    original = plan_file.read_bytes()
    saved = json.loads(original)
    reference = plan_backfill(export_dir)
    if (saved.get("status") != "VERIFIED_BACKFILL_PLAN"
            or saved.get("items") != reference["items"]
            or saved.get("items_sha256") != reference["items_sha256"]
            or saved.get("source_export_manifest_sha256")
            != reference["source_export_manifest_sha256"]
            or saved.get("priority_counts") != reference["priority_counts"]):
        raise ValueError("Saved priority plan is stale or differs from export")
    present = set(manifest["ocid_sources"])
    if present != {r["ocid"] for r in rows["processes"]}:
        raise ValueError("Snapshot OCID provenance drift")
    priority_items = [item for item in reference["items"]
                      if item["priority"] in ("P0", "P1")]
    unseen = [item for item in priority_items if item["ocid"] not in present]
    candidates = [
        {"ocid": item["ocid"], "priority": item["priority"],
         "reasons": item["reasons"],
         "observed_release_count": item["observed_release_count"],
         "publisher_url": resource_url(item["ocid"])}
        for item in unseen[:limit]
    ]
    return {
        "status": ("OCDS_NEW_PRIORITY_OCID_OFFLINE_SHORTLIST"
                   if candidates else "OCDS_NEW_PRIORITY_OCID_NONE_ELIGIBLE"),
        "base_generation": audit["generation"],
        "base_manifest_sha256": sha((snapshot / "manifest.json").read_bytes()),
        "verified_export_manifest_sha256": reference["source_export_manifest_sha256"],
        "saved_priority_plan_sha256": sha(original),
        "priority_total": len(priority_items),
        "already_in_snapshot_priority": len(priority_items) - len(unseen),
        "eligible_unseen_priority": len(unseen),
        "candidates": candidates,
        "network_requests": 0,
        "local_changes": False, "cloud_changes": False,
        "capture_authorized": False,
        "automatic_cloud_loading_authorized": False,
        "reporting_publication_authorized": False,
        "next_action": ("Review new OCID and use separate immutable publisher capture"
                        if candidates else
                        "Refresh source discovery plan separately; no candidate selected"),
        "note": "P0/P1 denotes investigation priority, not proof missing history; candidates derive from a historical verified export.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-snapshot", required=True, type=Path)
    parser.add_argument("--base-receipt", required=True, type=Path)
    parser.add_argument("--base-proposal", required=True, type=Path)
    parser.add_argument("--plan-file", required=True, type=Path)
    parser.add_argument("--export-dir", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()
    try:
        print(json.dumps(shortlist(args.base_snapshot, args.base_receipt,
                                   args.base_proposal, args.plan_file,
                                   args.export_dir, limit=args.limit), indent=2))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, "Offline new-OCID selection stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
