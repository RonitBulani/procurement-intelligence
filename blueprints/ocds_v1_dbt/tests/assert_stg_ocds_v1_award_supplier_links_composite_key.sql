-- Composite IDs are scoped to OCID.
SELECT ocid, award_id, supplier_id
FROM {{ ref('stg_ocds_v1_award_supplier_links') }}
GROUP BY ocid, award_id, supplier_id
HAVING COUNT(*) > 1
