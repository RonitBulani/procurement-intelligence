SELECT link.ocid, link.award_id, link.supplier_id
FROM {{ ref('stg_ocds_v1_award_supplier_links') }} AS link
LEFT JOIN {{ ref('stg_ocds_v1_awards') }} AS a
 ON link.ocid = a.ocid AND link.award_id = a.award_id
LEFT JOIN {{ ref('stg_ocds_v1_parties') }} AS p
 ON link.ocid = p.ocid AND link.supplier_id = p.party_id
WHERE a.award_id IS NULL OR p.party_id IS NULL
