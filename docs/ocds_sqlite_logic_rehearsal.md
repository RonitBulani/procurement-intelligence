# Offline execution rehearsal for the inactive OCDS v1 dbt blueprint

The 12 inactive dbt SQL models and 11 singular SQL tests can be rehearsed
entirely in an in-memory SQLite database with explicit, narrow equivalents
for BigQuery COUNTIF and SAFE_CAST(... AS NUMERIC).

From the project root on feature/portfolio-readiness:

    git pull --ff-only
    python -m unittest discover -s tests_python -v
    python -m scripts.rehearse_ocds_dbt_sql_offline

The last command verifies the immutable P0+P1 snapshot, derived candidate,
its 8 table counts, source pointers, and the inactive SQL blueprint first.
It then loads 4,398 source-traceable rows into SQLite memory, executes the
12 SQL models as temporary views, executes all 11 singular SQL tests, and
compares both process-grain marts **row by row** against the independent
Python reference. Their canonical fingerprints must match exactly.

Expected for this 434-process pilot:
- 12 model views and 11 passing singular tests;
- 434 rows in each reporting model;
- process observations fingerprint
  947715b08737ad95b3985b18e92cb1c0e6429abfb74a900c9c1830618bba7182;
- record quality fingerprint
  845bcd10c19bf38cad77edd1418f438147f2cc1a63d6ca0093b0f106a5a9bd7d.

This is **not** a BigQuery query or proof of BigQuery SQL compatibility.
Only inspected BigQuery expressions have SQLite equivalents: SAFE_CAST to
NUMERIC is modelled using a local SAFE_NUMERIC, and COUNTIF is a custom
aggregation. Financial casts use local floating-point solely for zero/one
checks; exact original decimal strings remain in the verified source.
The independent warehouse preflight checks full NUMERIC precision and
scale separately. Never sum amounts as paid spend or across entity grains.

The script uses Python's built-in sqlite3 and Jinja2, no new dependency,
remote connection, saved database, BigQuery access, dbt build, or Power BI
refresh. All original 2025 models, raw histories, analytical snapshots,
and main remain unchanged. Controlled BigQuery compilation and warehouse
testing require separate explicit authorization.
