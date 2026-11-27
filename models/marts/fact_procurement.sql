{{ config(materialized='view') }}

SELECT
    ocid,
    buyer_id,
    buyer_name_raw,
    tender_title,
    tender_status,
    procurement_category_raw AS procurement_category,
    is_dps,
    award_rows,
    missing_amount_rows,
    missing_date_rows,
    has_award_record,
    buyer_id_raw

FROM {{ ref('int_procurement_award_counts') }}
