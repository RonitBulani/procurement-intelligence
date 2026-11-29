# Isolated OCDS v1 dbt blueprint (inactive)

These are draft BigQuery/dbt model files, outside the active `models/` directory.
They are NOT deployed or part of the existing dbt model paths.
The 2025 procurement_raw tables, fact_procurement, dim_buyer and Power BI
remain untouched.

Proposed landing dataset: procurement_ocds_landing_sandbox (eight entity tables).
Proposed transform dataset: procurement_ocds_models_sandbox. Exact dbt
target routing/schema naming must be verified before activation.

Eight staging models preserve composite keys, published values and currencies,
statuses, and pointers into the verified derived OCDS snapshot. Two intermediate
models count award/contract records at OCID grain. Two reporting models describe
434 observed sample processes and selected data-quality signals; they are not
national totals or actual expenditure. Do not add tender, lot, award and
contract values across grains. Pending awards, nominal values, withheld
financials and amended contracts require domain review.

All monetary SUMs are deliberately absent. Amount text and SAFE_CAST NUMERIC
fields coexist for auditability. The SQL tests cover composite keys (7),
referential integrity (3) and net/gross cast failures (1).
Jinja template rendering is static validation, NOT a BigQuery build.
Run the offline audit command documented in docs/ocds_v1_inactive_dbt_blueprint.md
before even considering an approved sandbox deployment.
