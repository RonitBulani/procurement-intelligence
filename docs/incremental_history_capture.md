# Verify a changed process against its published history

For the first real incremental change, the collector stored release
`112830-2026` for `ocds-h6vhtk-07c63d`. The process-specific API endpoint
also reported one release when checked manually. Before warehouse promotion,
the source response should be preserved with a checksum and verified against
the version stored in SQLite.

The read-only preview is:

```powershell
python -m scripts.capture_ocds_incremental_history --ocid ocds-h6vhtk-07c63d
```

The explicit local capture is:

```powershell
python -m scripts.capture_ocds_incremental_history --ocid ocds-h6vhtk-07c63d --execute
```

This creates the *new* directory
`local_sources/targeted_incremental/ocds-h6vhtk-07c63d/` with the exact
publisher response and a manifest recording its SHA-256, release count and
identity reconciliation. It refuses to overwrite a previous snapshot. A
different payload or missing/revised release identity stops the workflow for
review, rather than silently treating it as complete. Rerunning a capture
requires a different destination; source snapshots remain immutable.

This command only reads the local SQLite store and the publisher endpoint. It
does not insert earlier releases, compile the process, update BigQuery, run
warehouse dbt models, or refresh Power BI. The one-release result is an
observed source response, not proof of full historical coverage. A subsequent
transformation stage must use the pinned OCDS schema and must only publish
after a separately verified incremental warehouse change plan.
