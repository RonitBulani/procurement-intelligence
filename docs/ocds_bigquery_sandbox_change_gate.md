# OCDS BigQuery sandbox change gate — offline plan only

This stage prepares **only a deployment decision plan**. It does not contact Google
Cloud, create datasets, use credentials, load source files, run dbt against a
warehouse, or authorize any billable operations.

## Run from the repository root

With the existing virtual environment active and the feature branch checked out:

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.plan_ocds_bigquery_sandbox_gate
```

Expected new unit-test total: **230** (220 earlier tests plus 10 change-gate
tests). The final command revalidates the isolated 2025/2026 design and the full
SQLite rehearsal, including 12 model views, 11 singular tests and both
process-level reference fingerprints. Expected status is
`OCDS_BIGQUERY_SANDBOX_CHANGE_PLAN_PASS`, with
`deployment_authorized: false`, `cloud_connected: false` and `saved: false`.

The eight verified NDJSON files comprise **4,398 entity rows** and **1,254,703
UTF-8 bytes on disk** in the reviewed snapshot. File bytes do not predict
BigQuery physical storage, bytes billed or final cost.

## Two separate deployment options to assess, not select automatically

1. **Unbilled BigQuery sandbox**, *if eligible*: Google's documented sandbox
   offers 10 GiB lifetime storage, 1 TiB monthly query processing and automatic
   60-day expiration of tables/views/partitions. Check actual account settings,
   dataset expiration and eligible functions before using it.
2. **Separately authorized billed project**, with explicit project, region,
   IAM access, budget/alerts and per-query maximum bytes billed. A query-level
   bytes limit is not a universal cap on storage, API, transfers or billing.

Official Google Cloud documentation:
- https://docs.cloud.google.com/bigquery/docs/sandbox
- https://docs.cloud.google.com/bigquery/docs/running-queries
- https://docs.cloud.google.com/bigquery/docs/best-practices-costs

BigQuery **query dry runs** estimate the bytes processed and are not charged,
but they do communicate with Google Cloud and are therefore not performed by
this gate. dbt compile may use warehouse connections; do not equate local
dbt parse with connected compilation:
https://docs.getdbt.com/reference/commands/compile

## Approval and isolation boundaries

Before cloud access, confirm the chosen GCP project ID, billing/sandbox status,
BigQuery location, safe new dataset names, IAM, quota, expected spend and an
expiry/cleanup plan. A *separate* authorization is required to upload 8 NDJSON
files and subsequently to run dbt and load/query the BigQuery data.

The proposed (not created) datasets remain:
- `procurement_ocds_landing_sandbox`
- `procurement_ocds_models_sandbox`

The current 2025 datasets `procurement_raw`, `procurement_dbt_dev` and
`procurement_analytics` and their local Power BI views remain untouched.
The 434-process sample is not national procurement coverage, and tender,
lot, award and contract amounts are not evidence of actual paid expenditure.
Do not merge to main until final project review.
