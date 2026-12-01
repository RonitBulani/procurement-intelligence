# First isolated lab promotion: transactional executor

The staging candidate (4 rows across eight tables) passed independent readback.
The separate lab preflight confirmed all eight lab target tables were empty.
This new executor is restricted to **the first promotion into the isolated lab**.
It is not a reusable incremental-update executor for a populated lab.

## Offline validation

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_promote_ocds_incremental_first -v
python -m unittest discover -s tests_python
python -m scripts.promote_ocds_incremental_first
python -m scripts.promote_ocds_incremental_first --check
```

Expected full test count: 325. Offline mode has no network connection.
The read-only `--check` reruns the existing bounded staging content comparison
and lab-empty metadata preflight. It does not write.

## Separate write authorization required

Only after successful testing and an explicit new authorization, the
transaction command is:

```powershell
python -m scripts.promote_ocds_incremental_first --execute --confirm-scope PROMOTE_VERIFIED_OCDS_TO_EMPTY_INCREMENTAL_LAB_ONLY
```

This command independently confirms billing disabled, verifies the saved
candidate, checks staged row-content and lab emptiness, then submits a single
parameterized GoogleSQL multi-statement transaction with `BEGIN TRANSACTION`,
eight in-transaction empty-target assertions, then eight per-OCID DELETE/INSERT pairs and `COMMIT TRANSACTION`. The assertions run before the first DML statement and abort with rollback if any lab table already contains rows. The exception
handler attempts `ROLLBACK TRANSACTION` and rethrows a failure.

**Important:** Transactional DML is atomic, but a timed-out client may not
know if the server committed. The tool prints the submitted job ID. Never
blindly rerun on failure or timeout: inspect the job and current lab state
first. Cross-job concurrent changes between preflight and transaction are
not ruled out solely by preflight. Restrict this pilot lab to a single
writer. Do not use the executor for general populated-lab updates.

After job completion, a second bounded read-only query compares all eight
lab table contents, including the expected empty tables, against the local
source. If this check fails, the script reports failure: do not assume the
already committed transaction was rolled back.

The executor never changes the original 2025 warehouse, established
OCDS landing/model datasets, billing settings, dbt views or Power BI.
No other dataset is used as DML destination. It does not acknowledge the
pending-promotion journal, schedule updates or authorize reporting.
