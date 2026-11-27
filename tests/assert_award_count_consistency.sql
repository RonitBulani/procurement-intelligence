SELECT
    ocid,
    award_rows,
    has_award_record
FROM {{ ref('int_procurement_award_counts') }}
WHERE
    award_rows IS NULL
    OR award_rows < 0
    OR has_award_record IS NULL
    OR (award_rows = 0 AND has_award_record = TRUE)
    OR (award_rows > 0 AND has_award_record = FALSE)
