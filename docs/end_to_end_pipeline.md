# End-to-end data engineering extension

This extends the existing analytics project without replacing its validated
2025 reporting tables or local Power BI dashboard. The controlled incremental update work is being reviewed on
`feature/automated-incremental-pipeline` before any merge to `main`.
The separate two-generation pilot is documented in
[incremental_pilot_walkthrough.md](incremental_pilot_walkthrough.md); its
completion does not imply unattended scheduling or live report publication.

## Target pipeline

1. **Bulk source acquisition.** Download a dated Find a Tender CSV archive,
   retain the original archive, and record file hashes and retrieval time.
2. **Source validation.** Audit the extracted CSVs, verify identifiers and
   record counts, and preserve failed-run diagnostics.
3. **Incremental capture.** Add a separate OCDS API collector that follows
   source pagination and records update windows and checkpoints. Never assume
   a new notice is a new contracting process: process data can be revised.
4. **Landing and staging.** Preserve raw API responses before transforming
   them. Load only to isolated BigQuery tables with explicit opt-in.
5. **Upserts and history.** Use stable source identifiers and update timestamps
   to handle revisions and reruns without double-counting. Reconcile this
   output against the earlier 2025 snapshot before switching reporting models.
6. **Orchestration.** Compose locally executable stages with clear input,
   output, status and retry behaviour; add scheduling only after safe reruns.
7. **Quality and monitoring.** Expand dbt checks, compare counts across runs,
   track freshness, log failures and produce a run summary.
8. **End-to-end validation.** Demonstrate repeatable runs, restart after
   failure, and a controlled change to a test reporting dataset; update
   documentation and Power BI only after validation.

## Stage 1: bulk source downloader

Run the downloader from the repository root:

```powershell
python scripts/fetch_procurement_archive.py --year 2025
```

This is a dry run. It prints the intended source and destination.
Downloading requires explicit opt-in:

```powershell
python scripts/fetch_procurement_archive.py --year 2025 --execute
```

The default output is `local_sources/2025/`. The script refuses an
existing destination, stores the original compressed archive, extracts
`main.csv` and `awards.csv`, and writes a manifest with SHA-256 hashes.
It does not modify BigQuery. Keep `local_sources/` outside version control.

The source is the OCP Find a Tender publication's yearly CSV archive:
https://data.open-contracting.org/en/publication/41

**Important:** The new downloader has offline unit tests, but its operation
against the live source and compatibility with the existing BigQuery schemas
must be checked separately. Do not assume the current archive reproduces the
2025 extract used for the original dashboard.

## Cost and safety

Prefer local runs and mocked tests first. The current Google Cloud project
has had billing disabled; neither this guide nor the downloader enables it.
Before any later BigQuery write, check project access, cost implications,
destination protection and data retention. Existing `procurement_raw`,
`procurement_dbt_dev`, `procurement_analytics` and Power BI connections
must remain untouched until a separate reconciliation is approved.

## Comparing the original and downloaded 2025 extracts

The downloaded archive passed the basic CSV audit on 29 November 2026,
but it contains **50,192 process rows and 60,005 award rows**, compared
with **50,265 and 60,344** in the original reporting extract.
The audit is not evidence that one source version supersedes the other.

The read-only comparison tool reports IDs present in only one extract,
changed process records and changed award-row multisets. It does not
replace the originals or write to BigQuery:

```powershell
python scripts/compare_procurement_extracts.py `
  --original-main "E:\\procurement-intelligence\\procurement_intelligence\\main_2025.csv" `
  --original-awards "E:\\procurement-intelligence\\procurement_intelligence\\awards_2025.csv" `
  --downloaded-main "local_sources\\2025\\main.csv" `
  --downloaded-awards "local_sources\\2025\\awards.csv" `
  --output "local_audits\\extract-comparison-2025.json"
```

Award records are compared as a multiset of row fingerprints per process,
not by assuming a unique award ID. Counts of added or removed row
*versions* are not counts of new or cancelled contracts. If source
columns differ, only shared columns are compared and the differences
in headers are listed for review.

## Explain the missing and changed records

The first comparison showed 73 procurement process IDs absent from the
downloaded archive, 13 changed process rows, and 339 award rows removed
across 33 process IDs. The complete set of shared award IDs had unchanged
award rows.

Use this separate local diagnostic to identify **which fields changed**
and whether the missing award process IDs also disappeared from the
downloaded main table:

```powershell
python scripts/inspect_extract_differences.py `
  --original-main "main_2025.csv" `
  --original-awards "awards_2025.csv" `
  --downloaded-main "local_sources\\2025\\main.csv" `
  --downloaded-awards "local_sources\\2025\\awards.csv" `
  --output "local_audits\\extract-differences-detail-2025.json"
```

It only reads source data and writes a new local JSON summary; it refuses
to overwrite an existing report. It lists relevant OCIDs and names of
changed columns without copying sensitive field values into the output.
The reason for source differences still needs to be established.
