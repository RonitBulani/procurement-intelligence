-- Composite IDs are scoped to OCID.
SELECT ocid, party_id
FROM {{ ref('stg_ocds_v1_parties') }}
GROUP BY ocid, party_id
HAVING COUNT(*) > 1
