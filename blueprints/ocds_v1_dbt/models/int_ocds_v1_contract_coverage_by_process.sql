-- Count reported contract records, not paid transactions.
{{ config(materialized='view') }}
SELECT
 ocid,
 COUNT(*) AS contract_records,
 COUNTIF(contract_status = 'active') AS active_contract_records,
 COUNTIF(contract_status = 'cancelled') AS cancelled_contract_records,
 COUNTIF(contract_status = 'terminated') AS terminated_contract_records,
 COUNTIF(date_signed_utc IS NOT NULL) AS contracts_with_reported_signature_date,
 COUNTIF(has_reported_amendments) AS contracts_with_reported_amendments,
 COUNTIF(has_published_contract_net) AS contracts_with_published_net_amount,
 COUNTIF(NOT has_published_contract_net) AS contracts_without_published_net_amount,
 COUNTIF(published_contract_net_numeric IN (0, 1)) AS contracts_with_zero_or_nominal_one_net,
 COUNTIF(published_contract_net_text IS NOT NULL AND published_contract_net_numeric IS NULL) AS contracts_with_numeric_cast_issue
FROM {{ ref('stg_ocds_v1_contracts') }}
GROUP BY ocid
