{{ config(materialized='view') }}

WITH award_summary AS (

    SELECT
        main_ocid,
        COUNT(*) AS award_rows,
        COUNTIF(value_amount IS NULL) AS missing_amount_rows,
        COUNTIF(date IS NULL) AS missing_date_rows

    FROM {{ source('procurement_raw', 'awards_2025') }}

    GROUP BY main_ocid
)

SELECT
    m.ocid,
    m.buyer_id,
    m.buyer_id_raw,
    m.buyer_name_raw,
    m.tender_title,
    m.tender_status,
    m.is_dps,
    m.procurement_category,
    m.procurement_category_raw,

    COALESCE(a.award_rows, 0) AS award_rows,
    COALESCE(a.missing_amount_rows, 0) AS missing_amount_rows,
    COALESCE(a.missing_date_rows, 0) AS missing_date_rows,

    COALESCE(a.award_rows, 0) > 0 AS has_award_record

FROM {{ ref('stg_procurement_main') }} AS m

LEFT JOIN award_summary AS a
    ON m.ocid = a.main_ocid
