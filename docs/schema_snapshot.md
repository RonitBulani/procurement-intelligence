# Snapshot declared schema sources

The schema inventory found one declared OCDS 1.1 profile across 47 saved
API pages, containing ten extension URLs. These include moving `main`,
`master` and `latest` aliases; **the URLs themselves do not pin content**.

This initial acquisition step retains the exact bytes of the candidate
OCDS 1.1.5 core release schema and the ten declared extension *metadata*
files. SHA-256 hashes appear in a local manifest. The core patch version
is a candidate, because package version `1.1` does not say which patch
release the publisher used.

```powershell
python -m scripts.snapshot_ocds_schemas
python -m scripts.snapshot_ocds_schemas --execute
```

The default dry run reports planned requests. Execution saves raw
metadata under `local_sources/schemas/schema-profile-1/` and refuses
overwrites. Nothing is committed to Git or sent to BigQuery.

**This does not yet provide a compiled schema.** Each extension's metadata
must be resolved to its corresponding version-pinned JSON Merge Patch,
dependencies reviewed, and the full patched schema independently tested
before `scripts.prepare_ocds_processes --execute` can be trusted.
Do not point the compilation script at the unpatched core schema.

Reproducibility requires retaining *all* source assets (including patches),
dependency versions and their hashes, not only URL references. Replaying
the same stored raw data is a separate guarantee from re-querying a live API.
