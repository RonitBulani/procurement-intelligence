# Export the verified patched release schema

Following `REFERENCE_NORMALIZED_MATCH`, export a reproducible and
provenance-linked release schema from the 36 saved OCDS assets.

```powershell
python -m scripts.export_verified_ocds_schema
python -m scripts.export_verified_ocds_schema --execute
```

The dry run revalidates snapshot checksum/closure and reruns the pinned
`ocdsextensionregistry==0.7.0` comparison. It does not write files.
Execute mode additionally saves the full patched schema (including
annotations) and a provenance manifest under
`local_sources/schemas/verified-release-schema-1/`.

The provenance manifest records the exact schema SHA-256, normalized
validation fingerprint, source snapshot manifest and asset fingerprints,
the deterministic dependency-respecting extension order, and reference
implementation version. Existing output directories cannot be
overwritten. No SQLite, BigQuery or Power BI modifications.

**Not yet proven:** historical fidelity to the publisher's exact
version of mutable extension references, real-world release-schema
validation, full historical process completeness, or correctness of
compiled procurement-process objects. The next task is to inspect the
actual `ocdsmerge` interface and compile a controlled fixture before
running against the 455 stored releases.
