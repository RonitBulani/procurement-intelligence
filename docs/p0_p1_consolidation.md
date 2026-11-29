# P0+P1 observed OCDS history consolidation

This is an offline, non-destructive analytical snapshot built only from the
verified original 2026-11-27/28 export, immutable P0-consolidated-1 snapshot,
verified backfill plan, pinned OCDS schema, and every saved P1 raw package.

From repository root, with the existing .venv enabled:

    git pull --ff-only
    python -m unittest discover -s tests_python -v
    python -m scripts.consolidate_p0_p1_ocds_backfill

The last command is DRY-RUN ONLY. Do not execute until the dry-run output
has been independently checked. The execution command, when approved, is:

    python -m scripts.consolidate_p0_p1_ocds_backfill --execute

It refuses to overwrite any existing output. The default output location
is local_sources/reconstructed/p0-p1-consolidated-1.

What it verifies:

- Every P1 selection index 0 through 26 belongs to exactly one saved batch.
- Original export, saved P0, plan, verified schema and compiler match hashes.
- All source release identifiers and payload hashes are preserved.
- No P0, P2 or P3 compiled process is changed by incorporating P1.
- Every P1 batch passes the independent offline targeted-history audit.
- Recompilation matches audited P1 derived SHA-256 values.
- No source-capture conflicts, duplicate release identities, or new
  missing buyer / orphan award references are allowed.
- Both derived prepared and compiled exports are strict JSON.
- Known float overflow sentinel 1e9999 in one optional lot-limit field is
  omitted ONLY in the derived analytical P1 release. Original raw bytes and
  both exact source-location ledger entries remain available.
- New immutable output contains prepared-processes.json,
  compiled-processes.json, process-provenance.json, semantic-review.json,
  consolidation-audit.json and checksum manifest.json.

Expected known totals if all local evidence is as reviewed:
- 434 distinct procurement processes.
- 491 releases retained from the immutable P0 snapshot.
- 27 P1 processes audited, 63 new historical P1 releases.
- 554 total unique (OCID, release_id) versions in the combined export.
- One P1 process with no earlier releases returned by the API.
- Two approved and documented source numeric omissions in the derived copy.

These are expectations, NOT hardcoded target values: the tool computes and
reconciles them independently, failing on inconsistency.

Financial and semantic limitations:

The compiled snapshot is NOT a spend ledger. It must not sum versions of the
same procurement, planning estimates, award updates, framework maxima,
exercisable extensions or modified lifetime values as expenditure.

Curated real-world cases for later semantic rule testing include:
- City of Liverpool College: narrative says direct award, structured award absent.
- NHS West and North London: £13,627,363.33 narrative pre-modification amount,
  £2,400,942.18 increase, £16,028,305.51 structured lifetime amount; published
  17.25% percentage needs checking against the underlying numbers.
- Cardiff and Vale College: lot and tender totals overlap, and some published
  gross/net ratios imply 25% rather than an assumed uniform VAT rate.
- Walsall highways: £400m is provisional total-possible-term tender estimate,
  not committed spend; £1.8bn describes asset replacement value.
- Zero/nominal/withheld award values, pending awards, cancelled contracts,
  superseded notices and other arithmetic and date conflicts.

The original SQLite, original export, all P0/P1 raw snapshots, BigQuery,
Power BI and the main branch are untouched. No API requests are made.
