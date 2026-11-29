# Validate the complete offline schema snapshot

After `scripts.snapshot_full_ocds_schema --execute` saves the recursive
extension metadata and schema patches, validate all saved assets locally:

```powershell
python -m scripts.verify_ocds_schema_snapshot `
  --snapshot-dir "local_sources\\schemas\\schema-profile-2"
```

The script verifies each retained file's SHA-256 hash and byte length,
confirms that runtime dependencies are represented by extension metadata,
and verifies that every declared release/package patch is present.
It refuses missing, changed or unexpected patch inputs, and never
downloads files or modifies the snapshot.

`status: PASS` means **snapshot integrity and dependency closure**,
not successful schema patch combination, schema validation or merged
procurement-process correctness. The next development step is to
construct a patched release schema with tested patch precedence and
merging rules, then validate compiled outputs with pinned dependencies.
