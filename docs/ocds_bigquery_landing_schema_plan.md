# Explicit BigQuery OCDS landing schemas — offline plan

The existing Google Cloud project is `ecommerce-growth-intelligence`. Its
original four 2025 procurement datasets and two newly approved, empty OCDS
datasets have been observed in London (`europe-west2`). Billing was
reported disabled. The new datasets have 60-day default table and partition
expiration.

## Reproducible schema planning

With `feature/portfolio-readiness` checked out, from the repository root:

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.plan_ocds_bigquery_landing_load
```

The planner validates the 4,398-row source and the prior local SQL rehearsal
again, then derives eight BigQuery JSON schema definitions from the immutable
analytical candidate's `logical-schema.json`.

* Nullable published amounts remain `STRING`, not inferred or repaired.
* Timezone-aware UTC timestamps use `TIMESTAMP`.
* Tags and party roles are `REPEATED STRING`.
* Composite OCID/entity keys are `REQUIRED STRING`.
* Booleans are `BOOL`, release version counts `INT64`.
* Every table retains source_file and source_json_pointer.

Dry-run is **read-only and offline**. After reviewing, one may separately
run `python -m scripts.plan_ocds_bigquery_landing_load --prepare` to create
eight local schema JSON files plus a saved plan in
`local_sources/bigquery_load_plans/ocds-v1-landing-1`; it refuses to
overwrite that directory. This local preparation does **not** upload data
or access Google Cloud.

## No cloud deployment yet

The previous explicit approval covered creation of the two **empty**
datasets only, not uploading source data or running load jobs.

Before an upload, independently verify billing remains disabled, check the
two dataset locations and absence of pre-existing tables, and obtain a
separate explicit approval to load all eight immutable NDJSON files.
After approval, prefer the Python BigQuery client with create disposition
`CREATE_IF_NEEDED`, write disposition `WRITE_EMPTY`, explicit schemas,
`max_bad_records=0`, `ignore_unknown_values=False`, no autodetection,
and fixed `europe-west2` location. A bq CLI append default must not be
mistaken for overwrite protection. Per-table source hashes, destination
row counts and column types will require independent post-load checks.

Google official references:
- https://docs.cloud.google.com/bigquery/docs/batch-loading-data
- https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/Job
- https://docs.cloud.google.com/bigquery/docs/sandbox

No dbt model, BigQuery table or Power BI report is created or changed by this
plan. Source values are not verified paid spend. Remain on the feature branch
until final project review.
