# Candidate release-schema patch build

This is a **conservative offline engineering check** of the immutable
schema-profile-2 snapshot. The builder verifies all source-file checksums,
orders extensions with runtime dependencies first, applies JSON Merge Patch
rules, and refuses incompatible leaf edits from unrelated extensions.

Run from the repository root:

```powershell
python -m scripts.build_candidate_ocds_schema
```

The default dry run calculates a candidate schema fingerprint without
writing files. If it reports `CANDIDATE_BUILT`, optionally save it to a
new, non-overwritten directory:

```powershell
python -m scripts.build_candidate_ocds_schema --execute
```

If it reports `BLOCKED_CONFLICTS`, **do not override the conflicts
automatically**. We must compare the conflict paths with the official
Open Contracting ProfileBuilder output and establish the intended precedence.

This is not yet a publisher-certified schema. The recorded source metadata
includes mutable extension aliases. The patch order is deterministic but
a standards-based reference comparison and actual OCDS compilation tests
are still required. Package schema patches are not applied to releases.
No BigQuery, SQLite or Power BI changes occur.

Reference: https://ocdsextensionregistry.readthedocs.io/en/latest/api/profile_builder.html
