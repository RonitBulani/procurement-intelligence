# Raw data loading and source contract

This guide documents the **currently manual** source-data preparation used by the Procurement Intelligence dbt models. It is not an automated ingestion pipeline.

## Source and snapshot

- Publication: [UK Find a Tender, Open Contracting Partnership registry](https://data.open-contracting.org/en/publication/41)
- Analysis: 2025 source extract, originally prepared from the published workbook's `main` and `awards` worksheets
- Source rows observed in the development extract: **50,265** `main` records and **60,344** `awards` records
- BigQuery source dataset used for development: `procurement_raw`
- BigQuery table names: `main_2025` and `awards_2025`

**Important:** The exact download timestamp, original workbook checksum, worksheet-to-CSV conversion commands and BigQuery load-job options were not recorded in this repository. A fresh download may not reproduce the exact counts above. Record these items before claiming a deterministic end-to-end reproduction.

## Prepare the source tables

1. Download the publication's suitable 2025 workbook/export from the source above and check its documentation and reuse terms.
2. Extract the relevant `main` and `awards` worksheets as separate UTF-8 CSVs. Keep the original column headers: dbt references them directly.
3. Create a BigQuery dataset named `procurement_raw` in the intended Google Cloud project and region.
4. Load the files into `procurement_raw.main_2025` and `procurement_raw.awards_2025` respectively. Match the field types to the exported data and verify them before loading; do **not** assume autodetection will choose every type correctly.
5. Run the source checks below before building dbt models. If checks disagree with the development snapshot, investigate the file version, export procedure and schema instead of changing the reference results.

### Required raw columns

The SQL models directly reference these columns.

| Table | Column | Required use |
| --- | --- | --- |
| `main_2025` | `ocid` | Process identifier; joins award rows |
| `main_2025` | `buyer_id`, `buyer_name` | Buyer dimension and normalisation |
| `main_2025` | `tender_title`, `tender_status` | Reporting attributes |
| `main_2025` | `tender_mainProcurementCategory` | Procurement category |
| `main_2025` | `tender_techniques_hasDynamicPurchasingSystem` | Dynamic Purchasing System indicator |
| `awards_2025` | `main_ocid` | Relationship to process |
| `awards_2025` | `value_amount` | Amount reporting completeness |
| `awards_2025` | `date` | Date reporting completeness |

The current models expect buyer and category identifiers to be compatible with SQL string functions, amount/date columns to preserve `NULL` values for missing entries, and the DPS field to support the original reporting values. Check data types with BigQuery's schema display. Blank strings are not always equivalent to `NULL`.

### Suggested SQL validation

Run in the BigQuery console against **your own** project, replacing the project ID placeholder:

```sql
SELECT COUNT(*) AS main_rows,
       COUNT(DISTINCT ocid) AS distinct_ocids,
       COUNTIF(ocid IS NULL) AS null_ocids
FROM `YOUR_PROJECT.procurement_raw.main_2025`;

SELECT COUNT(*) AS award_rows,
       COUNTIF(value_amount IS NULL) AS missing_amount_rows,
       COUNTIF(date IS NULL) AS missing_date_rows
FROM `YOUR_PROJECT.procurement_raw.awards_2025`;

SELECT COUNT(*) AS orphan_award_rows
FROM `YOUR_PROJECT.procurement_raw.awards_2025` AS a
LEFT JOIN `YOUR_PROJECT.procurement_raw.main_2025` AS m
  ON a.main_ocid = m.ocid
WHERE m.ocid IS NULL;
```

For the development extract the expected row counts were **50,265 / 60,344**, with **54,663** missing award amounts, **54,687** missing award dates and **no orphan award rows**.

## Run dbt

Set up the local profile using [`profiles.example.yml`](profiles.example.yml), then:

```powershell
dbt debug
dbt build --select +fact_procurement +dim_buyer
```

The dbt output defaults to `procurement_dbt_dev` in the example profile. The Power BI report is a **separate, local artifact** still linked to earlier `procurement_analytics` views.

## Validation and interpretation limits

- This snapshot does not establish the correctness of **every** source field; inspect the source schema and investigate unexpected types or missing fields.
- Award rows can be numerous within one process; `award_rows > 0` means **records exist**, not that a procurement concluded successfully.
- With extensive missing award amounts, do not report the total as reliable contract spending.
- The published repository currently does **not** package the source files, source conversion script, the Power BI `.pbix` or cloud credentials.
