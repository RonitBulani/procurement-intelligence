# Select a new procurement process for the second incremental-cycle pilot

The existing `pilot-v1` snapshot has been verified and rechecked, with
one previously ingested OCID. Its single-OCID publisher probe found no
new release versions. The next meaningful test is a *different* OCID
selected from the existing immutable, verified source-export backfill plan.

`select_new_ocds_incremental_ocid` revalidates the saved priority plan
against its underlying exported data, verifies pilot-v1 snapshot/receipt/
proposal lineage, removes any OCID already present in pilot-v1, and
returns at most three P0/P1 candidates for review. P0/P1 are investigative
priorities and do not imply an actual data quality error or missing
publisher history.

## Run offline (no network, cloud, SQLite or local writes)

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_select_new_ocds_incremental_ocid -v
python -m unittest discover -s tests_python
python -m scripts.select_new_ocds_incremental_ocid `
  --base-snapshot local_sources/incremental_snapshots/pilot-v1 `
  --base-receipt local_sources/incremental_receipts/pilot-v1 `
  --base-proposal local_sources/incremental_selections/pilot-v1 `
  --plan-file local_sources/backfill_plans/observed-2026-11-27-28.json `
  --export-dir local_sources/reconstructed/observed-processes-1 `
  --limit 3
```

Expected full suite: **438 tests** (432 prior + six new).

Review the returned OCID(s) before requesting a new immutable publisher
capture. Capturing, updating local SQLite, compiling an analytical
candidate, preparing another snapshot and cloud loading remain separate
guarded operations. No cloud mutation or reporting publication is
authorized by this shortlist.

Important: this shortlist comes from a **historical exported observation
set** and is not a continuous feed for new notices. New process discovery,
full publisher release-history validation and scheduling require separate
future work. No assumption about actual tender expenditure is made.
