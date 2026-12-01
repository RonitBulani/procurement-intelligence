# Versioned generation batch loading: separate approval boundary

The first eight empty generation tables were created and independently
checked in `ecommerce-growth-intelligence.procurement_ocds_incremental_versions`.
All existing lab, stage, original 2025/OCDS warehouse, models and reports are
outside the new loader scope.

The loader reads the immutable local snapshot `pilot-v1` (manifest SHA256
`d71e324850d12c5de97d2a127714deabe8284566a9f3a2d92627b73363b1f32e`)
and targets only generation `v_d71e324850d12c5de97d2a12`.

## Test without cloud writes

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_load_ocds_versioned_generation -v
python -m unittest discover -s tests_python
python -m scripts.load_ocds_versioned_generation --snapshot-dir local_sources/incremental_snapshots/pilot-v1
python -m scripts.load_ocds_versioned_generation --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --check
```

Expected suite size is **363 tests**. The offline command checks the full
hash-verified snapshot; `--check` inspects eight generation table schemas,
presence and zero row counts, using read-only BigQuery metadata only.

Only a **new explicit user authorization** permits the separate `--execute`
load operation. That operation must confirm project billing remains disabled
and uses four independent BigQuery `WRITE_EMPTY` batch jobs on the already
empty target tables with `CREATE_NEVER` and strict schema settings.
Zero-row tables stay unchanged. It prints job identifiers as each job starts.
These jobs are not group-atomic: a partial or uncertain result requires
inspection before any retry. The command does not authorize dbt or reporting
publication.

After a successful metadata-level load, the next independent step is
a bounded, read-only exact-content comparison across all eight generation
tables. Metadata/count success alone is not content verification. No
version selection or scheduled pipeline is yet authorized.
