-- Inactive blueprint. This is one row per existing source award_supplier_links key.
{{ config(materialized='view') }}
SELECT ocid, award_id, supplier_id, source_file, source_json_pointer
FROM {{ source('procurement_ocds_v1_landing', 'award_supplier_links') }}
