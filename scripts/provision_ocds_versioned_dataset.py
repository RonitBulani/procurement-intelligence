"""Prepare isolated versioned dataset; offline/read-only by default.

Execution creates only a NEW empty dataset, after a separate confirmation.
Does not touch any original warehouse, staging, pilot lab, models or reports.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.check_ocds_incremental_cloud import PROJECT, LOCATION
from scripts.create_ocds_incremental_lab import EXPIRY_MS
from scripts.load_ocds_bigquery_landing import check_billing_disabled
from scripts.plan_ocds_versioned_generation import VERSIONED_DATASET, plan_generation

CONFIRM = "CREATE_EMPTY_INCREMENTAL_VERSIONS_DATASET_ONLY"


def inspect_dataset(client):
    if client.project != PROJECT:
        raise ValueError("Wrong project")
    try:
        dataset = client.get_dataset(VERSIONED_DATASET)
    except Exception as exc:
        if getattr(exc, "code", None) == 404:
            return {"status": "VERSIONED_DATASET_MISSING", "objects": 0}
        raise
    if (dataset.project != PROJECT
            or dataset.dataset_id != VERSIONED_DATASET.split(".")[1]
            or dataset.location.lower() != LOCATION
            or dataset.default_table_expiration_ms != EXPIRY_MS):
        raise ValueError("Existing dataset identity/location/retention drift")
    objects = list(client.list_tables(dataset))
    if len({obj.table_id for obj in objects}) != len(objects):
        raise ValueError("Duplicate versioned objects")
    return {"status": "VERSIONED_DATASET_PRESENT",
            "objects": len(objects), "names": sorted(obj.table_id for obj in objects)}


def run(snapshot: Path, *, check=False, execute=False, confirmation=None,
        client=None, bigquery=None, billing_checker=check_billing_disabled):
    if check and execute:
        raise ValueError("Choose --check or --execute")
    if confirmation and not execute:
        raise ValueError("Confirmation only valid with execution")
    plan = plan_generation(snapshot)
    base = {
        "status": "VERSIONED_DATASET_OFFLINE_PLAN",
        "target": VERSIONED_DATASET,
        "location": LOCATION,
        "expiration_ms": EXPIRY_MS,
        "snapshot_sha256": plan["source_manifest_sha256"],
        "cloud_changes": False,
        "reporting_publication_authorized": False,
    }
    if not (check or execute):
        return base
    if execute:
        if confirmation != CONFIRM:
            raise ValueError("Requires exact --confirm-scope " + CONFIRM)
        billing_checker(PROJECT)
    if client is None or (execute and bigquery is None):
        from google.cloud import bigquery as bq
        if client is None:
            client = bq.Client(project=PROJECT)
        if bigquery is None:
            bigquery = bq
    inventory = inspect_dataset(client)
    if check:
        return {**base, "status": "VERSIONED_DATASET_METADATA_PREFLIGHT",
                "inventory": inventory}
    if inventory["status"] != "VERSIONED_DATASET_MISSING":
        raise ValueError("Create-only operation refuses existing dataset")
    dataset = bigquery.Dataset(VERSIONED_DATASET)
    dataset.location = LOCATION
    dataset.default_table_expiration_ms = EXPIRY_MS
    created = client.create_dataset(dataset, exists_ok=False, timeout=30)
    if (created.project != PROJECT or created.dataset_id != VERSIONED_DATASET.split(".")[1]
            or created.location.lower() != LOCATION
            or created.default_table_expiration_ms != EXPIRY_MS):
        raise ValueError("Created dataset metadata differs from plan")
    verified = inspect_dataset(client)
    if verified["status"] != "VERSIONED_DATASET_PRESENT" or verified["objects"] != 0:
        raise ValueError("Created dataset inventory drift; stop")
    return {**base, "status": "EMPTY_VERSIONED_DATASET_CREATED",
            "cloud_changes": True, "inventory": verified}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument("--check", action="store_true")
    opts.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-scope")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.snapshot_dir, check=args.check, execute=args.execute,
                             confirmation=args.confirm_scope), indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError,
            json.JSONDecodeError) as exc:
        parser.exit(1, "Versioned dataset preparation stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
