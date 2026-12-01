# First isolated OCDS lab promotion: read-only preflight

The staged single-process candidate has been independently reconciled against
all eight BigQuery staging tables: four real rows and four empty tables.

Before any transactional transfer into the isolated lab, this script verifies
the candidate again, checks all eight lab destination tables are still
schema-compatible and **empty**, and reruns the bounded staging-content readback.
It rechecks the lab after readback. No DML or other BigQuery write is possible
from this command. First promotion into an empty lab is deliberately distinct
from subsequent per-OCID updates to a populated lab.

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_preflight_ocds_incremental_promotion -v
python -m unittest discover -s tests_python
python -m scripts.preflight_ocds_incremental_promotion
python -m scripts.preflight_ocds_incremental_promotion --check
```

Expected full-suite count: 319 tests. The offline command has no cloud
dependency. The `--check` mode performs a **single read-only, bounded
staging-content query** and metadata inspection for the isolated lab and stage,
never accessing existing 2025 or original OCDS datasets.

Success is `INCREMENTAL_LAB_FIRST_PROMOTION_READ_ONLY_PREFLIGHT_PASS` with
`promotion_authorized=false`. It is **not** an approval to execute the
transaction. The transaction executor, post-write readback, uncertain-job
recovery, and idempotent retry handling must still be designed and tested.
