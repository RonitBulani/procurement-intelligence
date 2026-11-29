# Local versioned OCDS release storage

This module reads the saved OCDS API pages produced by
`scripts/collect_ocds_updates.py`. It is separate from the original
2025 CSV archive and **does not write to BigQuery**.

## Why version records?

OCDS `ocid` identifies a contracting process. A release has its own `id`.
The same process can produce multiple releases. If a release with the same
`ocid` and release ID is later observed with different content, the local
store keeps both payload versions and their SHA-256 hashes rather than
silently overwriting history.

SQLite stores:
- `release_versions`: one row per `(ocid, release_id, payload_sha256)`
- `imported_pages`: one row per imported source page and its checksum
- `page_releases`: which page contained each release and its order

## Test against the existing three-page collection

First run a verification-only dry run:

```powershell
python scripts/store_ocds_releases.py `
  --input-dir "local_sources\\api_updates\\2026-11-27T00-00-00__2026-11-27T23-59-59"
```

Then opt into creating a local database:

```powershell
python scripts/store_ocds_releases.py `
  --input-dir "local_sources\\api_updates\\2026-11-27T00-00-00__2026-11-27T23-59-59" `
  --execute
```

The database defaults to `local_sources/ocds_releases.sqlite`, which is
ignored by Git. Importing the same page a second time is idempotent.
The importer checks checkpoint SHA-256 values and per-page release counts
before writing any database records.

**Important:** The current update window was only partially collected.
You may import the three saved pages for testing, but you must not promote
the results as a complete daily snapshot. Add `--require-complete` to
reject incomplete windows before any downstream promotion.

The local SQLite database is an engineering development store, not an
official OCDS record or a replacement for our validated Power BI data.
The raw JSON pages remain the source of evidence. The next tasks are
run-level reconciliation, handling late updates/overlapping windows,
and converting complete release histories to process-level reporting.

## Windows SQLite connection handling

The importer explicitly closes its SQLite connection after each import.
Python's SQLite transaction context manager commits or rolls back but does
not close the underlying connection; leaving it open can cause Windows
`PermissionError: [WinError 32]` during temporary-file cleanup.
The automated tests include a check that the database can be removed after
an import returns. Existing local database contents are not reset by this fix.
