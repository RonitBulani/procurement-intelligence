# Offline OCDS extension precedence equivalence check

The conservative candidate builder discovered seven patch conflicts.
Six are title/description annotations. The remaining difference is
`type: "string"` versus `type: ["string"]`: these have equivalent
validation meaning in JSON Schema.

Before changing any conflict policy, compare the *entire* patched release
schema in two valid topological orders, one using smallest-URL-first
selection and one largest-URL-first selection among currently available
extensions:

```powershell
python -m scripts.compare_ocds_schema_precedence
```

The tool rechecks all 36 source asset checksums, applies patches only
in-memory, and reports two exact schema SHA-256 hashes and two normalized
hashes. For the normalized comparison it strips `title`/`description`
annotations and canonicalizes singleton `type` arrays (without changing
other schema data). Any remaining difference blocks progress.

**Important limitations:** A match proves only that these two
dependency-respecting orders have the same normalized schema structure.
It is not a proof for every possible topological ordering and is not an
independent comparison against the reference Open Contracting
`ocdsextensionregistry.ProfileBuilder`. The publisher's precise historic
extension versions are also not established. Keep compilation and
reporting gated on the reference comparison and tests.

No output schema is saved; no network or warehouse/database writes.
