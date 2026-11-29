# P0 targeted-history consolidation — immutable offline candidate

After all 18 P0 procurement histories pass their individual targeted
reconciliation audits, run one **cross-batch** validation and build a new,
versioned local candidate snapshot. The process is offline: no API requests,
no SQLite modifications, and no BigQuery/dbt/Power BI writes.

## Commands (PowerShell, repository root)

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.consolidate_p0_ocds_backfill
```

The default is a read-only dry run. It requires full P0 index coverage across
these existing directories under `local_sources/targeted_backfill`:

- `p0-start-000-count-001`
- `p0-start-001-count-003`
- `p0-start-004-count-003`
- `p0-start-007-count-003`
- `p0-start-010-count-003`
- `p0-start-013-count-003`
- `p0-start-016-count-002`

The script discovers P0 batches rather than assuming their count. It rejects
missing indices, overlaps, wrong manifest/source fingerprints, corrupted raw
responses, conflicting `(ocid, release.id)` payload versions, or inconsistent
compiler output. Every batch is independently re-audited against the **original
immutable observed export**; the newly recovered history for each P0 is then
recompiled again and must match its individual batch audit fingerprint.

If the dry run reports `P0_CONSOLIDATION_VALIDATED`, inspect the returned
recovery and quality metrics. To publish a new local output directory:

```powershell
python -m scripts.consolidate_p0_ocds_backfill --execute
```

Default: `local_sources/reconstructed/p0-consolidated-1/`. The tool refuses
to replace any existing output and stages all files before publishing:

- `prepared-processes.json`: original 434 OCIDs with verified P0 histories
  substituted, each release preserved as published and chronologically sorted.
- `compiled-processes.json`: new compilations for P0 and unchanged original
  compilations for the other OCIDs.
- `process-provenance.json`: individual original/reconstructed hashes, new
  release IDs, source batch, quality differences, and **review-only** indicators
  for cancellation, duplication or notice supersession.
- `consolidation-audit.json`: aggregate before/after quality and batch inventory.
- `manifest.json`: hashes of every output file, source export linkage,
  backfill plan linkage and seven source batch checksums.

For this observed window, the planned expected counts are 434 OCIDs, 455
original releases and 36 recovered releases (491 releases in the candidate).
These are **checks to compare against actual output**, not hardcoded values.

## Interpretation limits

This is a versioned **observed-history candidate**, not a claim that all
historical publisher notices were captured. A P0 flag being fixed does not
make cancelled tenders, amended contracts or superseded awards into active
paid expenditure. In particular, the Network Rail process
`ocds-h6vhtk-07ba5c` explicitly cites replacement UK5/UK6 notices outside
the retrieved process package; those external relationships require review
before constructing a financial measure. The script makes no expenditure
aggregations and does not override the publisher's source records.

Do not begin P1 imports or BigQuery integration on the strength of P0
consolidation alone. Independently validate the new snapshot, then determine
how best to collect remaining histories.
