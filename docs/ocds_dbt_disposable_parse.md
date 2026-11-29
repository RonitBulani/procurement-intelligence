## Disposable dbt parse of inactive OCDS v1 blueprint

Run from the project root on feature/portfolio-readiness, with the existing .venv activated:

    git pull --ff-only
    python -m unittest discover -s tests_python -v
    python -m scripts.parse_ocds_dbt_blueprint_offline

The new script first checks the prior static blueprint audit and local source lineage, then copies the 12 draft models, 11 custom SQL tests, and YAML source metadata into a temporary, separate dbt project. It creates a synthetic BigQuery profile using a non-live project identifier, executes dbt parse with partial parsing disabled, and validates the resulting manifest for exactly 12 models, 8 source tables, and 11 singular SQL tests. The temporary project is discarded. No real profiles, credentials, BigQuery datasets, or dbt builds are used.

The pinned dependencies are dbt-core==1.12.7 and dbt-bigquery==1.12.4; seven new Python tests cover manifest contents, isolation and failure handling. Expected status: OCDS_DISPOSABLE_DBT_PARSE_PASS. dbt parse validates project structure without querying the warehouse. It does NOT demonstrate executable BigQuery SQL, source availability, billing safety, or approved deployment. Original 2025 dbt models and dashboards remain untouched.
