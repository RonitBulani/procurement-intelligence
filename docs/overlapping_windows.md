# Comparing overlapping OCDS collection windows

Collect two windows that overlap in time, fully import them to the **same**
local SQLite database, and reconcile each one first. The comparison reads
SQLite in read-only mode and requires both checkpoints to be complete and
their page and release counts to match imported records.

Example second collection (a deliberately overlapping interval):

```powershell
python scripts/collect_ocds_updates.py `
  --updated-from "2026-11-27T23:00:00" `
  --updated-to "2026-11-28T01:00:00" `
  --limit 100 `
  --max-pages 5
```

This is a dry run; add `--execute` to fetch. If the collector reports
`completed: false`, run the same command with `--execute --resume`.
Do not import for cross-window reporting until it is complete:

```powershell
python scripts/store_ocds_releases.py `
  --input-dir "local_sources\\api_updates\\2026-11-27T23-00-00__2026-11-28T01-00-00" `
  --require-complete --execute
```

Reconcile that window using `scripts.reconcile_ocds_window` first.

Then run the report:

```powershell
python -m scripts.compare_ocds_windows `
  --first-window "local_sources\\api_updates\\2026-11-27T00-00-00__2026-11-27T23-59-59" `
  --second-window "local_sources\\api_updates\\2026-11-27T23-00-00__2026-11-28T01-00-00"
```

The report distinguishes overlapping `(ocid, release_id)` keys, identical
content hashes and changed payload hashes. Same release IDs with different
hashes remain separately stored. The report cannot by itself establish the
chronological ordering of conflicting payloads or whether a missing release
was cancelled. No BigQuery or Power BI changes are made.
