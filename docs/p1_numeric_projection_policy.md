# Explicit numeric representation policy for the P1 analytical projection

The real Cambridgeshire pilot has two source numeric occurrences of 1e9999
under tender.lotDetails.maximumLotsBidPerSupplier. This valid JSON numeric
literal overflows Python's standard float representation to Infinity.

Raw captured responses and their SHA-256 hashes are never edited. In a
separate, in-memory analytical projection ONLY, the exact source sentinel
1e9999 at this exact optional field is omitted. Every omission is recorded
with release ID, source JSON pointer, exact decimal number, and action.
No numerical limit is inferred; the original source stays available.
This is not an authoritative rewriting of a publisher release.

All other numeric overflow values and fields fail closed. The audit
recompiles the projected history twice and checks strict JSON serialization
(allow_nan=False), while retaining the original unsafe compilation result
and its hash separately. Audit reports include analytical_projection_omissions,
analytical_compiled_sha256 and analytical_compiled_strict_json_safe.

The projection is not persisted. Future P1 consolidation must explicitly
carry forward both original raw-source provenance and the omission ledger.
Nothing modifies source SQLite, the existing P0 export, BigQuery or Power BI.

Commands from the repository root:

    git pull --ff-only
    python -m unittest discover -s tests_python -v
    python -m scripts.audit_targeted_ocds_backfill --batch-dir local_sources/targeted_backfill/p1-start-000-count-001
