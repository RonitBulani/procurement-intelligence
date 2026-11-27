# UK Procurement Intelligence — Analytics Engineering Pipeline

A data analytics and engineering project exploring UK public procurement activity using Google BigQuery, dbt Core, SQL and Power BI.

## Project Overview

This project develops a reproducible analytics pipeline for examining procurement processes, contracting authorities, award-record coverage and source-data completeness.

It uses 2025 UK Find a Tender data to demonstrate data transformation, dimensional modelling, data-quality testing and business intelligence reporting.

**Technologies:** Python, SQL, Google BigQuery, dbt Core, Git and Power BI.

## Data Source

Source: [Open Contracting Partnership — UK Find a Tender publication](https://data.open-contracting.org/en/publication/41)

The current dataset contains:

| Metric | Value |

|---|---:|

| Procurement processes | 50,265 |

| Award records | 60,344 |

| Distinct normalised buyer IDs | 6,486 |

| Processes with award records | 37,038 |

| Processes without award records | 13,227 |

Source records were extracted from the published workbook and loaded into BigQuery as CSV files.

## Architecture

```text
BigQuery: procurement_raw
    |
    +-- main_2025
    |      |
    |      v
    |   stg_procurement_main
    |      |
    |      +------------------> dim_buyer
    |      |
    |      v
    +--> int_procurement_award_counts <-- awards_2025
             |
             v
        fact_procurement

dbt output: procurement_dbt_dev
```

The dbt development models are validated separately from the
existing Power BI reporting models.

Power BI currently reads:
- procurement_analytics.dim_buyer
- procurement_analytics.fact_procurement

The raw tables must be loaded before the dbt pipeline runs.

## Data Modelling

**stg_procurement_main**

Cleans buyer identifiers, preserves original source fields and prepares procurement attributes for downstream transformations.

**int_procurement_award_counts**

Aggregates award records by procurement identifier and calculates award counts, missing amount counts and missing date counts.

**dim_buyer**

Contains one row per normalised buyer identifier. Selects a representative organisation name based on observed frequency.

Buyer IDs are normalised to uppercase to avoid case-related relationship problems. Different identifiers are not automatically assumed to represent different real-world organisations.

**fact_procurement**

Contains one row per procurement process and includes procurement attributes, buyer identifiers, award-record counts and data-quality indicators.

## Data Quality and Validation

The pipeline includes 13 automated dbt tests covering:

- Unique and non-null procurement identifiers

- Unique and non-null buyer dimension identifiers

- Fact-to-dimension referential integrity

- Award-record count consistency

- Non-negative and non-null data-quality counts

- Missing amount and date counts not exceeding total award counts

The dbt fact model was also reconciled against the original BigQuery analytical view across all 12 reporting fields.

**Reconciliation result: zero differences in either direction.**

## Key Data Quality Findings

| Finding | Result |

|---|---:|

| Award records missing amounts | 54,663 (90.6%) |

| Award records missing dates | 54,687 (90.6%) |

| Procurement processes with missing categories | 17,647 (35.1%) |

| Processes affected by missing award amounts | 32,575 |

These findings demonstrate the importance of assessing data completeness before using procurement data for financial analysis.

## Reproducing the Pipeline

### Prerequisites

- Python 3.13

- dbt Core and `dbt-bigquery`

- Google Cloud CLI

- Access to a Google BigQuery project

- Raw source tables loaded into BigQuery

Install the dbt BigQuery adapter in a Python virtual environment:

```powershell

python -m pip install -r requirements.txt

```

Authenticate locally:

```powershell

gcloud auth application-default login

```

Use `docs/profiles.example.yml` as a configuration template. Keep your real `profiles.yml` outside the repository and configure your own Google Cloud project, dataset and region.

The development setup uses the `europe-west2` BigQuery region.

Validate the connection:

```powershell

dbt debug

```

Build and test the analytical pipeline:

```powershell

dbt build --select +fact_procurement +dim_buyer

```

The raw BigQuery tables must already exist. This repository currently covers transformation and validation; source-data ingestion is not yet automated.

## Business Intelligence

Two Power BI report pages have been developed:

**Market Overview**

Procurement activity, buyer comparisons, reported procurement status and award-record coverage.

**Data Quality**

Award amount completeness, award date completeness, category reporting and affected procurement processes.

The current Power BI reports remain connected to the original `procurement_analytics` dataset while the dbt development models are validated separately.

## Limitations

- Award-record presence does not establish successful contract award or completed procurement.

- Missing award amounts prevent reliable estimation of total procurement spending.

- Some processes contain multiple award records; award rows should not automatically be interpreted as distinct signed contracts.

- Buyer identifiers have been normalised, but full organisation entity resolution has not been performed.

- Data-quality metrics describe source completeness, not supplier or contracting-authority performance.

## Current Status

- Core dbt transformations implemented

- 13 automated data tests passing

- Fact-model reconciliation completed

- Power BI Market Overview and Data Quality pages developed

- Local Git version control established

Planned improvements include source ingestion automation, workflow orchestration, additional data tests and deployment documentation.
