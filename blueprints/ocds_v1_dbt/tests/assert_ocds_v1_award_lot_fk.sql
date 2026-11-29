SELECT link.ocid, link.award_id, link.lot_id
FROM {{ ref('stg_ocds_v1_award_lot_links') }} AS link
LEFT JOIN {{ ref('stg_ocds_v1_awards') }} AS a
 ON link.ocid = a.ocid AND link.award_id = a.award_id
LEFT JOIN {{ ref('stg_ocds_v1_lots') }} AS l
 ON link.ocid = l.ocid AND link.lot_id = l.lot_id
WHERE a.award_id IS NULL OR l.lot_id IS NULL
