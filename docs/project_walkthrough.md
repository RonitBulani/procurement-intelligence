# Explaining UK Procurement Intelligence

This guide is a short reference for discussing the project in applications or
technical interviews. It describes what is present in this repository and
separates completed work from planned improvements.

## A short introduction

I used a 2025 Find a Tender extract to look at UK public procurement activity
and the completeness of the underlying records. I loaded two source tables
into BigQuery, wrote dbt models to report at procurement-process level, and
built a local two-page Power BI report.

One of the main findings was that around 90.6% of award records had no
reported amount. Rather than estimate a misleading total spend, I focused on
process counts, award-record coverage, buyers and missing-data rates.

## How the data flows

1. The published workbook's `main` and `awards` worksheets were manually
   exported to CSV.
2. The original files were loaded into
   `procurement_raw.main_2025` and `procurement_raw.awards_2025`.
3. `stg_procurement_main` cleans and normalises buyer identifiers.
4. `int_procurement_award_counts` groups award records by
   `main_ocid`, then joins those counts back to the process table.
5. `dim_buyer` selects one representative name per normalised buyer ID.
6. `fact_procurement` provides one reporting row per process.
7. Power BI reads `fact_procurement` and `dim_buyer` from the dbt
   development dataset.

The later Python ingestion tool checks CSV structure, process IDs, missing
values and checksums. It can load files to a separate staging dataset, but
it does **not** update the original reporting tables automatically. In the
dbt model graph, `dim_buyer` and `int_procurement_award_counts` both depend on
`stg_procurement_main`; the intermediate model also reads raw award records.

## Questions worth practising

### Why not count each award row as a contract?

The source has 50,265 procurement processes and 60,344 award rows. Some
processes have multiple award records. An award record does not necessarily
prove that a signed contract exists. Reporting should therefore distinguish
process counts, award-row counts and actual contract outcomes.

### Why use a LEFT JOIN for the process summary?

The intermediate model starts from the process table and uses a `LEFT JOIN`
to bring in aggregated awards. That preserves processes without any award
records. An `INNER JOIN` would exclude them and understate the number of
procurement processes in the extract.

### Why aggregate before joining?

Joining every award row directly to the process table would produce
multiple rows for processes with several awards. Aggregating award rows
by `main_ocid` first allows the fact model to retain one process row
while still reporting award counts and missing-value counts.

### How is a buyer identified?

The staging model trims and uppercases `buyer_id`. The buyer dimension
keeps a representative organisation name for each normalised identifier.
This reduces simple formatting differences; it is not complete
organisation-entity resolution.

### Why not calculate total procurement spend?

Of the 60,344 award rows, 54,663 have no amount in the extract.
Summing the remaining amounts would give an incomplete figure, not a
reliable total for procurement spending. The report instead shows
coverage and completeness so that users can see what is actually reported.

### How did you verify the models?

The repository documents 13 warehouse-backed dbt data tests and a
comparison of the 12 fact-model reporting columns against an earlier
BigQuery view, with no differences in that comparison. Separately,
GitHub Actions checks dbt parsing, SQL linting and offline Python tests.
GitHub CI does **not** run the warehouse-backed data tests.

### What did the live ingestion test prove?

On 29 November 2026, a separate BigQuery staging dataset received
50,265 process rows and 60,344 award rows. Independent BigQuery queries
confirmed those totals, together with 54,663 missing amounts and
54,687 missing dates. This verified an isolated load for that export;
it was not a full field-by-field comparison with the original workbook.

### Why keep the Power BI report local?

The original 2025 dashboard is documented with screenshots. A separate
local OCDS `.pbix` file is included under `powerbi/`, but neither report
is publicly hosted. Avoid describing the dashboards as publicly deployed.

### What would you improve next?

The controlled OCDS incremental pilot now handles a targeted source-history
update, produces immutable snapshots and versioned BigQuery generations, and
verifies cloud contents. It is not scheduled or connected to a live reporting
switch. Further work includes scalable verification beyond 100 rows, durable
off-drive retention, a cloud restoration plan, safe publication/rollback,
monitoring and buyer entity resolution.

## Newer OCDS incremental demonstration

A separate two-generation OCDS pilot demonstrates a cumulative update from
one process/one release to two processes/eight releases (22 analytical rows).
The second versioned BigQuery generation passed exact-content checks across
eight tables. A load journal, verification receipt, checksum backup and
isolated evidence restoration were validated. The Python suite passed 460
tests, including simulated interrupted-job recovery scenarios. This pilot
did not change the original report or publish a live selector.

See the [incremental pilot walkthrough](incremental_pilot_walkthrough.md)
for technical details and limitations. Locally generated source and evidence
files are gitignored, so a fresh clone cannot replay the cloud evidence audit
without those files.

## Useful evidence in the repository

- [dbt fact model](../models/marts/fact_procurement.sql)
- [Award aggregation model](../models/intermediate/int_procurement_award_counts.sql)
- [Buyer dimension](../models/marts/dim_buyer.sql)
- [CSV audit and optional staging loader](../scripts/load_procurement_csv.py)
- [Ingestion verification and caveats](ingestion.md)
- [CI workflow](../.github/workflows/dbt-ci.yml)
- [Dashboard screenshots and findings](../README.md#power-bi-report)

## How to demonstrate the project

Start with the two Power BI screenshots in the README. Explain the
difference between a procurement process and an award record, then
show the aggregation model and fact table. Finish with the missing-data
finding and the verification steps. Do not claim that the source
data is live, that the pipeline is fully automated, or that missing
amounts are equivalent to zero.
