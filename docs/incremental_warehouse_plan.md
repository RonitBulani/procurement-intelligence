# Offline incremental warehouse reconciliation plan

This stage converts a saved single-OCID analytical candidate into an
**offline, non-executing** reconciliation plan for a *new isolated* BigQuery
lab. It deliberately does not connect to BigQuery, load staging tables, or
run SQL.

With the local release already saved and tests passing:

```powershell
python -m unittest tests_python.test_plan_ocds_incremental_warehouse -v
python -m unittest discover -s tests_python
python -m scripts.plan_ocds_incremental_warehouse
```

Defaults:
- Source: `local_sources/incremental_analytical/ocds-h6vhtk-07c63d`
- Lab target: `ecommerce-growth-intelligence.procurement_ocds_incremental_lab`
- Lab staging: `ecommerce-growth-intelligence.procurement_ocds_incremental_stage`

The planner verifies the candidate's per-file SHA-256, persisted manifest,
logical schema, one-process identity, key uniqueness, BigQuery-compatible
types and money representation, release-event coverage and basic entity
relationships. It emits SQL for an eight-table replace-by-OCID operation
inside a BigQuery multi-statement transaction. **Even if a table's new
version has zero rows, its old rows must be removed.**

The SQL is **not an executable authorization**. It assumes all eight
staging/target tables already exist and their types agree. Before it could
be executed, a loader must verify actual cloud metadata and staging
contents, enforce bounded jobs and query cost, test rollback, test
idempotent retries, and independently verify row state and dbt outputs.
In particular, a later stage must check that staging contains exactly
the candidate OCID and matches the candidate's row hashes, **not merely
that the SQL WHERE clause filters to one OCID**.

The strict dataset-name suffix guard prevents this preview from targeting
the legacy 2025 datasets, the already validated original OCDS landing
sandbox, or the model sandbox. Neither project billing nor credentials are
changed.

**Caveats:** history coverage may be incomplete; published monetary amounts
are not expenditure; the original 434-process snapshot remains unchanged.
