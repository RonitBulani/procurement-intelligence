"""Reconcile validated single-OCID candidates into an immutable local snapshot.

Dry-run by default. No network, BigQuery, reporting or billing writes.
Replaces ALL entity rows belonging to each affected OCID (including those
which have disappeared from a new version); never appends old related rows.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

from scripts.plan_ocds_incremental_warehouse import load_candidate, sha
from scripts.plan_ocds_warehouse_landing import check_value, check_bq_numeric
from scripts.prepare_ocds_analytical_rows import KEYS, TABLES, logical_schema, stable_json

FORMAT = "OCDS_INCREMENTAL_SNAPSHOT_V1"


def validate_rows(rows, spec):
    if set(rows) != set(TABLES) or spec != logical_schema():
        raise ValueError("Unexpected table set or logical schema")
    keys = {}
    for name in TABLES:
        keys[name] = set()
        for row in rows[name]:
            if not isinstance(row, dict) or set(row) != set(spec["tables"][name]["columns"]):
                raise ValueError("Unexpected fields in " + name)
            for field, kind in spec["tables"][name]["columns"].items():
                if not check_value(row[field], kind):
                    raise ValueError("Invalid typed field: " + name + "." + field)
                if kind == "decimal_string_nullable" and not check_bq_numeric(row[field]):
                    raise ValueError("Invalid BigQuery decimal: " + name + "." + field)
            if not isinstance(row.get("ocid"), str) or not row["ocid"]:
                raise ValueError("Missing OCID in " + name)
            key = tuple(row[field] for field in KEYS[name])
            if any(not isinstance(v, str) or not v for v in key) or key in keys[name]:
                raise ValueError("Invalid/duplicate composite key in " + name)
            keys[name].add(key)
    processes = {key[0] for key in keys["processes"]}
    for name in TABLES:
        if any(key[0] not in processes for key in keys[name]):
            raise ValueError("Orphan entity in " + name)
    for row in rows["award_lot_links"]:
        if ((row["ocid"], row["award_id"]) not in keys["awards"]
                or (row["ocid"], row["lot_id"]) not in keys["lots"]):
            raise ValueError("Orphan award-lot link")
    for row in rows["award_supplier_links"]:
        if ((row["ocid"], row["award_id"]) not in keys["awards"]
                or (row["ocid"], row["supplier_id"]) not in keys["parties"]):
            raise ValueError("Orphan award-supplier link")
    for row in rows["contracts"]:
        if row["award_id"] and (row["ocid"], row["award_id"]) not in keys["awards"]:
            raise ValueError("Orphan contract award")
    observed = {row["ocid"] for row in rows["release_events"]}
    if processes != observed:
        raise ValueError("Each process needs a release event")
    return {name: len(rows[name]) for name in TABLES}


def load_snapshot(folder: Path):
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if (manifest.get("format") != FORMAT or manifest.get("status") != "LOCAL_OCDS_SNAPSHOT_VALIDATED"
            or manifest.get("cloud_changes") is not False
            or manifest.get("reporting_publication_authorized") is not False):
        raise ValueError("Untrusted local snapshot manifest")
    names = {"logical-schema.json", *(name + ".jsonl" for name in TABLES)}
    hashes = manifest.get("file_sha256")
    if not isinstance(hashes, dict) or set(hashes) != names:
        raise ValueError("Snapshot inventory mismatch")
    blobs = {}
    for name in names:
        data = (folder / name).read_bytes()
        if sha(data) != hashes[name]:
            raise ValueError("Snapshot fingerprint drift in " + name)
        blobs[name] = data
    spec = json.loads(blobs["logical-schema.json"])
    rows = {name: [json.loads(line) for line in blobs[name + ".jsonl"].splitlines()]
            for name in TABLES}
    counts = validate_rows(rows, spec)
    if counts != manifest.get("table_row_counts") or len(rows["processes"]) != manifest.get("process_count"):
        raise ValueError("Snapshot count drift")
    provenance = manifest.get("ocid_sources")
    if (not isinstance(provenance, dict)
            or set(provenance) != {row["ocid"] for row in rows["processes"]}
            or any(not isinstance(h, str) or len(h) != 64 for h in provenance.values())):
        raise ValueError("Snapshot provenance drift")
    return manifest, rows, spec


def reconcile(base: Path | None, candidates: list[Path], output: Path, *, execute=False):
    if not candidates:
        raise ValueError("At least one verified candidate required")
    if output.exists():
        raise ValueError("Refusing to overwrite immutable output")
    if base is None:
        rows = {name: [] for name in TABLES}
        provenance = {}
        parent_hash = None
    else:
        prior, rows, _ = load_snapshot(base)
        provenance = dict(prior["ocid_sources"])
        parent_hash = sha((base / "manifest.json").read_bytes())
    updates = {}
    for folder in candidates:
        manifest, replacement, spec = load_candidate(folder)
        if spec != logical_schema():
            raise ValueError("Candidate schema drift")
        ocid = manifest["ocid"]
        if ocid in updates:
            raise ValueError("Duplicate OCID candidate in batch: " + ocid)
        updates[ocid] = (sha((folder / "manifest.json").read_bytes()), replacement)
    changed, unchanged = [], []
    for ocid, (fingerprint, replacement) in sorted(updates.items()):
        if provenance.get(ocid) == fingerprint:
            unchanged.append(ocid)
            continue
        for table in TABLES:
            rows[table] = [row for row in rows[table] if row["ocid"] != ocid]
            rows[table].extend(replacement[table])
        provenance[ocid] = fingerprint
        changed.append(ocid)
    for table in TABLES:
        rows[table].sort(key=lambda r: tuple(r[k] for k in KEYS[table]))
    counts = validate_rows(rows, logical_schema())
    files = {"logical-schema.json": stable_json(logical_schema())}
    for name in TABLES:
        files[name + ".jsonl"] = b"".join(stable_json(row) for row in rows[name])
    receipt = {
        "format": FORMAT, "status": "LOCAL_OCDS_SNAPSHOT_VALIDATED",
        "process_count": len(rows["processes"]),
        "table_row_counts": counts, "ocid_sources": dict(sorted(provenance.items())),
        "changed_ocids": changed, "unchanged_ocids": unchanged,
        "parent_manifest_sha256": parent_hash,
        "file_sha256": {name: sha(data) for name, data in sorted(files.items())},
        "cloud_changes": False, "reporting_publication_authorized": False,
        "limitations": [
            "Only explicit validated candidate OCIDs are included",
            "Observed publisher history may not be lifetime complete",
            "Published values are not proven procurement spending",
        ],
    }
    if execute:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".ocds-reconciled-", dir=output.parent) as tmp:
            folder = Path(tmp) / "snapshot"
            folder.mkdir()
            for name, data in {**files, "manifest.json": stable_json(receipt)}.items():
                with (folder / name).open("xb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
            if output.exists():
                raise ValueError("Output appeared during save")
            folder.rename(output)
        load_snapshot(output)
    return {
        **receipt, "status": "LOCAL_OCDS_SNAPSHOT_SAVED" if execute else "LOCAL_OCDS_SNAPSHOT_DRY_RUN",
        "output_dir": str(output) if execute else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-snapshot", type=Path)
    parser.add_argument("--candidate-dir", type=Path, action="append", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--execute", action="store_true", help="Save local immutable snapshot")
    args = parser.parse_args()
    try:
        print(json.dumps(reconcile(args.base_snapshot, args.candidate_dir,
                                   args.output_dir, execute=args.execute), indent=2))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, "Local OCDS reconciliation stopped: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
