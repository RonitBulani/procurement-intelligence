"""Plan a complete, immutable BigQuery snapshot generation (OFFLINE ONLY).

No BigQuery operations; never overwrite a prior lab/staging table. The
generation is addressed by manifest SHA256. Actual create-only table loads,
independent readback and publication pointer are separate future steps.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION
from scripts.plan_ocds_incremental_warehouse import sha
from scripts.prepare_ocds_analytical_rows import TABLES
from scripts.reconcile_ocds_incremental_snapshot import load_snapshot

VERSIONED_DATASET = PROJECT + ".procurement_ocds_incremental_versions"


def plan_generation(directory: Path):
    manifest, rows, _ = load_snapshot(directory)
    fingerprint = sha((directory / "manifest.json").read_bytes())
    generation = "v_" + fingerprint[:24]
    targets = {name: VERSIONED_DATASET + "." + name + "__" + generation
               for name in TABLES}
    if len(set(targets.values())) != len(TABLES):
        raise ValueError("Nonunique versioned table names")
    if not all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name.split(".")[-1])
               for name in targets.values()):
        raise ValueError("Invalid versioned table identifiers")
    return {
        "status": "INCREMENTAL_VERSIONED_GENERATION_OFFLINE_PLAN",
        "source_manifest_sha256": fingerprint,
        "generation": generation,
        "project": PROJECT,
        "location": LOCATION,
        "proposed_dataset": VERSIONED_DATASET,
        "process_count": manifest["process_count"],
        "table_row_counts": {name: len(rows[name]) for name in TABLES},
        "table_targets": targets,
        "source_parent_manifest_sha256": manifest["parent_manifest_sha256"],
        "intended_load_policy": {
            "create_disposition": "CREATE_IF_NEEDED",
            "write_disposition": "WRITE_EMPTY",
            "immutable_generation_names": True,
            "must_verify_before_publication": True,
            "retention_warning": "Sandbox tables can expire after 60 days",
        },
        "cloud_changes": False,
        "dataset_created": False,
        "reporting_publication_authorized": False,
        "limitations": [
            "A multi-table generation is not atomically loaded",
            "The generation dataset and write executor are not yet provisioned",
            "No reliable published-version pointer is created here",
            "Never treat published tender values as paid expenditure",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(plan_generation(args.snapshot_dir), indent=2))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, "Versioned publication plan stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
