-- Composite IDs are scoped to OCID.
SELECT ocid, lot_id
FROM {{ ref('stg_ocds_v1_lots') }}
GROUP BY ocid, lot_id
HAVING COUNT(*) > 1
