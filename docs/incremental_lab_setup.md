# Controlled setup for an isolated incremental warehouse lab

The metadata-only preflight reported both new lab datasets as
`NOT_PROVISIONED`. This script prepares a **new**, empty and expiring
BigQuery test environment without touching the existing 2025 pipeline,
validated OCDS landing/model datasets, or Power BI report.

Scope: exactly two datasets in `ecommerce-growth-intelligence`,
`europe-west2`:

- `procurement_ocds_incremental_lab`
- `procurement_ocds_incremental_stage`

Each receives eight **empty** standard BigQuery tables, with columns based
on the verified local candidate's logical schema. A 60-day default table
expiration is set on each new dataset. Neither initial creation nor this
documentation loads any procurement data or executes reconciliation SQL.

## Validate the implementation without cloud writes

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_create_ocds_incremental_lab -v
python -m unittest discover -s tests_python
python -m scripts.create_ocds_incremental_lab
```

The default command only prints the proposed resource inventory; there is no
BigQuery connection. The full test suite should contain 290 tests.

## Cloud creation (separately approved)

**Do not run this solely as a continuation of local testing.** Once the
exact scope is agreed, the deliberately gated execution syntax is:

```powershell
python -m scripts.create_ocds_incremental_lab --execute --confirm-scope CREATE_EMPTY_INCREMENTAL_LAB_ONLY
```

Execution separately verifies billing remains disabled, reads the exact
destination dataset metadata, and **refuses any pre-existing dataset**.
It requests create operations with `exists_ok=False` and a bounded request
timeout. Each table is checked for its expected identity, then all 16 are
verified against the local schema using metadata only.

**Partial failure:** dataset/table creation is not an atomic transaction.
If a request fails midway, some new empty resources may remain. The code
never automatically deletes or overwrites them and refuses a blind retry.
Inspect the cloud inventory before planning recovery. The 60-day table
expiration does not automatically delete the datasets themselves.

This is the provisioning boundary only. Staging upload, content-level
verification, transactional replacement, rollback testing, post-write
reconciliation, promotion journal acknowledgement and scheduling remain
separate, unimplemented or unvalidated milestones.
