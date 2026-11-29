# Approved eight-table BigQuery landing upload

The user's approval is limited to loading eight immutable OCDS analytical NDJSON tables into `ecommerce-growth-intelligence.procurement_ocds_landing_sandbox` in `europe-west2`. No billing enablement, old-2025 dataset modification, live dbt runs or Power BI changes are approved.

The local schema plan must already be saved at `local_sources/bigquery_load_plans/ocds-v1-landing-1`. From repository root on `feature/portfolio-readiness` within `.venv`:

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.load_ocds_bigquery_landing
python -m scripts.load_ocds_bigquery_landing --check
```

The first invocation revalidates the local lineage, saved schema plan and source byte hashes, without cloud access. `--check` performs read-only cloud verification: billing must be reported `False`; both OCDS datasets must exist in London, retain the observed 60-day table expiry, and contain **zero existing tables**. Any unexpected result blocks loading.

After a successful `--check`, the eight initial loads are separately approved:

```powershell
python -m scripts.load_ocds_bigquery_landing --execute
```

This repeats all preflight checks, freezes the 1,254,703 verified NDJSON bytes, then submits eight load jobs with explicit JSON schemas, `WRITE_EMPTY`, `CREATE_IF_NEEDED`, no autodetection, no ignored fields and no allowed bad records. Following each successful job, the uploader checks its output row count and table metadata count/schema and prints a job ID. Expected rows: processes 434, release_events 554, lots 532, awards 439, contracts 238, parties 1,137, award_supplier_links 651, award_lot_links 413; **4,398 entity rows total**.

If anything fails, **do not rerun `--execute`, delete a table, or alter billing**. Previous tables may already have been loaded, and any nonempty destination prevents another full run. Preserve the console output for targeted recovery. Post-load checks are job and metadata validation, not an independent SQL scan or row-level warehouse audit. The loader does not run dbt.

Python uses Application Default Credentials (ADC), separate from the gcloud CLI session. If `--check` reports missing credentials, run `gcloud auth application-default login` for the intended account, without sharing tokens; then rerun `--check`. The loader never changes the default project.

Tables expire after 60 days under the observed sandbox settings. Source files, schemas, and Python/dbt checks remain locally reproducible. Do not merge into `main` until final project review.
