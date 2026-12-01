# Read-only Find a Tender publisher change probe

This probe checks whether a single previously validated OCDS process has
new, modified, or unexpectedly absent publisher release versions. It
compares the latest bounded Find a Tender release package against the
`prepared-processes.json` embedded in the immutable analytical candidate
used for `pilot-v1`.

Default mode is **offline**; `--check` makes one bounded HTTPS request to
the fixed government Find a Tender endpoint and compares canonical
release ID/payload hashes. No SQLite, snapshot, BigQuery, billing, model or
dashboard writes are performed. A discrepancy means **manual capture and
review are required**, not that a historical release was deleted.

## Run after pulling the branch

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_probe_ocds_publisher_changes -v
python -m unittest discover -s tests_python
python -m scripts.probe_ocds_publisher_change `
  --candidate-dir local_sources/incremental_analytical/ocds-h6vhtk-07c63d
python -m scripts.probe_ocds_publisher_change `
  --candidate-dir local_sources/incremental_analytical/ocds-h6vhtk-07c63d `
  --check
```

Expected full suite: **432 tests** (426 previously plus six new).
Offline status: `OCDS_PUBLISHER_CHANGE_PROBE_OFFLINE_PLAN`.
Network status: `OCDS_PUBLISHER_CHANGE_PROBE_READ_ONLY_COMPLETE`.
Its `publisher_change_detected` value is not predetermined: it
depends on the live publisher history and can be either true or false.

If changes are detected, stop. Capture the package immutably with the
existing targeted capture procedure, verify the local SQLite release
store, prepare a new analytical delta, inspect its provenance, then use
`scripts.orchestrate_ocds_incremental_cycle` for an offline change/no-op
reconciliation plan. Do not auto-publish or infer deletion from releases
not returned by the service.

The probe is **not** a full incremental change feed or recurring scheduler.
It checks just one existing OCID, cannot independently discover new OCIDs,
and does not prove publisher lifetime completeness. No new BigQuery version
is authorized by a detected difference. Existing versioned generation
`v_d71e324850d12c5de97d2a12` stays untouched.
