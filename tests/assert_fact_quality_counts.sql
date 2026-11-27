SELECT
    ocid,
    award_rows,
    missing_amount_rows,
    missing_date_rows
FROM {{ ref('fact_procurement') }}
WHERE
    award_rows IS NULL
    OR missing_amount_rows IS NULL
    OR missing_date_rows IS NULL
    OR award_rows < 0
    OR missing_amount_rows < 0
    OR missing_date_rows < 0
    OR missing_amount_rows > award_rows
    OR missing_date_rows > award_rows
