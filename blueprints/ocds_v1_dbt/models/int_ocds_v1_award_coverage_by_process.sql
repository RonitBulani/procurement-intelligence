-- Count award records by OCID, not signed contracts or expenditure.
{{ config(materialized='view') }}
SELECT
 ocid,
 COUNT(*) AS award_records,
 COUNTIF(award_status = 'active') AS active_award_records,
 COUNTIF(award_status = 'pending') AS pending_award_records,
 COUNTIF(award_status = 'cancelled') AS cancelled_award_records,
 COUNTIF(award_status IS NULL) AS awards_without_reported_status,
 COUNTIF(has_published_award_net) AS awards_with_published_net_amount,
 COUNTIF(NOT has_published_award_net) AS awards_without_published_net_amount,
 COUNTIF(published_award_net_numeric IN (0, 1)) AS awards_with_zero_or_nominal_one_net,
 COUNTIF(published_award_net_text IS NOT NULL AND published_award_net_numeric IS NULL) AS awards_with_numeric_cast_issue
FROM {{ ref('stg_ocds_v1_awards') }}
GROUP BY ocid
