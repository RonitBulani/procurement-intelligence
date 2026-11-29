-- Inactive blueprint. This is one row per existing source contracts key.
{{ config(materialized='view') }}
SELECT ocid, contract_id, award_id, title AS contract_title,
 status AS contract_status, date_signed_utc, has_reported_amendments,
 amount_decimal AS published_contract_net_text,
amount_gross_decimal AS published_contract_gross_text,
SAFE_CAST(amount_decimal AS NUMERIC) AS published_contract_net_numeric,
SAFE_CAST(amount_gross_decimal AS NUMERIC) AS published_contract_gross_numeric,
currency AS published_contract_currency,
 amount_decimal IS NOT NULL AS has_published_contract_net,
 value_kind, source_file, source_json_pointer
FROM {{ source('procurement_ocds_v1_landing', 'contracts') }}
