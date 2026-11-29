# Source schema profile inventory

The saved Find a Tender release packages declare OCDS `version` and
`extensions` at the package level. Before release merging, inspect those
declarations from **every page of each completed window**, rather than
guessing from one example.

```powershell
python -m scripts.inventory_ocds_schema `
  --input-dir "local_sources\\api_updates\\2026-11-27T00-00-00__2026-11-27T23-59-59" `
  --input-dir "local_sources\\api_updates\\2026-11-27T23-00-00__2026-11-28T01-00-00" `
  --output "local_audits\\ocds-schema-inventory.json"
```

This reads locally retained, SHA-256-verified API pages. It checks that
each window is marked complete and summarizes declared versions,
extension URLs, and schema profiles. It does not fetch remote extension
files or patch schemas. A fingerprint records which saved pages were
inspected for replay. The output path is optional, and overwriting is
refused.

The next milestone is to obtain and pin the corresponding core release
schema and **all required extension definitions**, assemble a patched
schema offline and verify its checksum. Compilation should happen only
after that pinned profile is available.

OCDS Merge documents the use of patched schemas and a local schema path:
https://ocds-merge.readthedocs.io/en/latest/create-merged-releases.html
