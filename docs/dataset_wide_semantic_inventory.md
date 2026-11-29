# Dataset-wide OCDS semantic and financial quality inventory

The consolidated P0+P1 snapshot is immutable. Its existing semantic-review.json
has 36 review entries only for the 45 P0/P1 processes that were targeted for
historical recovery. It is **not** an audit of all 434 processes.

Use this new read-only command after checking out feature/portfolio-readiness:

    git pull --ff-only
    python -m unittest discover -s tests_python -v
    python -m scripts.audit_consolidated_ocds_semantics

The audit reads the six local P0+P1 files, verifies all manifest SHA-256 entries,
checks process and release identities, and inventories quality signals across
**all 434 compiled processes**. It prints JSON, creates no output file, and does
not use a network connection, source SQLite, BigQuery or Power BI.

The signals are not all defects. They include:
- coverage/metadata: missing top-level tender classification, item-level CPV
  availability, and historical changes in buyer identifiers;
- state indicators: active tenders, planning notices, pending awards,
  cancellation notices, and amendments requiring non-additive treatment;
- financial diagnostics: zero/nominal awards and contracts, currency
  disagreement between headline and lot values, unusually high published
  gross-to-net ratios, mixed ratios within the same tender, or published lot
  net totals matching the headline net total;
- cross-section contradictions: active awards associated with cancelled lots.

For the ratio diagnostic, the threshold is **strictly greater than 1.21**.
This is a conservative exploratory threshold for manual review and never a
determination of VAT compliance. The sum of lot values is calculated ONLY to
compare against the headline total, not to produce expenditure.

Expect some high-volume informational signals, especially the already-known
missing top-level classifications. Do NOT interpret
"processes_with_any_inventory_signal" as "processes with confirmed errors".

Historical completeness, paid expenditure, withheld amounts, amendments,
contract extensions and narrative-only awards still require separate
domain-specific analysis. This step only creates a reproducible inventory.

The derived P0+P1 export, its numerical omission ledger, all source captures,
original source database, cloud resources and main branch remain unchanged.
