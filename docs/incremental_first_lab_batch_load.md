# Free-tier alternative: first isolated lab promotion via batch loads

A first-promotion BigQuery DML transaction failed because billing is disabled
and DML is unavailable in the BigQuery sandbox. We independently inspected the
failed job: state DONE with a billing-related invalidQuery error. All eight
lab destination tables were confirmed to contain zero rows. The four original
staging records remain independently verified.

This new path uses the same pattern that successfully loaded the staging data:
separate BigQuery **batch load jobs** into the already existing, empty lab
tables. It does **not** rerun SQL DELETE/INSERT or enable billing.

## Run offline tests first

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_load_ocds_incremental_lab_first -v
python -m unittest discover -s tests_python
python -m scripts.load_ocds_incremental_lab_first
python -m scripts.load_ocds_incremental_lab_first --check
```

Expected suite size: 330 tests. Offline execution makes no cloud calls.
The `--check` mode independently verifies the staging content and that all
eight lab destination tables remain empty (read-only BigQuery query and
metadata calls).

## Separate execution approval required

The write command is intentionally behind a *new* confirmation token:

```powershell
python -m scripts.load_ocds_incremental_lab_first --execute --confirm-scope FIRST_EMPTY_LAB_BATCH_LOAD_ONLY
```

Do not run this until the user explicitly approves the four nonempty BigQuery
load jobs. The operation restricts writes to
`ecommerce-growth-intelligence.procurement_ocds_incremental_lab`, using
`CREATE_NEVER` and `WRITE_EMPTY`, not `WRITE_TRUNCATE` or append.
Zero-row entity tables remain untouched. It verifies per-job output row counts
and each destination's observed schema/count after loading.

**No multi-table atomicity:** each load job can succeed independently. A
later failure or timeout can leave some tables populated and others empty,
even though each table's individual WRITE_EMPTY guard is atomic. Stop on
error and inspect the job ID and table inventory; never blindly rerun or
delete prior outputs. The script does not attempt compensating writes.

Metadata verification is not a full row-value comparison. A separate
post-load lab readback should independently verify the complete contents of
all eight lab tables before declaring the first isolated pilot published.

This is the **first-empty-lab-only** flow. It is not yet a solution for
subsequent changes to existing OCIDs. Those require safely constructing
complete versioned data and a tested non-DML publication mechanism; no
unverified multi-table swap is implied.
