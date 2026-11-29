-- Observed pilot processes only. Do not multiply 1:many award and contract rows.
{{ config(materialized='view') }}
SELECT
 p.ocid,
 p.buyer_id,
 p.buyer_name,
 p.tender_id,
 p.tender_title,
 p.tender_status,
 p.procurement_method,
 p.main_procurement_category,
 p.source_release_versions,
 p.first_available_release_at_utc,
 p.last_available_release_at_utc,
 p.published_tender_currency,
 p.has_published_tender_net,
 p.published_tender_net_text,
 p.published_tender_gross_text,
 p.source_file,
 p.source_json_pointer,
 COALESCE(a.award_records, 0) AS award_records,
 COALESCE(a.active_award_records, 0) AS active_award_records,
 COALESCE(a.pending_award_records, 0) AS pending_award_records,
 COALESCE(a.awards_with_published_net_amount, 0) AS awards_with_published_net_amount,
 COALESCE(c.contract_records, 0) AS contract_records,
 COALESCE(c.active_contract_records, 0) AS active_contract_records,
 COALESCE(c.contracts_with_reported_signature_date, 0) AS contracts_with_reported_signature_date,
 COALESCE(c.contracts_with_published_net_amount, 0) AS contracts_with_published_net_amount,
 COALESCE(c.contracts_with_reported_amendments, 0) AS contracts_with_reported_amendments
FROM {{ ref('stg_ocds_v1_processes') }} AS p
LEFT JOIN {{ ref('int_ocds_v1_award_coverage_by_process') }} AS a USING (ocid)
LEFT JOIN {{ ref('int_ocds_v1_contract_coverage_by_process') }} AS c USING (ocid)
