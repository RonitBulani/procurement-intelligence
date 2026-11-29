-- Composite IDs are scoped to OCID.
SELECT ocid, award_id
FROM {{ ref('stg_ocds_v1_awards') }}
GROUP BY ocid, award_id
HAVING COUNT(*) > 1
