# Completed-window reconciliation

Before any window feeds downstream processing, run a **read-only** validation:

```powershell
python -m scripts.reconcile_ocds_window `
  --input-dir "local_sources\\api_updates\\2026-11-27T00-00-00__2026-11-27T23-59-59" `
  --database "local_sources\\ocds_releases.sqlite"
```

The validator requires an API checkpoint marked `completed: true`,
verifies every saved raw page against its checkpoint checksum, and opens
SQLite in read-only mode. It compares each page and every release occurrence
(including its position, OCID, release ID and content hash) with what the
database recorded. It also checks SQLite integrity, foreign keys, and
hashes of stored canonical release payloads.

`status: PASS` means **local ingestion reconciliation passed**, not that
the upstream API is independently complete or that the releases have been
compiled into full contracting-process records.

The reconciliation fails non-zero if it discovers missing, altered or
unexpected imported pages or release occurrences. It never modifies the
database, creates BigQuery tables or alters Power BI reporting.
