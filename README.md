# UK Procurement Intelligence

**BigQuery · dbt · SQL · Power BI · GitHub Actions**

I used a 2025 extract of UK Find a Tender data to examine procurement activity and the completeness of the underlying records. The central question was what the data could support when many award records lacked amounts or dates.

I loaded the data into BigQuery, built four dbt models and a two-page Power BI report, and checked the reporting figures against the earlier analytical views. I also added a Python CSV audit and tested an upload to a separate BigQuery staging dataset.

This is an analytics-engineering project, not an estimate of government spending. The original 2025 extract and reporting pipeline remain separate from a newer OCDS pilot built around available release histories. The Power BI reports run locally, and neither dataset should be treated as complete coverage of UK procurement.

The original project code is available under the [MIT licence](LICENSE). This licence does not cover third-party procurement data, dbt dependencies or separately licensed source materials.

For the implementation and interview questions, see [Explaining the project](docs/project_walkthrough.md). The [end-to-end pipeline plan](docs/end_to_end_pipeline.md) covers the ongoing work to automate source acquisition, incremental updates and monitoring.

## 2026 OCDS pilot

I added a separate OCDS pipeline to work with procurement release histories rather than only the original flat extract. It keeps the source releases and their provenance, reconstructs the available history, and checks the analytical output before loading it into BigQuery. The verified pilot contains **434 procurement processes** and **554 available release versions**.

The new data is kept apart from the 2025 reporting tables. I loaded **eight analytical landing tables** into `procurement_ocds_landing_sandbox` and deployed **12 dbt views** to `procurement_ocds_models_sandbox`. All **28 dbt tests** passed in BigQuery. Two process-level marts, each with 434 rows, were also compared against independently prepared reference results.

### OCDS Power BI report

The [single-page OCDS report](powerbi/UK_Procurement_Intelligence.pbix) uses those two process-level marts. It shows the **434 processes**, **286 recorded buyer IDs**, and the proportion of processes with published award or contract records. It also breaks down tender statuses and procurement methods, and makes two important limitations visible: **379 processes** have no top-level classification and **373** have only one available release.

The report is a local Power BI file. Its award and contract coverage measures describe what is recorded in the sample, not whether a procurement succeeded. Published amounts are not treated as payments or total government spending. Even after the targeted history backfill, lifetime release completeness is not established.

The older 2025 dashboard and models are still documented below. For the new deployment's scope and validation checks, see [the OCDS dbt deployment guide](docs/ocds_dbt_live_deployment.md).


### Incremental update and recovery pilot (December 2026)

I also tested a separate, controlled incremental workflow with two small,
immutable generations. The first contained one process and one release; a
second process was retrieved with seven available publisher releases (six
previously unobserved), reconstructed and added to a cumulative snapshot.
The resulting `pilot-v2` has **2 processes, 8 release events and 22 analytical
rows** across eight tables. Its isolated BigQuery generation passed exact-content
verification, and the eight load jobs have a validated event journal.

I recorded verification receipts and offline generation-selection proposals,
then created a checksum-verified backup of **65 local evidence files** and
validated an isolated restore. **460 Python tests passed**, including mocked
interrupted-job scenarios. This pilot has **not** switched the existing dbt
models or Power BI reports, and it is not a scheduled unattended service.
Source captures and verification evidence are kept out of Git. BigQuery
Sandbox expiration, verification beyond 100 records, and cloud restoration
remain documented limitations. See the
[two-generation incremental walkthrough](docs/incremental_pilot_walkthrough.md)
for the architecture, checks, safe commands and remaining work.

## The data (2025 extract)

