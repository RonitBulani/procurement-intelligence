# Incremental BigQuery lab metadata checks

The previous offline planner creates a non-executing eight-table reconciliation
SQL preview for a single affected OCID. This stage checks local candidate
integrity and optionally reads cloud **metadata** for two strictly named,
isolated incremental test datasets.

Use, from the feature branch:

```powershell
python -m unittest tests_python.test_check_ocds_incremental_cloud -v
python -m unittest discover -s tests_python
python -m scripts.check_ocds_incremental_cloud
```

The default offline preflight does not connect to Google Cloud. Optionally,
when desired:

```powershell
python -m scripts.check_ocds_incremental_cloud --check
```

The optional check calls only BigQuery `get_dataset` and `get_table` to
inspect identities, locations, table types, and full expected column schemas.
It runs **zero SELECT queries and zero BigQuery write jobs**. Missing lab
datasets/tables are reported as not ready rather than created.

The only permitted metadata targets are:
- `ecommerce-growth-intelligence.procurement_ocds_incremental_lab`
- `ecommerce-growth-intelligence.procurement_ocds_incremental_stage`

The existing `procurement_ocds_landing_sandbox` and model sandbox, old 2025
datasets, and Power BI report are **never touched**. This preflight is
not a data-matching or update authorization. An actual isolated loader
still needs staging upload, row-content verification, bounded transactions,
post-write checks, fault-injection/retry tests, and an explicit execution gate.

If `--check` reports `NOT_PROVISIONED`, do not create resources automatically;
that result is useful for deciding the next isolated setup step.
