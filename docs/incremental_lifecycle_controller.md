# Unified read-only versioned OCDS lifecycle controller

This controller combines existing local evidence checkpoints, optional
versioned-load journal state, BigQuery metadata recovery inspection and
fresh exact-content readback into one **no-write** entrypoint.

It does not fetch new UK OCDS releases, create new snapshots, submit load
jobs, create tables, retry unknown outcomes, change billing or activate
a dbt/Power BI reporting generation.

## Run for completed pilot

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_orchestrate_ocds_versioned_lifecycle -v
python -m unittest discover -s tests_python

python -m scripts.orchestrate_ocds_versioned_lifecycle `
  --snapshot-dir local_sources/incremental_snapshots/pilot-v1 `
  --receipt-dir local_sources/incremental_receipts/pilot-v1 `
  --proposal-dir local_sources/incremental_selections/pilot-v1 `
  --journal-dir local_sources/incremental_load_journals/pilot-v1

python -m scripts.orchestrate_ocds_versioned_lifecycle `
  --snapshot-dir local_sources/incremental_snapshots/pilot-v1 `
  --receipt-dir local_sources/incremental_receipts/pilot-v1 `
  --proposal-dir local_sources/incremental_selections/pilot-v1 `
  --journal-dir local_sources/incremental_load_journals/pilot-v1 `
  --check
```

Expected test suite **418 tests** (411 previously + 7 controller tests).
Offline status `OCDS_VERSIONED_LIFECYCLE_OFFLINE_AUDIT`.
If the existing pilot tables remain available and unchanged, `--check`
should return `OCDS_VERSIONED_LIFECYCLE_READ_ONLY_READY_FOR_REVIEW`
with one fresh BigQuery query job ID; there are no cloud writes.

## Safety states

- Valid local receipt and proposal without a journal: fresh bounded cloud
  content verification is available for the earlier completed pilot.
- Missing receipt/proposal and absent journal: stop as `INCOMPLETE`; do
  not infer that BigQuery is empty.
- A journal with uncertain jobs: stop for manual recovery; under `--check`
  inspect recorded cloud job/table metadata, never submit a new job.
- A journal with no uncertainty but missing evidence: metadata inspection
  can guide review; full content verification is still required.
- Snapshots greater than 100 rows with complete local evidence: report
  `SCALABLE_VERIFIER_REQUIRED`; do not silently skip proof.
- Even `READY_FOR_REVIEW` is **not** a publication decision.

Future priorities: integrated single-command ingestion with durable
source capture, no-billing BigQuery create-only/write-empty gates,
scalable bounded content verification, cloud expiry/backup safeguards,
explicit consumer publishing/rollback, and scheduling with notifications.
