-- Inactive blueprint. This is one row per existing source parties key.
{{ config(materialized='view') }}
SELECT ocid, party_id, name AS party_name, roles, source_file, source_json_pointer
FROM {{ source('procurement_ocds_v1_landing', 'parties') }}
