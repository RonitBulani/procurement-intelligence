{{ config(materialized='view') }}

WITH valid_buyers AS (
    SELECT
        buyer_id,
        buyer_name
    FROM {{ ref('stg_procurement_main') }}
    WHERE buyer_id IS NOT NULL
),

name_counts AS (
    SELECT
        buyer_id,
        buyer_name,
        COUNT(*) AS name_count
    FROM valid_buyers
    GROUP BY buyer_id, buyer_name
),

ranked_names AS (
    SELECT
        buyer_id,
        buyer_name,

        SUM(name_count) OVER (
            PARTITION BY buyer_id
        ) AS process_count,

        COUNTIF(buyer_name IS NOT NULL) OVER (
            PARTITION BY buyer_id
        ) AS known_name_variations,

        ROW_NUMBER() OVER (
            PARTITION BY buyer_id
            ORDER BY
                IF(buyer_name IS NULL, 1, 0),
                name_count DESC,
                buyer_name
        ) AS name_rank

    FROM name_counts
)

SELECT
    buyer_id,
    COALESCE(buyer_name, 'Unknown buyer') AS buyer_display_name,
    process_count,
    known_name_variations

FROM ranked_names
WHERE name_rank = 1
