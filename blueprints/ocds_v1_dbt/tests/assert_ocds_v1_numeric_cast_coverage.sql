-- Fail closed if either published net or gross decimal fails NUMERIC conversion.
SELECT ocid, 'tender' AS record_type
FROM {{ ref('stg_ocds_v1_processes') }}
WHERE (published_tender_net_text IS NOT NULL AND published_tender_net_numeric IS NULL)
 OR (published_tender_gross_text IS NOT NULL AND published_tender_gross_numeric IS NULL)
UNION ALL
SELECT ocid, 'award'
FROM {{ ref('stg_ocds_v1_awards') }}
WHERE (published_award_net_text IS NOT NULL AND published_award_net_numeric IS NULL)
 OR (published_award_gross_text IS NOT NULL AND published_award_gross_numeric IS NULL)
UNION ALL
SELECT ocid, 'contract'
FROM {{ ref('stg_ocds_v1_contracts') }}
WHERE (published_contract_net_text IS NOT NULL AND published_contract_net_numeric IS NULL)
 OR (published_contract_gross_text IS NOT NULL AND published_contract_gross_numeric IS NULL)
UNION ALL
SELECT ocid, 'lot'
FROM {{ ref('stg_ocds_v1_lots') }}
WHERE (published_lot_net_text IS NOT NULL AND published_lot_net_numeric IS NULL)
 OR (published_lot_gross_text IS NOT NULL AND published_lot_gross_numeric IS NULL)
