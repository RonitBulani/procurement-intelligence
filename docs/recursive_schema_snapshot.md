# Recursive, checksummed OCDS schema asset snapshot

The first source schema snapshot captured the candidate core 1.1.5 release
schema and ten declared extension metadata files. Seven direct dependencies
were missing. Dependencies can be recursive, and the declared extension
schema patches were not yet captured.

This command creates an **independent, self-contained local snapshot**:

```powershell
python -m scripts.snapshot_full_ocds_schema
python -m scripts.snapshot_full_ocds_schema --execute
```

Default is dry run. Execute mode verifies the original snapshot's hashes,
fetches only missing runtime dependency metadata, traverses further
dependencies until exhausted, and downloads each declared JSON schema
patch. It retains bytes and hashes of the core schema, metadata and
patches under `local_sources/schemas/schema-profile-2/`.

The new manifest is deterministic given unchanged source bytes. Failing
or malformed downloads prevent creation of the output directory. It
refuses overwrite. Test-only dependencies are deliberately excluded,
since they are not declared runtime dependencies. No SQLite/BigQuery
writes or Power BI modifications.

**Note:** Downloaded URL aliases include `main`, `master` and
`latest`. The snapshot stores their exact bytes, but the aliases
themselves are mutable. No claim is made that the publisher's historical
2026 schema exactly matches a snapshot fetched now. The package only
declared OCDS 1.1, whereas the core 1.1.5 patch release is a candidate.

This is not a patched schema. The next step is to use the reference
profile builder to apply release-schema patches in dependency order,
validate merged release semantics, and pin library versions. Package
pagination patches must not be confused with release schema patches.

Reference: https://ocdsextensionregistry.readthedocs.io/en/latest/api/profile_builder.html
