# Standalone OCDS dbt sandbox: local preparation only

The eight OCDS landing tables (4,398 entity rows) were loaded into
`ecommerce-growth-intelligence.procurement_ocds_landing_sandbox` in
`europe-west2`, with successful job metadata and independent table listing.
The existing 2025 procurement models and Power BI assets remain separate.

The reviewed, immutable 12-model OCDS blueprint remains outside active
`models/`. We DO NOT add it to the legacy 2025 dbt project. Instead this
script prepares a **separate dbt project** under the gitignored
`local_sources/dbt_live_sandbox/ocds-v1-1` folder.

From the root of the repository, on `feature/portfolio-readiness`:

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.prepare_ocds_dbt_sandbox --prepare
dbt parse --no-partial-parse --project-dir local_sources/dbt_live_sandbox/ocds-v1-1 --profiles-dir local_sources/dbt_live_sandbox/ocds-v1-1
```

The script first verifies all 26 blueprint files and immutable source
fingerprints using the existing audit. It copies exactly 12 SQL models, 11
singular tests, models/source YAML and writes a **local** `dbt_project.yml`
and `profiles.yml`. All 12 models are views, with eight BigQuery source
tables. Source routing is pinned to
`ecommerce-growth-intelligence.procurement_ocds_landing_sandbox` and
the target output dataset to `procurement_ocds_models_sandbox` in
`europe-west2`. The configured per-query `maximum_bytes_billed` is
100,000,000 (100 MB), with a single dbt thread.

The `--prepare` command only writes the new ignored local folder. It
refuses an existing target and never connects to BigQuery. `dbt parse`
validates dbt project syntax without creating datasets, views or tables.
BigQuery OAuth via Application Default Credentials is needed for a later
live build, not for local preparation.

**No dbt build or live SQL execution has been authorized yet.** In
particular, do not run `dbt run`, `dbt build`, or `dbt test` against this
project until the exact 12-view and query execution scope is reviewed and
explicitly approved. Google BigQuery sandbox limits and 60-day view
expiration remain applicable. Even after a successful build, source
values are not proof of actual paid expenditure and 434 processes are
only the observed pilot sample.

The original 2025 project, the source archives and the `main` GitHub
branch must remain unchanged.
