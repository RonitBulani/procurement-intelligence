# OCDS process reconstruction and reproducibility

## Why use the OCDS reference merger?

The Open Contracting Data Standard specifies non-trivial merging rules for
objects, arrays keyed by ID, deletions represented by null, and fields that
must be discarded during merging. Selecting the newest release or naively
combining dictionaries would not produce a trustworthy compiled process.
This project uses Open Contracting Partnership's `ocdsmerge==0.8.0`
reference implementation, with a **local release schema**, for the final
compilation step. See:
- https://standard.open-contracting.org/latest/en/schema/merging/
- https://ocds-merge.readthedocs.io/en/latest/create-merged-releases.html

## Offline deterministic preparation

From the repository root:

```powershell
python -m scripts.prepare_ocds_processes `
  --database "local_sources\\ocds_releases.sqlite"
```

This dry run opens SQLite read-only and reports how many observed OCIDs
can be reconstructed and how many must be quarantined because the same
`(ocid, release_id)` has multiple different stored payloads.

Release histories are sorted by release date then ID. OCIDs are sorted.
The SHA-256 digest of the canonical prepared JSON is deterministic when the
input SQLite records are unchanged. No timestamps or filesystem paths enter
that digest. Overlapping windows don't duplicate identical release versions.

**Important:** A completed API *update window* does not imply that all earlier
releases for every OCID have been collected. Compiled results are a view of
**observed history**, not necessarily the full contracting-process lifetime.
The next stage should backfill affected OCIDs before enabling reporting.

## Schema-aware compilation

For explicit compilation, acquire and retain the exact OCDS 1.1 release
schema plus the publisher's applicable extensions and schema patching.
For now `--schema` accepts a local schema JSON file. Do not assume the
unpatched core schema fully covers extension fields.

Install the pinned reference merger:

```powershell
python -m pip install ocdsmerge==0.8.0
```

Then run:

```powershell
python -m scripts.prepare_ocds_processes `
  --database "local_sources\\ocds_releases.sqlite" `
  --schema "local_sources\\schemas\\release-schema.json" `
  --output-dir "local_sources\\compiled_2026-11-29" `
  --execute
```

The script refuses to overwrite an existing output folder and records
both the schema SHA-256 and the compiled output SHA-256. It exports
`prepared-processes.json`, `compiled-processes.json`,
`quarantined-conflicts.json` and `manifest.json`.

**Do not run compilation yet without obtaining and verifying the exact
schema and extensions.** The dry run is independently useful, fully
offline, and requires no additional Python packages.

Reproducibility also depends on the original file checksums,
Python/dependency versions, fixed source inputs, and successful tests.
The data collector's live API content can change between runs; the
verified raw pages and their hashes are the immutable local replay input.
