# Load a verified incremental delta into isolated BigQuery staging

After recovery, the two dedicated datasets each have eight schema-matching
empty tables. This new loader is for the staging dataset only; it does not
change the separate incremental lab target, original OCDS sandbox, legacy
2025 assets, dbt views, or Power BI dashboard.

## First validate locally

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_stage_ocds_incremental_delta -v
python -m unittest discover -s tests_python
python -m scripts.stage_ocds_incremental_delta
python -m scripts.stage_ocds_incremental_delta --check
```

Expected full-suite count: 306 tests. The default command is purely local;
the optional --check only reads BigQuery metadata and verifies the complete
staging table inventory is empty. Neither writes cloud data.

This implementation revalidates the saved candidate's checksums and keys,
allows exactly one OCID, uses existing schema-compatible BigQuery tables,
and skips loads for the four zero-row entity types. Only the four nonempty
NDJSON files would be submitted as BigQuery load jobs, each with
`CREATE_NEVER`, `WRITE_EMPTY` and strict schema/error configuration.
It checks each job's reported output count and table metadata.

## Execution requires separate approval

The write command is deliberately gated:

```powershell
python -m scripts.stage_ocds_incremental_delta --execute --confirm-scope LOAD_VERIFIED_INCREMENTAL_STAGE_ONLY
```

**Do not run this until reviewing and approving this staging-write scope.**
It writes only to
`ecommerce-growth-intelligence.procurement_ocds_incremental_stage`.

A partial upload is possible if later loads fail. The script refuses a
blind rerun once a staging table contains rows; inspect the staging inventory
before recovery. A load job may also time out while still running, so never
assume a timeout means it committed no rows.

**Important limitation:** these checks confirm input hashes, load job
results and row-count metadata. They do not yet independently compare the
full BigQuery row content against source values. The staged records are not
authorized for transactional publication into the lab target until an
independent cloud row-content comparison and recovery tests are added.
