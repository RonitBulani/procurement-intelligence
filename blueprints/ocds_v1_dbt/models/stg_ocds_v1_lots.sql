-- Inactive blueprint. This is one row per existing source lots key.
{{ config(materialized='view') }}
SELECT ocid, lot_id, title AS lot_title, status AS lot_status,
 amount_decimal AS published_lot_net_text,
amount_gross_decimal AS published_lot_gross_text,
SAFE_CAST(amount_decimal AS NUMERIC) AS published_lot_net_numeric,
SAFE_CAST(amount_gross_decimal AS NUMERIC) AS published_lot_gross_numeric,
currency AS published_lot_currency,
 value_kind, source_file, source_json_pointer
FROM {{ source('procurement_ocds_v1_landing', 'lots') }}
