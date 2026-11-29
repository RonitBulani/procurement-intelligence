# Validate observed release export integrity and quality

This script validates the four files created by
`scripts.export_observed_ocds_processes`. It is strictly offline and
read-only and does not need SQLite, a compiled schema or network access.

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.verify_observed_ocds_export
```

The command verifies manifest SHA-256 checksums, canonical serialization,
audit fingerprints, process identifiers, release counts, compiled release
tags and unique party/award/contract IDs. It then reports **observations**
on top-level buyer and classification omissions, contract-to-award
references and single-release histories tagged as updates or cancellations.

`INTEGRITY_PASS_WITH_QUALITY_OBSERVATIONS` means that exported data files
are intact and mutually consistent, not that all source data is complete.
Optional values can be missing in legitimate OCDS data; some mismatches
can be explained by incomplete observed release histories. Do not silently
fill buyer fields, backfill awards, or infer totals from this small sample.

For the 2026-11-27/28 observation windows, the separately inspected
uploaded copy had 434 processes, 455 releases, 416 single-release
histories, 44 single-release update/cancellation histories, 10 missing
top-level buyer fields (with buyer-role parties present), and 8 contracts
with unresolved award references. The local command independently
recalculates these figures.

Historical backfill must use separately selected source windows and
versioned releases; no BigQuery, Power BI or source SQLite mutation is
performed by this validator.
