# Incremental OCDS pipeline runner

The first orchestration stage connects two previously separate components:
the bounded Find a Tender API collector and the version-preserving SQLite
release store. It does **not** automatically refresh BigQuery or Power BI.

## Run a bounded window

From the repository root:

```powershell
python -m scripts.run_ocds_incremental `
  --updated-from "2026-11-27T00:00:00" `
  --updated-to "2026-11-27T23:59:59"
```

The default is a dry run. It makes no requests or file changes.

To collect the window and import it **only if pagination completes**:

```powershell
python -m scripts.run_ocds_incremental `
  --updated-from "2026-11-27T00:00:00" `
  --updated-to "2026-11-27T23:59:59" `
  --max-pages 2 --execute
```

If the collector reports `INCOMPLETE_NOT_PROMOTED`, nothing from that
window is imported into SQLite. Continue the same window with:

```powershell
python -m scripts.run_ocds_incremental `
  --updated-from "2026-11-27T00:00:00" `
  --updated-to "2026-11-27T23:59:59" `
  --max-pages 2 --execute --resume
```

Resume can be repeated until the API reports no next page. A completed
window can be rerun with `--resume` without duplicating identical release
versions. Raw pages and their checksums are kept under
`local_sources/api_updates/`; the SQLite database defaults to
`local_sources/ocds_releases.sqlite`, both kept outside Git. A successful
local promotion writes `local-run-report.json` to the window folder. The report
also includes a **pre-import delta plan** identifying newly observed release
versions, affected OCIDs and possible conflicting release identities. A durable `pending-promotion.json` journal is saved **before** the SQLite
import, so an interrupted run preserves the affected-OCID list even when
the records have already landed. Resuming the same window reuses that
journal rather than recalculating a misleading zero-change delta. A new
window with no new release versions still produces an empty delta. The
journal remains pending: **neither the local receipt nor a zero-change
rerun acknowledges downstream warehouse publication**. No warehouse
promotion is inferred from this plan.

## Safeguards and limits

- Incomplete windows are never promoted; the runner returns a nonzero exit
  code, suitable for a later scheduler.
- Source page checksum verification and SQLite duplicate handling are
  delegated to the existing, separately tested components.
- The collector has bounded retries and validates next-page URLs.
- Use one worker per local window/database. This is **not** yet a
  concurrency-safe scheduled pipeline.
- A complete *update window* does not imply complete lifetime history for
  the affected procurement processes.
- No BigQuery dataset or previously deployed dbt model is changed.
- If a saved journal disagrees with the requested window or database,
  execution stops for inspection instead of attempting an unsafe recovery.
- Run only one worker per database. An atomic downstream acknowledgement,
  scheduling and cross-worker locking are not yet implemented.
- Do **not** point the one-time `deploy_ocds_dbt_sandbox --execute` command
  at an existing dataset. It is designed to create views in an empty
  destination, not implement incremental refresh.

## Remaining automation work

The next steps are to backfill and compile affected OCIDs with the pinned schema,
validate and upsert only changed records into isolated warehouse tables,
then rebuild/test reporting views. Only after an initial run, a no-change
rerun, a changed-release run and an interrupted-run recovery pass should a
scheduler advance a durable high-water mark.

Run the offline test suite with:

```powershell
python -m unittest discover -s tests_python
```
