# Inactive OCDS v1 dbt blueprint

The proposed BigQuery-dialect dbt transformations live under blueprints/ocds_v1_dbt/, deliberately outside the active models/ directory. There are 8 staging views, 2 intermediate process-level coverage views and 2 reporting views, supported by 11 custom SQL tests. No existing 2025 reporting model or Power BI dataset is changed.

Run from the repository root on feature/portfolio-readiness with the virtual environment active:

    git pull --ff-only
    python -m unittest discover -s tests_python -v
    python -m scripts.audit_ocds_dbt_blueprint

The final command performs offline, read-only validation of all 26 blueprint payload hashes, Jinja rendering, model boundaries, composite keys, amount cast checks, and source lineage against the immutable 434-process OCDS snapshot. It does not run dbt or connect to BigQuery. Expect 192 total tests after the eight new unit tests are pulled.

Amounts remain published values, not verified expenditure. The staging models preserve raw numeric text, currency, null and zero status, alongside separate SAFE_CAST outputs for controlled reporting. No monetary amounts are aggregated in the blueprint. The quality reporting view contains selected coverage indicators, not all historical source anomalies.

Before any live deployment, confirm project, region, permissions, billing/cost envelope, dataset routing including dbt custom schema generation, and isolated source loading; then validate the SQL with dbt parse, dbt build and BigQuery tests in an approved sandbox. The current blueprint is not deployed and gives no permission to alter original 2025 data, source SQLite, current P0+P1 snapshot, Power BI, or the main branch.

## Windows line endings

The blueprint manifest records SHA-256 fingerprints of the committed LF text.
Windows Git checkouts may transparently use CRLF. The offline audit accepts
those two byte representations only when CRLF-to-LF conversion reproduces
the exact committed fingerprint. Any substantive file alteration still fails.
No tracked files, source data, manifest checksums or dbt models are rewritten
by this check.
