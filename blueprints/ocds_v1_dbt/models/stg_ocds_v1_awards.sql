-- Inactive blueprint. This is one row per existing source awards key.
{{ config(materialized='view') }}
SELECT ocid, award_id, title AS award_title, status AS award_status, award_date_utc,
 amount_decimal AS published_award_net_text,
amount_gross_decimal AS published_award_gross_text,
SAFE_CAST(amount_decimal AS NUMERIC) AS published_award_net_numeric,
SAFE_CAST(amount_gross_decimal AS NUMERIC) AS published_award_gross_numeric,
currency AS published_award_currency,
 amount_decimal IS NOT NULL AS has_published_award_net,
 value_kind, source_file, source_json_pointer
FROM {{ source('procurement_ocds_v1_landing', 'awards') }}
