SELECT c.ocid, c.contract_id, c.award_id
FROM {{ ref('stg_ocds_v1_contracts') }} AS c
LEFT JOIN {{ ref('stg_ocds_v1_awards') }} AS a
 ON c.ocid = a.ocid AND c.award_id = a.award_id
WHERE c.award_id IS NOT NULL AND a.award_id IS NULL
