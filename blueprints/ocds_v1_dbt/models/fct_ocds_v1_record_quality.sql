-- Selected pilot coverage signals, NOT full source-history semantic validation.
{{ config(materialized='view') }}
SELECT
 p.ocid,
 p.tender_status,
 p.buyer_id IS NULL AS is_latest_compiled_buyer_missing,
 p.top_level_classification_id IS NULL AS is_top_level_classification_missing,
 p.source_release_versions = 1 AS only_one_available_release,
 COALESCE(a.award_records, 0) AS award_records,
 COALESCE(a.pending_award_records, 0) AS pending_award_records,
 COALESCE(a.awards_without_published_net_amount, 0) AS awards_without_published_net_amount,
 COALESCE(a.awards_with_zero_or_nominal_one_net, 0) AS awards_with_zero_or_nominal_one_net,
 COALESCE(a.awards_with_numeric_cast_issue, 0) AS awards_with_numeric_cast_issue,
 COALESCE(c.contract_records, 0) AS contract_records,
 COALESCE(c.contracts_without_published_net_amount, 0) AS contracts_without_published_net_amount,
 COALESCE(c.contracts_with_zero_or_nominal_one_net, 0) AS contracts_with_zero_or_nominal_one_net,
 COALESCE(c.contracts_with_numeric_cast_issue, 0) AS contracts_with_numeric_cast_issue,
 COALESCE(c.contracts_with_reported_amendments, 0) AS contracts_with_reported_amendments,
 p.source_file,
 p.source_json_pointer
FROM {{ ref('stg_ocds_v1_processes') }} AS p
LEFT JOIN {{ ref('int_ocds_v1_award_coverage_by_process') }} AS a USING (ocid)
LEFT JOIN {{ ref('int_ocds_v1_contract_coverage_by_process') }} AS c USING (ocid)
