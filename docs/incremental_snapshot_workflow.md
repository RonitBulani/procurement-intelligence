# Incremental update workflow (billing-disabled design)

The first live OCID has been independently verified in the isolated BigQuery
lab. This implementation adds the **local reconciliation** and **offline
versioned-generation plan** for future updates. It does not yet schedule runs,
create BigQuery generation tables, or switch a reporting snapshot.

## Local full-process reconciliation

Each new or changed OCDS OCID must first become an immutable analytical
candidate with complete observed publisher-release reconciliation. The local
reconciler accepts a verified predecessor snapshot or an empty baseline, plus
one or more candidate directories. It replaces every entity row for each
affected OCID, including rows whose related lots, awards, contracts, parties
or links have disappeared. It also checks process/event presence, composite
key uniqueness and related-entity references, then saves an immutable
hash-verified snapshot with source manifest hashes and parent lineage.

**For the already verified single-process candidate**, initialize a
snapshot as follows. Offline plan is always the default:

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_reconcile_ocds_incremental_snapshot -v
python -m unittest tests_python.test_plan_ocds_versioned_generation -v
python -m unittest discover -s tests_python
python -m scripts.reconcile_ocds_incremental_snapshot --candidate-dir local_sources/incremental_analytical/ocds-h6vhtk-07c63d --output-dir local_sources/incremental_snapshots/pilot-v1
```

Expected suite count after these two new test modules: **345 tests**
(334 earlier + 7 reconciliation + 4 version-plan tests).

When the offline plan passes, saving this **local-only** snapshot requires:

```powershell
python -m scripts.reconcile_ocds_incremental_snapshot --candidate-dir local_sources/incremental_analytical/ocds-h6vhtk-07c63d --output-dir local_sources/incremental_snapshots/pilot-v1 --execute
```

The directory is never overwritten. Do not repeat --execute against a
previously saved destination. To incorporate an updated OCID later, point
--base-snapshot to pilot-v1, add --candidate-dir for each distinct affected
OCID, and select a new output directory.

## Versioned BigQuery table generation (planning only)

```powershell
python -m scripts.plan_ocds_versioned_generation --snapshot-dir local_sources/incremental_snapshots/pilot-v1
```

This produces a deterministic generation token derived from the full local
snapshot manifest checksum and eight proposed isolated versioned table
names. It performs **zero cloud operations** and does not assume the versioned
dataset exists. The proposed load policy is create-if-needed/WRITE_EMPTY,
with no destructive replace; implementing it requires separate schema,
dataset, complete content verification, lifecycle and recovery safeguards.

## Remaining connected components

1. Create-only versioned generation dataset and load jobs, fail-closed on
   existing or partially completed generations.
2. Independent full-content readback of all versioned generation tables and
   artifact/receipt binding.
3. Safe publication selection: validated complete generation pointer
   outside the expired sandbox, with explicit approval and recovery.
4. End-to-end orchestrator across bounded API update windows, targeted
   publisher capture, pinned-schema compilation, local reconciliation and
   candidate promotion; preserve pending-promotion journals until downstream
   acceptance is verified.
5. Scheduling, notifications, observability, checkpoint resume and
   retention backup. No job should be scheduled until the workflow passes
   controlled tests and has an agreed cadence.

The existing 2025 warehouse, original OCDS landing, existing dbt views and
Power BI dashboards are not automatically changed. Published amounts are
not actual paid spending, and observed release histories are not necessarily
lifetime complete. No paid BigQuery feature or DML is assumed.
