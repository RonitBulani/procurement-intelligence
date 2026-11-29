-- Composite IDs are scoped to OCID.
SELECT ocid, award_id, lot_id
FROM {{ ref('stg_ocds_v1_award_lot_links') }}
GROUP BY ocid, award_id, lot_id
HAVING COUNT(*) > 1
