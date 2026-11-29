# Getting the source data into BigQuery

The dbt models need two BigQuery tables before they can run. I originally prepared these from a 2025 UK Find a Tender workbook, using the `main` and `awards` sheets. I exported the sheets to CSV and loaded them into BigQuery by hand.

The original workbook download and CSV export are still manual. I have since added a [CSV audit and optional staging loader](ingestion.md) to check the exports and test an isolated BigQuery load. This guide explains what the dbt models expect and how to check the data after loading it.

## Where the data came from

The source is the [UK Find a Tender publication listed by the Open Contracting Partnership](https://data.open-contracting.org/en/publication/41).

My development extract had:

| Source table | Rows |
| --- | ---: |
| `procurement_raw.main_2025` | 50,265 |
| `procurement_raw.awards_2025` | 60,344 |

I don't have a download timestamp, original workbook checksum or record of the exact CSV export and BigQuery load settings in this repository. A newer copy of the source may give different results, so the figures here should be treated as reference counts from my extract, not guaranteed counts for every download.

## Preparing the tables

1. Download the relevant 2025 workbook or export from the publication.
2. Save the `main` and `awards` sheets as separate UTF-8 CSV files, keeping the original column names.
3. Create a BigQuery dataset called `procurement_raw` in your chosen project and region.
4. Load the files into `main_2025` and `awards_2025`. Check the column types instead of assuming BigQuery's automatic detection will interpret every field correctly.
5. Compare the loaded data with the checks below before running dbt.

### Columns the models use

You don't need every source column for these transformations, but the following fields must be present:

| Table | Columns | Used for |
| --- | --- | --- |
| `main_2025` | `ocid` | Identifying each procurement process |
| `main_2025` | `buyer_id`, `buyer_name` | Buyer grouping and names |
| `main_2025` | `tender_title`, `tender_status` | Reporting fields |
| `main_2025` | `tender_mainProcurementCategory` | Procurement category |
| `main_2025` | `tender_techniques_hasDynamicPurchasingSystem` | DPS indicator |
| `awards_2025` | `main_ocid` | Linking awards to processes |
| `awards_2025` | `value_amount`, `date` | Checking missing amounts and dates |

Buyer and category fields need types compatible with BigQuery string functions. Keep missing values as SQL `NULL` where appropriate: an empty string and a null aren't always treated the same way. Check the DPS field's type and values against the source before loading it.

## Check the loaded data

Replace `YOUR_PROJECT` with your Google Cloud project ID and run these queries in BigQuery:

```sql
SELECT
    COUNT(*) AS main_rows,
    COUNT(DISTINCT ocid) AS distinct_ocids,
    COUNTIF(ocid IS NULL) AS null_ocids
FROM `YOUR_PROJECT.procurement_raw.main_2025`;

SELECT
    COUNT(*) AS award_rows,
    COUNTIF(value_amount IS NULL) AS missing_amount_rows,
    COUNTIF(date IS NULL) AS missing_date_rows
FROM `YOUR_PROJECT.procurement_raw.awards_2025`;

SELECT
    COUNT(*) AS orphan_award_rows
FROM `YOUR_PROJECT.procurement_raw.awards_2025` AS a
LEFT JOIN `YOUR_PROJECT.procurement_raw.main_2025` AS m
    ON a.main_ocid = m.ocid
WHERE m.ocid IS NULL;
```

For my extract, the row counts were **50,265 processes** and **60,344 award rows**. There were **54,663 award rows without amounts**, **54,687 without dates**, and **no orphan award rows**.

If your counts don't match, first check whether you downloaded the same snapshot, whether the CSV export retained all rows, and whether BigQuery loaded the missing values as expected.

## Build the dbt models

Use [`profiles.example.yml`](profiles.example.yml) to set up a local dbt connection. Then run:

```powershell
dbt debug
dbt build --select +fact_procurement +dim_buyer
```

The example profile writes dbt views to `procurement_dbt_dev`. My local Power BI report now reads `fact_procurement` and `dim_buyer` from that dataset. The report file itself isn't included here.

## A few things to keep in mind

These checks won't prove that every source field is accurate. They mainly catch problems with row counts, missing identifiers and the link between processes and award records.

An award row doesn't necessarily mean a signed contract, and missing amounts are far too common here to support a reliable total-spend figure.

The repository currently includes the dbt transformations and tests, but **not** the raw CSVs, an export script, the Power BI `.pbix` file or any cloud credentials.
