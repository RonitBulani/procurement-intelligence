"""Immutable event-file journal for non-atomic versioned BigQuery load jobs.

Each event is an fsynced, create-only JSON file. START_INTENT is written
before submitting a BigQuery job, allowing unknown outcomes to be identified
even if execution crashes before a job ID is observed. No automatic retries.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from scripts.plan_ocds_incremental_warehouse import sha
from scripts.prepare_ocds_analytical_rows import TABLES, stable_json

EVENTS = ("START_INTENT", "JOB_SUBMITTED", "METADATA_VERIFIED")
PATTERN = re.compile(r"^([0-9]{3})_(START_INTENT|JOB_SUBMITTED|METADATA_VERIFIED)_(\w+)\.json$")


def _read(journal: Path):
    if not journal.is_dir():
        raise ValueError("No journal directory")
    events = []
    entries = sorted(journal.iterdir())
    for path in entries:
        found = PATTERN.fullmatch(path.name)
        if not path.is_file() or found is None:
            raise ValueError("Unexpected journal file: " + path.name)
        seq, kind, table = found.groups()
        if table not in TABLES or int(seq) != len(events):
            raise ValueError("Journal filename/sequence drift")
        blob = path.read_bytes()
        data = json.loads(blob)
        if (data.get("event") != kind or data.get("table") != table
                or data.get("sequence") != len(events)
                or data.get("status") != "LOCAL_JOB_JOURNAL_EVENT"
                or not isinstance(data.get("timestamp_utc"), str)
                or not data["timestamp_utc"].endswith("Z")
                or not isinstance(data.get("generation"), str)
                or not isinstance(data.get("source_manifest_sha256"), str)
                or not isinstance(data.get("destination"), str)):
            raise ValueError("Invalid journal event contents")
        if kind in ("JOB_SUBMITTED", "METADATA_VERIFIED") and not data.get("job_id"):
            raise ValueError("Journal job ID missing")
        events.append((data, sha(blob)))
    return events


def inspect(journal: Path, *, generation: str, source_manifest_sha256: str,
            table_targets: dict, expected_rows: dict):
    events = _read(journal)
    states = {table: "NOT_STARTED" for table in TABLES}
    job_ids = {}
    for item, fingerprint in events:
        table, kind = item["table"], item["event"]
        if (item["generation"] != generation
                or item["source_manifest_sha256"] != source_manifest_sha256
                or item["destination"] != table_targets[table]
                or item["expected_rows"] != expected_rows[table]):
            raise ValueError("Journal lineage/destination/count drift")
        state = states[table]
        if kind == "START_INTENT":
            if state != "NOT_STARTED" or expected_rows[table] == 0:
                raise ValueError("Duplicate or invalid journal start")
            states[table] = "STARTED_UNCERTAIN"
        elif kind == "JOB_SUBMITTED":
            if state != "STARTED_UNCERTAIN":
                raise ValueError("Job submitted out of sequence")
            if item["job_id"] in job_ids.values():
                raise ValueError("Duplicate journal job identifier")
            job_ids[table] = item["job_id"]
            states[table] = "SUBMITTED_UNCERTAIN"
        else:
            if state != "SUBMITTED_UNCERTAIN" or item["job_id"] != job_ids[table]:
                raise ValueError("Job verified out of sequence")
            states[table] = "METADATA_VERIFIED"
    return {"status": "OCDS_VERSIONED_LOAD_LOCAL_JOURNAL_AUDIT",
            "generation": generation, "event_count": len(events),
            "states": {table: ("EMPTY_NO_JOB" if expected_rows[table] == 0 else states[table])
                       for table in TABLES},
            "job_ids": job_ids,
            "manual_review_required": any(
                states[t] in ("STARTED_UNCERTAIN", "SUBMITTED_UNCERTAIN")
                for t in TABLES),
            "cloud_changes": False, "automatic_retry_authorized": False,
            "reporting_publication_authorized": False}


def append(journal: Path, *, generation: str, source_manifest_sha256: str,
           table_targets: dict, expected_rows: dict, table: str, event: str,
           job_id: str | None = None):
    if table not in TABLES or event not in EVENTS:
        raise ValueError("Unknown journal event/table")
    if event != "START_INTENT" and not job_id:
        raise ValueError("Job ID required")
    if event == "START_INTENT" and job_id:
        raise ValueError("Cannot assign job ID before submission")
    journal.mkdir(parents=True, exist_ok=True)
    observed = inspect(journal, generation=generation,
                       source_manifest_sha256=source_manifest_sha256,
                       table_targets=table_targets, expected_rows=expected_rows)
    expected_prior = {"START_INTENT": "NOT_STARTED",
                      "JOB_SUBMITTED": "STARTED_UNCERTAIN",
                      "METADATA_VERIFIED": "SUBMITTED_UNCERTAIN"}[event]
    if observed["states"][table] != expected_prior:
        raise ValueError("Journal event transition refused: " + table + "/" + event)
    if event == "METADATA_VERIFIED" and observed["job_ids"].get(table) != job_id:
        raise ValueError("Journal job ID mismatch")
    if event == "JOB_SUBMITTED" and job_id in observed["job_ids"].values():
        raise ValueError("Journal duplicate job ID")
    seq = observed["event_count"]
    if seq >= 1000:
        raise ValueError("Journal capacity exceeded")
    payload = {
        "status": "LOCAL_JOB_JOURNAL_EVENT",
        "sequence": seq, "event": event, "table": table,
        "generation": generation,
        "source_manifest_sha256": source_manifest_sha256,
        "destination": table_targets[table],
        "expected_rows": expected_rows[table],
        "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    if job_id:
        payload["job_id"] = job_id
    path = journal / f"{seq:03d}_{event}_{table}.json"
    with path.open("xb") as handle:
        handle.write(stable_json(payload))
        handle.flush()
        os.fsync(handle.fileno())
    return {"event": event, "table": table, "sequence": seq, "journal": str(journal)}


def initialize(journal: Path):
    """Create a fresh journal only; existing dirs are never reused for a new run."""
    journal.mkdir(parents=True, exist_ok=False)
