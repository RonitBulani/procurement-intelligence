# Analytical grain plan for the consolidated UK procurement snapshot

This is a **read-only structural planning step**, not a warehouse upload.
A single procurement process can have many source notice releases, lots,
awards, contracts, parties, and award/supplier relationships. Do not join
one-to-many tables and SUM financial values without grain-aware measures.

Run in the project's virtual environment, on feature/portfolio-readiness:

    git pull --ff-only
    python -m unittest discover -s tests_python -v
    python -m scripts.plan_ocds_analytical_grains

The planning command independently verifies all six immutable snapshot files
against their manifest and checks unique composite identifiers, source release
identity, compiled OCIDs, and contract-to-award foreign keys. It makes no
network request and writes no file.

Proposed entity keys (not yet physically materialized):
- processes: OCID
- release_events: (OCID, release ID)
- lots: (OCID, lot ID)
- awards: (OCID, award ID)
- contracts: (OCID, contract ID)
- parties: (OCID, party ID)
- award_supplier_links: (OCID, award ID, supplier ID)
- award_lot_links: (OCID, award ID, lot ID)

The output reports ENTITY ROW COUNTS, not distinct expenditure transactions.
A pending award and an active contract are different concepts; missing amount
does not imply zero, and a published numeric zero may be a source placeholder
or a withheld value. Tender estimates, lot estimates, award values, signed
contract values, modification values and actual paid expenditure must remain
separate.

Expected structural counts for the 2026-11-29 immutable P0+P1 snapshot:
- 434 processes, 554 source releases
- 532 lots, 439 awards, 238 contracts, 1,137 parties
- 651 award/supplier links and 413 award/lot links
- 91 pending AWARD ROWS, relating to 49 processes in the semantic inventory
- published numeric amounts: 114 tenders, 106 awards, 211 contracts

Values are not summed or inferred, and exact source currency is retained.
The eventual warehouse will need explicit per-field source provenance and
business-safe amount semantics as well as a separate Data Quality layer.
Wait for user-side output and independent review before building an immutable
typed staging candidate. The source SQLite, saved export, BigQuery, Power BI
and main branch remain untouched.
