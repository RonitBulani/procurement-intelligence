# Auditing schema dependencies before OCDS compilation

The first schema snapshot includes the core schema and ten declared extension
metadata documents. Its UK extension lists nine runtime dependencies, of
which two already appear in the top-level metadata. That leaves seven
additional metadata definitions to resolve; dependencies can be recursive.

The snapshot also declares schema patch filenames. The pagination extension
only patches package schemas, whereas the others list a release schema patch.
**Extension metadata is not the patch itself.**

Run a checksum-verified, offline dependency inventory:

```powershell
python -m scripts.plan_ocds_schema_assets `
  --snapshot-dir "local_sources\\schemas\\schema-profile-1" `
  --output "local_audits\\ocds-schema-dependency-plan.json"
```

The output lists the seven missing *direct* metadata URLs, candidate patch
URLs for the already captured extensions, and the package-versus-release
schema distinction. No network requests, BigQuery writes, or compilation.

Do not merge using an unpatched core schema. The follow-up implementation
must download all transitive dependencies and their patch files to a
new immutable snapshot, verify hashes, and pin versions before compiling.
A core version 1.1.5 schema was selected as a candidate; the publisher
only declares major/minor OCDS version 1.1, not a specific patch version.
