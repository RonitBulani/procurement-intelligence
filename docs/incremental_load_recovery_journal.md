# Versioned BigQuery load journal and read-only recovery inspection

The pilot generation `v_d71e324850d12c5de97d2a12` was successfully
uploaded, verified and receipted **before** this journal was introduced.
Do **not** rerun the existing load to create a journal retrospectively.

New versioned loads may optionally pass a NEW, nonexistent `--journal-dir`
when they already have an independently authorized cloud execution. The
loader writes an fsynced event *before* each job submission, another after
a job ID is returned, and a third only after the job/table metadata check
succeeds. All filenames are create-only and ordered. No event authorizes
an automatic retry. The journal is local evidence, not a cloud job guarantee,
a cloud job source of truth or a signed audit log.

State meaning:

- `NOT_STARTED`: no journal attempt; still inspect cloud inventory before loading
- `STARTED_UNCERTAIN`: intent persisted but job outcome may be unknown
- `SUBMITTED_UNCERTAIN`: returned job ID exists; inspect cloud status manually
- `METADATA_VERIFIED`: job/table metadata checked; full content verification still needed
- `EMPTY_NO_JOB`: table intentionally contains zero source rows

## Test the new component without uploading anything

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_ocds_versioned_load_journal -v
python -m unittest tests_python.test_inspect_ocds_versioned_load_journal -v
python -m unittest tests_python.test_load_ocds_versioned_generation -v
python -m unittest discover -s tests_python
python -m scripts.inspect_ocds_versioned_load_journal `
  --snapshot-dir local_sources/incremental_snapshots/pilot-v1 `
  --journal-dir local_sources/incremental_load_journals/pilot-v1
```

Expected full suite: **403 tests**, assuming no additional tests are added.
Because this pilot predates journaling, expected report is
`LEGACY_JOURNAL_ABSENT`. This is correct, not a failure: its historical
BigQuery readback receipt and selection proposal remain authoritative
point-in-time evidence.

**Do not run the versioned loader's --execute again for pilot-v1.** Its
four data-bearing generation tables are already populated and new attempts
are intentionally blocked by `WRITE_EMPTY` and generation preflight.

Important limitations: this event journal is an opt-in local component
for future uploads, not an unattended recovery executor. A crash after
cloud acceptance but before job-ID persistence may require project-level
BigQuery job inspection to resolve. Full automated scheduling, cloud
read-only recovery reconciliation, large snapshots and expiry-safe archival
remain future work. The original warehouse and Power BI assets are not
changed.
