# Recover a partially provisioned empty incremental BigQuery lab

On 30 November 2026, the first create-only attempt stopped with the lab
dataset already existing. Read-only metadata inspection subsequently found:

- `procurement_ocds_incremental_lab`: `processes` and `release_events`
  exist with matching schemas; six expected tables are missing.
- `procurement_ocds_incremental_stage`: dataset absent, all eight tables absent.
- No table scans or data uploads were performed by the inspection.

The original `create_ocds_incremental_lab` intentionally refuses to touch
existing datasets. **Do not rerun that command or delete the existing lab.**

The new `recover_ocds_incremental_lab` handles this narrow partial creation.
It checks the project, region, both datasets, 60-day default table expiration,
the complete inventory (including unexpected objects), each existing table's
type and schema, and that existing tables have zero rows and no streaming
buffer. It refuses any unexpected object, schema drift, nonempty table, or
mismatched expiration. Only then may it create missing tables or the absent
stage dataset. Every create call has `exists_ok=False`; no overwrite or
deletion is possible. It rechecks the complete inventory at the end.

## Validate locally

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_recover_ocds_incremental_lab -v
python -m unittest discover -s tests_python
python -m scripts.recover_ocds_incremental_lab
```

The first three tests/actions are offline. The expected full test count is 300.
Optionally inspect the live recovery inventory **without writes**:

```powershell
python -m scripts.recover_ocds_incremental_lab --check
```

The read-only recovery check uses metadata listing, so it is stronger than the
earlier `check_ocds_incremental_cloud --check`: it checks **extra objects,
emptiness, 60-day expiration and all expected schemas** as well as missing
tables. The plain preflight's two existing tables being schema-matched is
not sufficient evidence for safe recovery.

## Separate execution gate

Only after the read-only recovery inventory is confirmed and the user agrees
to the exact remaining creates, the execution syntax is:

```powershell
python -m scripts.recover_ocds_incremental_lab --execute --confirm-scope RECOVER_MISSING_EMPTY_INCREMENTAL_LAB_ONLY
```

This additionally requires independently confirmed **disabled billing**.
It never changes billing, uploads data, runs queries, or touches the original
OCDS/2025 datasets and Power BI. The intended current recovery scope is one
missing dataset and 14 missing tables, retaining the two existing empty
tables. The script derives its actual writes from fresh cloud inspection
rather than hardcoding the count.

Partial recovery can fail again; no cloud create sequence is atomic. If it
does, stop and inspect inventory with `--check` before trying anything else.
Even after success, staging data verification, DML transactions, post-write
content reconciliation, dbt and scheduling still require their own controls.
