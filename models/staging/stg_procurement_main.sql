{{ config(materialized='view') }}

SELECT
    ocid,

    UPPER(NULLIF(TRIM(buyer_id), '')) AS buyer_id,
    NULLIF(TRIM(buyer_id), '') AS buyer_id_raw,

    NULLIF(TRIM(buyer_name), '') AS buyer_name,
    buyer_name AS buyer_name_raw,

    tender_title,
    tender_status,

    tender_techniques_hasDynamicPurchasingSystem AS is_dps,

    NULLIF(TRIM(tender_mainProcurementCategory), '')
        AS procurement_category,

    tender_mainProcurementCategory
        AS procurement_category_raw

FROM {{ source('procurement_raw', 'main_2025') }}
