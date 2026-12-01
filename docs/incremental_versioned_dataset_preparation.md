# Isolated versioned dataset: preparation gate

The local reconciled pilot snapshot passed the 345-test suite and was
saved to `local_sources/incremental_snapshots/pilot-v1`. Its manifest
hash is `d71e324850d12c5de97d2a127714deabe8284566a9f3a2d92627b73363b1f32e`,
and its generation token is `v_d71e324850d12c5de97d2a12`.

The next storage location is deliberately separate from both the verified
incremental lab and the original OCDS warehouse:

`ecommerce-growth-intelligence.procurement_ocds_incremental_versions`

This command is offline by default. `--check` only examines dataset
metadata; it never creates, uploads, replaces or deletes data.

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_provision_ocds_versioned_dataset -v
python -m unittest discover -s tests_python
python -m scripts.provision_ocds_versioned_dataset --snapshot-dir local_sources/incremental_snapshots/pilot-v1
python -m scripts.provision_ocds_versioned_dataset --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --check
```

Expected full suite: **351 tests** (previously 345 plus six new tests).

Only after independently reviewing the results and granting a new
explicit authorization should the create-only operation be considered.
That operation can create a single new **empty** BigQuery dataset
with a default 60-day table expiration; it creates no tables, uploads
no records, and modifies neither billing nor existing datasets.

If a dataset already exists, the create-only operation refuses to act.
Future work: guarded create-only versioned tables, safe batch loading,
full readback, durable snapshot receipts, publication pointer,
orchestration, recurring monitoring and recovery.
