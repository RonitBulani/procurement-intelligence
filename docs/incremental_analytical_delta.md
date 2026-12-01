# Prepare an incremental analytical delta

The targeted publisher history capture for `ocds-h6vhtk-07c63d` was
reconciled against the SQLite store on 30 November 2026. This next local
stage reuses the existing pinned-schema OCDS merger and grain-safe analytical
projector. It does **not** write to BigQuery.

With `feature/automated-incremental-pipeline` checked out, run the dry-run:

```powershell
python -m scripts.prepare_ocds_incremental_delta --ocid ocds-h6vhtk-07c63d
```

If that passes, save a new immutable local analytical candidate:

```powershell
python -m scripts.prepare_ocds_incremental_delta --ocid ocds-h6vhtk-07c63d --execute
```

The tool verifies the captured publisher bytes against their checksum,
checks every release identity against the read-only SQLite store, requires
the pinned local schema, compiles the observed releases with the existing
`ocdsmerge` implementation, then projects eight typed entity tables. It
refuses to overwrite an existing output folder and records input and output
hashes. The default schema is
`local_sources/schemas/verified-release-schema-1/release-schema.json`.

The analytical output is a **candidate**, not a direct update to the prior
434-process warehouse sample. Source history may still be incomplete; source
values across tenders, lots, awards and contracts are not additive spend.

Before any cloud write, separately verify the candidate's row grain,
composite keys and lineage, review changed-OCID upsert/delete semantics for
all eight tables, perform isolated staging/reconciliation, then run dbt
checks. The one-time guarded dbt deployment script must not be reused as an
incremental refresh command.
