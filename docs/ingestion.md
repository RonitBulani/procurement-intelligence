# Repeating the CSV-to-BigQuery load

I originally exported the `main` and `awards` sheets from the 2025 Find a Tender workbook by hand. The first step towards repeatability is to check those CSVs consistently and keep a record of exactly which files I used.

The script in [`scripts/load_procurement_csv.py`](../scripts/load_procurement_csv.py) does that. **Running it normally only reads local files.** It doesn't download data or change BigQuery tables.

## 1. Prepare the source exports

Export the workbook's `main` and `awards` sheets as UTF-8 CSV files, retaining the original column names. Keep them locally; don't commit the source exports.

The original extract used for this project had 50,265 `main` records and 60,344 `awards` rows. Different exports can have different counts. A matching count doesn't prove the file is identical; the SHA-256 checksums are there to identify each specific export.

## 2. Run a local audit

From the repository root, using PowerShell:

```powershell
python scripts/load_procurement_csv.py `
  --main-csv "C:\\data\\procurement\\main.csv" `
  --awards-csv "C:\\data\\procurement\\awards.csv" `
  --manifest "local_audits\\procurement-2025.json"
```

The audit checks for required headers, malformed rows, blank or repeated main OCIDs, and whether any award process IDs are missing from the main CSV. It also counts blank amount/date cells, compares the four main figures with the original extract, and writes file checksums to the manifest.

Differences from the original counts are **reported, not silently corrected**. The audit doesn't verify that every value or column type is semantically correct. In particular, confirm that missing values in your CSV are empty cells, rather than literal strings such as `NULL` or `NaN`.

Run the local tests without BigQuery credentials:

```powershell
python -m unittest discover -s tests_python -v
```

## 3. Optional: load to an isolated staging dataset

This step writes to BigQuery, so don't run it until the audit looks right.

First, create a **separate, empty** dataset named `procurement_ingest_dev` in the same project and region as the raw source tables. Leave `procurement_raw` unchanged. Install the optional dependency and authenticate:

```powershell
python -m pip install -r requirements-ingest.txt
gcloud auth application-default login
```

Then, from the repository root:

```powershell
python scripts/load_procurement_csv.py `
  --main-csv "C:\\data\\procurement\\main.csv" `
  --awards-csv "C:\\data\\procurement\\awards.csv" `
  --manifest "local_audits\\procurement-2025.json" `
  --load-staging `
  --project ecommerce-growth-intelligence `
  --source-dataset procurement_raw `
  --staging-dataset procurement_ingest_dev `
  --location europe-west2
```

The loader uses the schemas from `procurement_raw.main_2025` and `procurement_raw.awards_2025`, and checks the CSV headers against them before loading. It refuses to overwrite existing staging tables or write to the raw, dbt or reporting datasets. It also uses BigQuery's `WRITE_EMPTY` setting as an extra safeguard.

The two staging loads happen separately, so one might finish if the other fails. In that case, check the staging dataset before trying again; the script won't replace a table that already exists.

If your CSV counts genuinely differ from the original extract, inspect the source and use `--allow-different-extract` only if you deliberately want to load a different extract. Do not use that option simply to make an error go away.

After loading, compare the new staging table counts and missing-value totals with the manifest. This script doesn't automatically switch dbt or Power BI to use the staged data. That is a separate decision after the records are checked.

## Still manual

- Finding and downloading the exact original workbook, exporting the two sheets, and supplying their local file paths.
- Creating the isolated BigQuery dataset and authenticating.
- Checking source column types and reviewing changes to the extract before using it for dbt.

The original workbook checksum and download timestamp weren't recorded when the project began, so this script cannot reconstruct them retroactively. It can record checksums for the exports used from now on.

## Additional ingestion safeguards

The CSV audit now rejects empty exports, blank or repeated headers, invalid UTF-8
content, and malformed rows before any optional upload. Quoted multiline fields
are supported. Uploading still requires an explicit `--load-staging` flag.

The loader checks that each newly loaded BigQuery table has the same number of
rows as the audited CSV. A mismatch causes a failed run and needs manual review;
the staging table is **not** automatically deleted or retried. The preflight
also checks destination-table existence and dataset region before any load starts.

Offline unit tests use mocked BigQuery clients to check destination protection
and region checks. These tests are separate from the live staging check below.

## Verified staging load — 29 November 2026

I used the audited 2025 CSV exports to test a live upload to
`ecommerce-growth-intelligence.procurement_ingest_dev` in `europe-west2`.
The script reported successful loads, and independent BigQuery queries
confirmed the counts:

| Check | Rows |
| --- | ---: |
| Procurement processes | 50,265 |
| Award records | 60,344 |
| Award records with a missing amount | 54,663 |
| Award records with a missing date | 54,687 |

Both files passed the source audit, and the local manifest records their
SHA-256 checksums. These checks establish consistency with the recorded
extract; they do not prove every field matches the original workbook.

For a repeatable post-upload check, run these commands from PowerShell
with the correct Google Cloud project selected:

```powershell
bq query --use_legacy_sql=false "SELECT COUNT(*) AS main_rows FROM procurement_ingest_dev.main_2025"
bq query --use_legacy_sql=false "SELECT COUNT(*) AS award_rows, COUNTIF(value_amount IS NULL) AS missing_amounts, COUNTIF(date IS NULL) AS missing_dates FROM procurement_ingest_dev.awards_2025"
```

The staging tables already exist after this test. The loader refuses to
overwrite them; inspect the dataset before attempting a new upload.
No changes were made to the raw, dbt or reporting datasets, and the
Power BI report continues to use its existing data source. The initial
workbook download and CSV exports remain manual.
