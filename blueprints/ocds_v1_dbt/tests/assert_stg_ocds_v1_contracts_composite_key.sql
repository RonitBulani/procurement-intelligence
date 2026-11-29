-- Composite IDs are scoped to OCID.
SELECT ocid, contract_id
FROM {{ ref('stg_ocds_v1_contracts') }}
GROUP BY ocid, contract_id
HAVING COUNT(*) > 1
