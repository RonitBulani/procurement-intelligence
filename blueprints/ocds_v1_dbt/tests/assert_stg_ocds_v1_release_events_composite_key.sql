-- Composite IDs are scoped to OCID.
SELECT ocid, release_id
FROM {{ ref('stg_ocds_v1_release_events') }}
GROUP BY ocid, release_id
HAVING COUNT(*) > 1
