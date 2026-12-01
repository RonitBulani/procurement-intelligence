# Independent first-lab batch content verification

The first free-tier-compatible load succeeded: BigQuery confirmed four
load jobs and expected row-count/schema metadata for all eight isolated
lab tables. These metadata checks are not independent row-value verification.

The new verifier performs full stored-field comparison against the immutable
candidate. It checks the isolated lab inventory and table schemas/counts,
runs one bounded **read-only** SELECT across all eight lab tables, compares
canonicalized complete records (including repeated fields and timestamp
normalization), and checks the lab metadata again afterward.

## Run

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_verify_ocds_incremental_lab_first -v
python -m unittest discover -s tests_python
python -m scripts.verify_ocds_incremental_lab_first
python -m scripts.verify_ocds_incremental_lab_first --check
```

Expected full-suite count: 334 tests. The default invocation is offline.
The `--check` invocation performs one BigQuery SELECT with a maximum of
100,000,000 bytes billed and a 120-second server-side timeout, and performs
read-only metadata requests. Billing remains disabled and no DML, load job,
dataset mutation or reporting publication occurs.

Successful result: `FIRST_LAB_BATCH_CONTENT_VERIFIED`, `total_rows=4`,
`exact_content_match=true` for every table. This verifies the current
isolated **pilot lab snapshot** only. It is not an authorization for general
incremental updates into populated tables or for replacing existing
models and dashboards.

The four batch load jobs were not atomic as a group. Later repeatable updates
still need a separately designed, validated, non-DML versioning/publication
approach compatible with the billing-disabled BigQuery Sandbox.
