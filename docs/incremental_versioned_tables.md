# Create-only versioned generation tables

The isolated versions dataset has been independently verified as present and
empty in `europe-west2`. The verified local snapshot generation is
`v_d71e324850d12c5de97d2a12`.

This script plans eight separate, *empty*, generation-specific BigQuery
tables with the verified logical schema. It refuses unknown objects,
schema drift and partially or fully provisioned instances of the same
generation. Earlier generations may coexist. Writes require a new and
exact confirmation and billing-disabled preflight.

## Offline tests and read-only preflight

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_provision_ocds_versioned_tables -v
python -m unittest discover -s tests_python
python -m scripts.provision_ocds_versioned_tables --snapshot-dir local_sources/incremental_snapshots/pilot-v1
python -m scripts.provision_ocds_versioned_tables --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --check
```

Expected full test count: **357 tests**. The final preflight is metadata
read-only and should report eight missing generation tables. All commands
above have `cloud_changes=false`.

A later, separately approved create-only operation may create these eight
empty tables using `exists_ok=False`. Table creation is NOT atomic across
the generation; stop and inspect if a failure occurs after some tables
were created. The provisioner does not upload records, switch any reporting
version or modify the pilot lab, original OCDS warehouse, dbt or Power BI.

Batch loading, independent full readback, safe selection of a validated
generation, recovery, durable receipts, and recurring orchestration remain
future work. Sandbox table retention is limited; local snapshots must
remain durable.
