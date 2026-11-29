# Correction: schema annotations versus actual field names

The earlier precedence comparison removed all keys named `title` or
`description`, including those inside `properties` and `definitions`.
That could conceal changes to real data fields. The corrected normalizer
preserves map entries under `properties`, `definitions`,
`patternProperties`, and `$defs` while ignoring `title`/`description`
only as schema annotations.

Rerun `python -m scripts.compare_ocds_schema_precedence` after updating
the feature branch. Treat the previous normalized fingerprint as superseded;
do not advance to compilation until the corrected comparison passes.

The comparison still tests only two topological orders and is not an
independent official ProfileBuilder comparison.
