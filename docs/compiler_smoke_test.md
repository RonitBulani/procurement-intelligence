# Compile smoke-test before touching observed procurement histories

The exported, source-verified patched OCDS schema has a recorded SHA-256
and has passed reference-merge equivalence checks. The compiler is
`ocdsmerge==0.8.0`, whose API documents both local schema paths and
`Merger.create_compiled_release(releases)`.

Run from the repository root:

```powershell
git pull --ff-only
python -m pip install ocdsmerge==0.8.0
python -m unittest discover -s tests_python -v
python -m scripts.smoke_test_ocds_compiler
```

The smoke-test reads only
`local_sources/schemas/verified-release-schema-1/release-schema.json`
and its provenance manifest. It checks the schema content SHA-256, then
compiles three **synthetic** releases with two different merger instances.
Assertions cover scalar updates, id-based award merges, retaining an
unmodified currency, null deletion, compiled metadata, input immutability,
and identical output SHA-256 values. It does not read or modify SQLite,
call the API, or write any data.

A `PASS` does not imply full historical completeness or error-free
real releases. The next separate stage will validate and reconstruct
observed processes in a new, non-overwriting local output directory,
with explicit reporting of failures and data limitations.

Reference:
https://ocds-merge.readthedocs.io/en/latest/create-merged-releases.html
https://standard.open-contracting.org/latest/en/schema/merging/
