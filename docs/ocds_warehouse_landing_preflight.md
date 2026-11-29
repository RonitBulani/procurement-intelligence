# Read-only OCDS BigQuery landing preflight

This project already has working 2025 BigQuery and dbt models backed by
procurement_raw.main_2025 and procurement_raw.awards_2025. DO NOT change them
or point the existing Power BI report at this 2026 observed-release candidate.

The proposed new source is an independently hash-verified 434-process,
554-release P0+P1 sample with 8 analytical entity grains (4,398 rows).
Only the 8 staged JSONL files, their candidate audit and schema, and the
6-file P0+P1 consolidated parent snapshot are read.

Commands on feature/portfolio-readiness from the repo root:

    git pull --ff-only
    python -m unittest discover -s tests_python -v
    python -m scripts.plan_ocds_warehouse_landing

No --execute is provided because this is ONLY a planner. No BigQuery call,
GCP billing, network access, local data write, dbt build or source mutation.

The planner checks:
- All 10 candidate SHA-256 payload hashes;
- Parent P0+P1 manifest identity and prepared/compiled data hashes;
- Every row's schema, non-empty and unique composite key;
- All award, lot, supplier and contract foreign-key relationships;
- All 4,398 source pointers and IDs against the immutable parent snapshot;
- Published currency and financial amount values against source fields;
- Decimal values for non-rounding BigQuery NUMERIC precision/scale compatibility;
- Explicit table-by-table BigQuery landing schema mapping.

Current dataset preflight observations:
- 4,398 analytical rows across 8 files.
- 1,150 present published net or gross amount cells.
- 0 NUMERIC values requiring rounding or out-of-range.
- Several source currencies, including GBP, EUR, AED, EGP and HRK; these
  require careful review before any monetary aggregation.

Amounts remain STRING columns in the proposed landing schemas, even though
their present values are numerically representable. An isolated typed model
can later cast carefully with SAFE_CAST checks after an approved load.
Timestamps are mapped to TIMESTAMP, boolean to BOOL, count to INT64,
and array-of-string attributes to REPEATED STRING.

Crucially, none of these figures measures actual money paid. Tender
estimates, lot estimates, pending and active awards, contracts, amendments
and paid expenditure occupy different business states and grains.
No monetary values from multiple levels should be summed as if additive.

This preflight PASS is *not* permission or instruction to load data.
Actual BigQuery datasets, location, cost/permissions, schema deployment,
provenance strategy, dbt models and Power BI changes require separate
review. The original 2025 reporting remains intact and independent.
