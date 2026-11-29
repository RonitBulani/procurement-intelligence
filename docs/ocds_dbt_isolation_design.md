# Separate OCDS v1 dbt design — no cloud or legacy changes

## Why isolation is mandatory

The current project already has the 2025 analytics pathway:

\`procurement_raw.main_2025\` and \`procurement_raw.awards_2025\`
→ \`stg_procurement_main\` → \`int_procurement_award_counts\`
→ \`fact_procurement\` and \`dim_buyer\` → existing Power BI.

The 2026 OCDS sample is **different in source, time coverage, schema, grain,
status semantics and data completeness**. Its 434 observed processes do not
replace the earlier 50,265-row 2025 reporting extract.

The separate proposed architecture is:

\`procurement_ocds_landing_sandbox\` (8 landing tables)
→ \`procurement_ocds_v1_landing\` (new dbt source)
→ \`stg_ocds_v1_*\` (8 separate staged views)
→ \`int_ocds_v1_*_by_process\` (carefully aggregated counts/coverage)
→ \`fct_ocds_v1_process_observations\` and \`fct_ocds_v1_record_quality\`
in \`procurement_ocds_models_sandbox\`.

These dataset and model names are **proposals**, not created resources.
The eventual project ID, region, permissions, billing, dataset lifetime,
credentials, deployment command and warehouse testing are still undecided.
Do not add these models under the dbt model-path until a separate approval.

## Next read-only verification

From the repository root on \`feature/portfolio-readiness\`:

\`\`\`powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.plan_ocds_dbt_isolation
\`\`\`

The last command executes the existing offline landing preflight again,
verifies that the old 2025 source and dbt model references remain separate,
and emits the proposed source, tables, keys, model names, and metric policies.
It makes **no network requests**, writes no files and does not run dbt.

## Data types and reporting constraints

Initial landing decimal values remain nullable STRINGs corresponding to the
verified derived snapshot. Its 1,150 published net/gross values currently fit
standard BigQuery NUMERIC without rounding, but a later typed model must use
explicit SAFE_CAST checks and a data-quality policy. Missing and zero remain
different. Source currency is retained (GBP, EUR, AED, EGP and HRK appear).

Acceptable early dashboard metrics: distinct OCID process counts,
tender/award/contract status distributions at their proper grains, award and
contract record completeness, buyer coverage, classification coverage and
quality-review flags. A record with published award value is not necessarily
a paid invoice, and a signed contract is not proof of payment.

Never sum tender, lot, award and contract amounts together, add repeated
historical notices, or treat the 434-process pilot as representative of all
UK procurement. Currency mismatches, nominal or withheld amounts, cancelled
lots, pending awards and amended lifetime values require source-backed review.

This document and the offline isolation planner do **not** alter BigQuery,
dbt models, Power BI, SQLite, the 2025 source tables, the P0+P1 snapshot or
the saved analytical candidate. Stay on the feature branch until final review.
