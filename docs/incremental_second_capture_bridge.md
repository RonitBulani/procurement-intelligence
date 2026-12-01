# Second-process targeted capture bridge (local only)

On 2026-12-01, Find a Tender returned **7** verified releases for
`ocds-h6vhtk-0582f9`, versus 1 previously observed release. The six
additional release IDs were `046732-2025`, `046738-2025`,
`046744-2025`, `049278-2025`, `063576-2026`, and
`100310-2026`. The old release `112726-2026` is present.
The immutable targeted batch lives at
`local_sources/targeted_backfill/incremental-second-pilot`, with raw
publisher SHA256
`9350a345ccadf952fcd99baa81d4cb734b5cc7e7014ce0fe4c18c454389dd5d1`.

The targeted backfill format is intentionally not passed directly into
`prepare_ocds_incremental_delta.py`. This new bridge validates the original
single-process batch manifest, source bytes, observed release comparison,
OCID and publisher release versions, then optionally creates an entirely
**new isolated local** folder containing:

- exact `publisher-release-package.json` source bytes;
- `capture-manifest.json` with provenance, SHA256 and reconciliation flags;
- `releases.sqlite` with the matching release versions, structurally
  compatible with the existing SQLite release store.

An absent previously observed release prevents conversion. No actual
source completeness is inferred from seven observed releases.

## Commands

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_bridge_ocds_targeted_backfill -v
python -m unittest discover -s tests_python
python -m scripts.bridge_ocds_targeted_backfill `
  --targeted-batch-dir local_sources/targeted_backfill/incremental-second-pilot `
  --output-dir local_sources/targeted_incremental/second-pilot-0582f9
python -m scripts.bridge_ocds_targeted_backfill `
  --targeted-batch-dir local_sources/targeted_backfill/incremental-second-pilot `
  --output-dir local_sources/targeted_incremental/second-pilot-0582f9 `
  --execute-local-only
```

The six bridge tests are included in the 460-test Python regression suite verified on 1 December 2026.
Expected successful save status:
`OCDS_TARGETED_CAPTURE_BRIDGE_LOCAL_SAVED`. The --execute-local-only mode
does not alter the shared `local_sources/ocds_releases.sqlite`, existing
pilot snapshot, BigQuery, billing, dbt, dashboards or reporting.

The second-process capture has since been prepared and reconciled into the verified `pilot-v2` snapshot. The following command context is retained for reproducibility. The next preparation stage used the existing
`scripts.prepare_ocds_incremental_delta` with both
`--capture-dir local_sources/targeted_incremental/second-pilot-0582f9`
and `--database local_sources/targeted_incremental/second-pilot-0582f9/releases.sqlite`,
and the pinned local schema path. Run its dry-run first; save only into a
new immutable analytical candidate folder after inspecting the result.

A separate cumulative snapshot reconciliation and another cloud
authorization would still be required later. Do not rerun existing
versioned pilot upload or use the backfill as proof of actual payments.
