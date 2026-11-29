# Diagnose schema conflicts

The candidate patch builder correctly blocked seven differing leaf values
in the real Find a Tender extension snapshot. Six involve the location
extension versus the EU profile; one involves the rationale classifications
extension versus the UK extension.

Run the diagnostic offline:

```powershell
python -m scripts.diagnose_ocds_schema_conflicts
```

It verifies the saved schema snapshot and reports both source values
for each conflict. `title` and `description` differences are labelled
*documentation-only*; type and other schema-field changes are labelled
*schema-semantic-change*. This classification does **not** imply that
one extension is right or that metadata differences may be silently ignored.

Do not run `build_candidate_ocds_schema --execute` while blocked.
Compare actual patches with Open Contracting's reference profile builder
and establish intended precedence. Only then prepare a validated local
release schema, pin compiler dependencies and compile observed histories.

Reference: https://ocdsextensionregistry.readthedocs.io/en/latest/api/profile_builder.html
