"""Create an immutable, locally stored receipt after fresh cloud verification.

The receipt is evidence of a point-in-time comparison, not a guarantee of
future table availability, a signed attestation, or reporting publication.
Offline by default; --execute runs a bounded read-only query before writing
ONLY a new local receipt directory. No BigQuery or billing mutations.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from scripts.plan_ocds_incremental_warehouse import sha
from scripts.plan_ocds_versioned_generation import plan_generation
from scripts.prepare_ocds_analytical_rows import TABLES, stable_json
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot
from scripts.verify_ocds_versioned_generation import run as verify_generation

FORMAT = "OCDS_VERSIONED_GENERATION_VERIFICATION_RECEIPT_V1"


def validate_receipt(folder: Path, snapshot: Path):
    file_bytes = (folder / "receipt.json").read_bytes()
    data = json.loads(file_bytes)
    generation = plan_generation(snapshot)
    manifest, rows, _ = load_snapshot(snapshot)
    if (data.get("format") != FORMAT
            or data.get("status") != "VERSIONED_GENERATION_RECEIPT_SAVED"
            or data.get("generation") != generation["generation"]
            or data.get("source_manifest_sha256") != generation["source_manifest_sha256"]
            or data.get("target") != generation["proposed_dataset"]
            or data.get("table_targets") != generation["table_targets"]
            or data.get("table_row_counts") != manifest["table_row_counts"]
            or data.get("total_rows") != sum(len(rows[name]) for name in TABLES)
            or data.get("cloud_changes") is not False
            or data.get("reporting_publication_authorized") is not False
            or not isinstance(data.get("readback_job_id"), str)
            or not data["readback_job_id"]
            or not isinstance(data.get("verified_at_utc"), str)
            or not data["verified_at_utc"].endswith("Z")
            or set(data.get("table_comparisons", {})) != set(TABLES)):
        raise ValueError("Receipt identity, fields or lineage invalid")
    for name in TABLES:
        item = data["table_comparisons"][name]
        if item != {"rows": len(rows[name]), "exact_content_match": True}:
            raise ValueError("Receipt table match invalid: " + name)
    return data, sha(file_bytes)


def create_receipt(snapshot: Path, output: Path, *, execute=False, verifier=verify_generation):
    if output.exists():
        raise ValueError("Receipt directory exists; never overwrite evidence")
    plan = plan_generation(snapshot)
    manifest, rows, _ = load_snapshot(snapshot)
    initial = {
        "status": "VERSIONED_GENERATION_RECEIPT_OFFLINE_PLAN",
        "generation": plan["generation"],
        "source_manifest_sha256": plan["source_manifest_sha256"],
        "target": plan["proposed_dataset"],
        "table_row_counts": manifest["table_row_counts"],
        "output_dir": str(output),
        "cloud_changes": False,
        "reporting_publication_authorized": False,
    }
    if not execute:
        return initial
    checked = verifier(snapshot, check=True)
    if (checked.get("status") != "VERSIONED_GENERATION_FULL_CONTENT_VERIFIED"
            or checked.get("generation") != plan["generation"]
            or checked.get("source_manifest_sha256") != plan["source_manifest_sha256"]
            or checked.get("target") != plan["proposed_dataset"]
            or checked.get("expected_rows") != manifest["table_row_counts"]
            or checked.get("total_rows") != sum(len(rows[name]) for name in TABLES)
            or checked.get("cloud_changes") is not False
            or checked.get("reporting_publication_authorized") is not False
            or not checked.get("readback_job_id")
            or set(checked.get("tables", {})) != set(TABLES)):
        raise ValueError("Fresh verification does not match snapshot")
    for name in TABLES:
        if checked["tables"][name] != {"rows": len(rows[name]), "exact_content_match": True}:
            raise ValueError("Fresh verification table mismatch: " + name)
    receipt = {
        "format": FORMAT,
        "status": "VERSIONED_GENERATION_RECEIPT_SAVED",
        "generation": plan["generation"],
        "source_manifest_sha256": plan["source_manifest_sha256"],
        "parent_manifest_sha256": manifest["parent_manifest_sha256"],
        "target": plan["proposed_dataset"],
        "table_targets": plan["table_targets"],
        "table_row_counts": manifest["table_row_counts"],
        "total_rows": checked["total_rows"],
        "readback_job_id": checked["readback_job_id"],
        "table_comparisons": checked["tables"],
        "verified_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "cloud_changes": False,
        "reporting_publication_authorized": False,
        "scope": "historical point-in-time content evidence; no live publication",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-generation-receipt-", dir=output.parent) as tmp:
        stage = Path(tmp) / "receipt"
        stage.mkdir()
        with (stage / "receipt.json").open("xb") as handle:
            handle.write(stable_json(receipt))
            handle.flush()
            os.fsync(handle.fileno())
        if output.exists():
            raise ValueError("Receipt destination appeared during save")
        stage.rename(output)
    stored, fingerprint = validate_receipt(output, snapshot)
    return {**initial, "status": stored["status"],
            "receipt_sha256": fingerprint,
            "readback_job_id": stored["readback_job_id"],
            "total_rows": stored["total_rows"],
            "verified_at_utc": stored["verified_at_utc"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--execute", action="store_true",
                        help="Run a fresh read-only verification and save a new local receipt")
    args = parser.parse_args()
    try:
        print(json.dumps(create_receipt(args.snapshot_dir, args.output_dir,
                                        execute=args.execute), indent=2))
    except (OSError, ValueError, TypeError, KeyError, ImportError, TimeoutError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Versioned generation receipt stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
