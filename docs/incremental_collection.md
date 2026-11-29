# Incremental OCDS release collection

The public Find a Tender OCDS release-package endpoint supports update windows
and pagination:

https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages

Each release is a notice/update, **not a unique procurement process**.
The collector preserves raw JSON pages. It does not change the original CSV
extracts, BigQuery datasets, dbt models or Power BI reports.

## Run a bounded local trial

From the repository root, in PowerShell:

```powershell
python scripts/collect_ocds_updates.py `
  --updated-from "2026-11-27T00:00:00" `
  --updated-to "2026-11-27T23:59:59" `
  --max-pages 2
```

The default is a dry run: no network access or files are written. To fetch
up to two pages, repeat the command with `--execute`:

```powershell
python scripts/collect_ocds_updates.py `
  --updated-from "2026-11-27T00:00:00" `
  --updated-to "2026-11-27T23:59:59" `
  --max-pages 2 `
  --execute
```

The collector saves each raw API response as `page-00001.json` etc.,
along with `checkpoint.json`, under a date-window-specific folder in
`local_sources/api_updates/` (ignored by Git).

A page is validated and saved before its checkpoint advances. If the
collector stops after a page is saved, running the same command with
`--execute --resume` can reuse the saved page without fetching it again.

**Completed means that the API returned no next-page link.** Stopping at
`--max-pages` with another cursor available is deliberately incomplete.
Do not treat a partial window as a full update. The source's
`links.next` must resolve to the same HTTPS API endpoint; an unexpected
destination is rejected.

## Remaining work

- Verify the actual live response structure and the continuation URLs.
- Confirm the API's update-window boundary behaviour and timezone semantics.
- Record and test scheduled run overlap and window checkpoint promotion.
- Build deduplicated versioned release storage, then refresh affected OCIDs
  and reconcile compiled processes before changing dbt reporting models.
- Add more fault tests and monitoring around retry, rate limiting, truncation,
  stale checkpoints, and concurrent collectors.

For now, one worker should run per output directory. This collector does not
yet coordinate concurrent processes. Run it only for small bounded windows
while evaluating the source API.