The extract came from the [UK Find a Tender publication listed by the Open Contracting Partnership](https://data.open-contracting.org/en/publication/41).

| What I worked with | Count |
| --- | ---: |
| Procurement processes | 50,265 |
| Award records | 60,344 |
| Normalised buyer IDs | 6,486 |
| Processes with at least one award record | 37,038 |
| Processes with no award record | 13,227 |

These figures describe the particular extract I used, rather than every UK procurement or a live feed.

### What stood out

Missing data turned out to be one of the main findings:

| Missing information | Count |
| --- | ---: |
| Award records without an amount | 54,663 (90.6%) |
| Award records without a date | 54,687 (90.6%) |
| Processes without a procurement category | 17,647 (35.1%) |
| Processes with at least one award record missing an amount | 32,575 |

With over 90% of award rows missing amounts, I didn't think it would be meaningful to present a total-spend figure. Instead, the reporting focuses on the number of processes, recorded buyers, award-record coverage and the completeness of the data.

It's also worth separating **an award record being present** from a contract actually being completed or signed. The data doesn't allow me to treat those as the same thing.

## How the 2025 pipeline works

The original data came from the publication's `main` and `awards` worksheets, which I exported to CSV and loaded into `procurement_raw`. The workbook download and export remain manual. I later added a CSV audit and an optional loader, tested against a **separate staging dataset**; it does not automatically update the reporting data.

```text
2025 Find a Tender workbook
          |
          | manual CSV export and original load
          v
BigQuery: procurement_raw
    |                     |
    | main_2025           | awards_2025
    v                     |
stg_procurement_main      |
    |                     |
    +----> dim_buyer      |
    |                     |
    +-----+---------------+
          v
int_procurement_award_counts
          |
          v
    fact_procurement

dim_buyer + fact_procurement
          |
          v
Power BI Desktop (local)

Separate validation path:
CSV exports --> Python audit --> procurement_ingest_dev (staging only)
```

Both Power BI queries now read from `procurement_dbt_dev`, using the `fact_procurement` and `dim_buyer` dbt views. I originally built the report using separate `procurement_analytics` views, then changed the Power Query connections after reconciling the fact-model columns. The report remains a local `.pbix` file.

### The four dbt models

| Model | What it does |
| --- | --- |
| [`stg_procurement_main`](models/staging/stg_procurement_main.sql) | Cleans buyer IDs while retaining the original source fields |
| [`int_procurement_award_counts`](models/intermediate/int_procurement_award_counts.sql) | Groups award rows by process and counts missing amounts and dates |
| [`dim_buyer`](models/marts/dim_buyer.sql) | Keeps one row per normalised buyer ID and selects a representative name |
| [`fact_procurement`](models/marts/fact_procurement.sql) | Produces one reporting row per procurement process |

Buyer IDs are trimmed and converted to uppercase, mainly to avoid case-related mismatches. That doesn't mean I've resolved every buyer to a unique real-world organisation.

## How I checked the 2025 results

The project has **13 dbt data tests**. They cover unique and non-null identifiers, buyer relationships, award-count consistency and checks that missing-value counts can't exceed the number of award rows.

I also compared all 12 columns of the dbt fact model with the original BigQuery reporting view. The comparison returned **zero differences in either direction**, and an independently executed local dbt build passed all four models and 13 tests.

There's also a [GitHub Actions workflow](.github/workflows/dbt-ci.yml) that runs when changes are proposed for `main`. It checks dbt parsing and uses [SQLFluff](.sqlfluff) to lint the SQL.

**The GitHub checks don't run BigQuery queries or the 13 data tests.** Those require a connected warehouse; the full tests above were run locally.

## Original Power BI report (2025 extract)

I built two pages in Power BI to make the results easier to explore.

### Market Overview

This page shows how many procurement processes and award records are in the extract, which reported statuses are most common, and which contracting authorities appear most often. It also includes filters for procurement category and contracting authority.

![Market Overview dashboard](docs/images/market-overview.png)

[View the Market Overview screenshot at full size](docs/images/market-overview.png)

### Data Quality

The missing values were one of the most interesting parts of the analysis. This page shows how often award amounts, dates and procurement categories are reported, including the differences between procurement categories. For example, only **9.4% of award records** have a reported amount.

![Data Quality dashboard](docs/images/data-quality.png)

[View the Data Quality screenshot at full size](docs/images/data-quality.png)

The `Unknown` category represents records without a reported procurement category. Its higher award-amount reporting rate is a completeness measure within that group, not evidence that those procurements have better data overall or higher contract values.

I captured these screenshots before switching the report to the dbt views. After changing both Power Query connections, I checked that the Market Overview and Data Quality KPIs and the category reporting rates still matched. The Top 10 contracting authorities chart deliberately ignores the authority slicer so it can stay useful for comparisons.

## Running the original dbt project

You'll need Python 3.13, Google Cloud CLI, access to BigQuery, and the raw tables described in the [data-loading guide](docs/data_loading.md). The repository doesn't currently automate downloading or loading the source files.

From the project folder in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
gcloud auth application-default login
```

Use [`docs/profiles.example.yml`](docs/profiles.example.yml) as a starting point for your local `~/.dbt/profiles.yml` and replace the project placeholder. Keep credentials out of Git. My development setup uses `europe-west2` and the `procurement_dbt_dev` dataset.

If the raw tables live in a different project from the dbt target, set the `PROCUREMENT_SOURCE_PROJECT` environment variable to the raw-data project ID.

```powershell
dbt debug
dbt parse --no-partial-parse
dbt build --select +fact_procurement +dim_buyer
```

To run the SQL linting checks locally:

```powershell
python -m pip install -r requirements-dev.txt
sqlfluff lint models tests
```

## What still needs work

The biggest limitation is the source data itself: most award values and dates are missing, some processes have many award rows, and normalised buyer IDs don't necessarily identify distinct organisations. This makes process counts and reporting completeness much more defensible than spending estimates.

The source download and workbook export are still manual. I added a [CSV audit and staging loader](docs/ingestion.md) and tested a load into a separate BigQuery dataset on 29 November 2026. The staged row counts and missing-value totals matched the audited CSVs. This does not replace the original ingestion process or change the reporting tables. GitHub CI still doesn't run warehouse-backed tests for the original 2025 pipeline. The new OCDS dbt tests were run separately against BigQuery, and its local Power BI report is included under `powerbi/`.
