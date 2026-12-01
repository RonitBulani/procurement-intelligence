# Read-only BigQuery job recovery inspection

The versioned loader can write fsynced local `START_INTENT`,
`JOB_SUBMITTED`, `METADATA_VERIFIED` events for newly authorized
generations. The recovery inspector compares a supplied journal against the
snapshot and retrieves only BigQuery job and table **metadata** in
`europe-west2`. It issues no SQL, load jobs, DML, or reporting changes and
never authorizes an automatic retry.

## Tests and existing-pilot safety

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_inspect_ocds_versioned_cloud_jobs -v
python -m unittest discover -s tests_python
python -m scripts.inspect_ocds_versioned_cloud_jobs `
  --snapshot-dir local_sources/incremental_snapshots/pilot-v1 `
  --journal-dir local_sources/incremental_load_journals/pilot-v1
python -m scripts.inspect_ocds_versioned_cloud_jobs `
  --snapshot-dir local_sources/incremental_snapshots/pilot-v1 `
  --journal-dir local_sources/incremental_load_journals/pilot-v1 --check
```

Expected full suite: **411 tests** (403 earlier, 8 new). Both
pilot inspections should report `LEGACY_JOURNAL_ABSENT`, because that
verified upload completed before the journal existed. Neither command
submits a job or repeats the four original loads.

For a **future newly journaled generation**, `--check` validates
recorded job ID, type=load, project, region, destination table, final job
state, output row counts, BigQuery table names/schemas and row counts.
A start intent without a returned job ID remains uncertain. A job not
found, running, failed or with mismatched counts is marked for review;
identity/destination/schema drift raises an error. Non-started nonempty
tables are not treated as complete merely because metadata row counts
happen to match.

Even when job and table metadata agree, a separate independent
full-content comparison against the immutable snapshot remains required.
Cloud job history retention and unknown submission outcomes limit what
can be inferred from metadata. There is **no automatic resume or retry**.

This tool does not address the 100-row exact-readback bound, 60-day
Sandbox table expiry, off-cloud backup/restore, scheduling, recovery
execution or atomic publication. Those safeguards must precede
unattended runs and any live consumer switch.
