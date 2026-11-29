# Offline process-level dbt mart reference

This step creates a deterministic **Python reference**, independent of dbt SQL
execution, for the proposed `fct_ocds_v1_process_observations` and
`fct_ocds_v1_record_quality` models. It is based exclusively on the
unchanged, hash-verified P0+P1 analytical NDJSON candidate.

From the repository root on feature/portfolio-readiness:

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.reconcile_ocds_dbt_marts_offline
```

The third command first reruns the eight-table source/manifest, pointer,
relationship and NUMERIC casting preflight, then derives one row per OCID
without joining individual awards to contracts. It prints source fingerprints,
expected mart row counts, SHA-256 fingerprints of deterministic canonical
Python reference rows, and reporting-safe counts.

Expected for the reviewed 2026-11-29 pilot: 434 process and quality rows;
439 awards, including 91 pending; 238 contracts, including 237 with reported
signature dates and 9 with reported amendments; 379 processes without a
top-level tender classification; 373 processes with one available release.
No monetary amounts are added as expenditure.

The fingerprints are of the **Python reference projections**, NOT future
dbt-built table files; they can support future per-OCID reconciliation
with carefully ordered output and equivalent column representations.
The reference mirrors only the two selected mart SQL models, and doesn't
implement the entire national semantic-quality policy.

Ten additional tests cover protection from one-to-many join multiplication,
status and numeric semantics, orphan process references, duplicate keys,
repeatability and no output mutation. This step does not run SQL, create
BigQuery datasets, use cloud credentials, modify 2025 dbt models or trigger
a Power BI refresh. BigQuery dry-run, compilation and live execution
will need separate approval of project/region, permissions and cost.
