# UK Procurement Intelligence | Analytics Engineering Case Study

**BigQuery · dbt Core · SQL · SQLFluff · GitHub Actions · Power BI**

How much can we learn about UK public procurement activity when key award fields are incomplete? This project transforms a 2025 UK Find a Tender data extract into process-level reporting models, checks their consistency, and examines the reliability of award-record and data-completeness indicators.

The repository contains the **dbt transformation and testing code**, configuration examples, and **offline CI checks**. The raw-data loading step is currently manual; the Power BI report exists separately and is **not** included as a report file in this repository.

## At a glance

| Measure | Result |
| --- | ---: |
| Procurement processes | 50,265 |
| Award records | 60,344 |
| Normalised buyer IDs | 6,486 |
| Processes with at least one award record | 37,038 |
| Processes without an award record | 13,227 |
| Warehouse-backed dbt data tests validated locally | 13 |

**Source:** [Open Contracting Partnership — UK Find a Tender publication](https://data.open-contracting.org/en/publication/41). Figures describe the particular 2025 extract used for development, not the entire UK procurement market.

## Why this matters

Procurement dashboards can give a false sense of certainty if missing values are ignored. In this extract:

| Data-quality finding | Observed result |
| --- | ---: |
| Award records without reported amounts | 54,663 (90.6%) |
| Award records without reported dates | 54,687 (90.6%) |
| Processes without a recorded procurement category | 17,647 (35.1%) |
| Processes affected by at least one missing award amount | 32,575 |

The resulting reports focus on **process counts, recorded buyer identifiers, award-record presence and completeness**, rather than presenting an unreliable estimate of total contract spending.

## Architecture and scope

```text
2025 Find a Tender extract
       |
       | Manual workbook / CSV preparation and BigQuery import
       v
BigQuery: procurement_raw
    main_2025 ----------------------> stg_procurement_main
    awards_2025 ---------------------------|     |
                                          |     +--> dim_buyer
                                          v
                             int_procurement_award_counts
                                          |
                                          v
                                  fact_procurement

dbt development output: procurement_dbt_dev

Separate existing reporting path:
BigQuery procurement_analytics.{fact_procurement,dim_buyer}
                       |
                       v
              Power BI report (local)
```

The dbt models are created as BigQuery views. The existing Power BI report **still connects to `procurement_analytics`**, not to `procurement_dbt_dev`. It has not yet been migrated to the dbt outputs.

## Data model

| dbt model | Grain and purpose |
| --- | --- |
| [`stg_procurement_main`](models/staging/stg_procurement_main.sql) | One row per source process; trims and uppercases buyer IDs while retaining raw values |
| [`int_procurement_award_counts`](models/intermediate/int_procurement_award_counts.sql) | One row per process; left-joins aggregated award counts and missing-value counts |
| [`dim_buyer`](models/marts/dim_buyer.sql) | One row per non-null normalised buyer ID; chooses a representative observed name |
| [`fact_procurement`](models/marts/fact_procurement.sql) | One row per procurement process; provides reporting fields and award-record indicators |

Normalising buyer IDs reduces case-related mismatches, but it does **not** resolve all real-world organisation identities. The fact table deliberately retains source category values, including missing values.

## Validation and engineering practices

- **13 dbt tests** for unique and non-null identifiers, buyer relationships, award-record consistency and valid quality-count boundaries. See [model YAML files](models/) and [custom SQL tests](tests/).
- A previous local BigQuery-backed build passed **4 models and 13 data tests**. The dbt fact output was compared with the original analytical view across its 12 reporting columns; both directions of the comparison produced **zero differences**.
- [GitHub Actions CI](.github/workflows/dbt-ci.yml) runs on pull requests to `main` and on pushes to `main`. It installs pinned Python dependencies, parses the dbt project, lists model/test nodes, and runs SQLFluff.
- [SQLFluff](.sqlfluff) checks BigQuery SQL with the currently enabled `CP01` and `AM04` rules.

**Scope of CI:** The GitHub-hosted checks are **offline**. They do not authenticate to BigQuery, execute models, validate current source data or deploy reporting views. The warehouse-backed test results above are from local validation.

## Power BI reporting

Two report pages have been built locally:

- **Market Overview:** process and award-record counts, category and buyer filtering, reported tender status, and award-record coverage.
- **Data Quality:** amount, date and category reporting completeness, including comparisons by procurement category.

Dashboard screenshots and the Power BI report file are **not yet published** here. The reporting layer currently uses separate `procurement_analytics` views, as indicated in the architecture.

## Reproduce the dbt transformations

**Requirements:** Python 3.13, Google Cloud CLI, access to a BigQuery project in a suitable region, and the two raw tables described in [`docs/data_loading.md`](docs/data_loading.md).

On Windows PowerShell, from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
gcloud auth application-default login
```

Copy [`docs/profiles.example.yml`](docs/profiles.example.yml) to your local `~/.dbt/profiles.yml` and replace `YOUR_GOOGLE_CLOUD_PROJECT_ID` with your project ID. Keep this real profile and credentials **outside Git**. The development setup uses region `europe-west2` and target dataset `procurement_dbt_dev`; adjust these as needed.

If your raw data is in a different Google Cloud project, set `PROCUREMENT_SOURCE_PROJECT` to that project ID. Otherwise, dbt uses the target project's ID.

```powershell
dbt debug
dbt parse --no-partial-parse
dbt build --select +fact_procurement +dim_buyer
```

For local SQL linting:

```powershell
python -m pip install -r requirements-dev.txt
sqlfluff lint models tests
```

**Reproducibility boundary:** This repository provides the transformations and tests, not a complete scripted extraction and import process. A new user must prepare and load compatible raw tables first; see the loading guide for the required fields and validation queries.

## Key limitations

- An **award record is not proof of a completed or signed contract**. Some procurement processes have many related award records.
- With more than 90% of award rows lacking amounts, **total reported procurement spending cannot be estimated reliably** from this extract.
- Buyer ID normalisation is not full organisation entity resolution.
- Missing fields may reflect reporting practices rather than procurement performance.
- The dataset is a specific 2025 extract, not a real-time feed.
- Raw ingestion, warehouse-backed CI and Power BI deployment remain manual or separate.

## Next improvements

Publish approved dashboard screenshots, document or automate the exact source-to-CSV preparation, add source-level integrity tests and a warehouse-backed test environment, and move Power BI onto validated dbt marts.
