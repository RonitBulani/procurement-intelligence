-- Inactive blueprint. This is one row per existing source release_events key.
{{ config(materialized='view') }}
SELECT ocid, release_id, published_at_utc, tags, source_file, source_json_pointer
FROM {{ source('procurement_ocds_v1_landing', 'release_events') }}
