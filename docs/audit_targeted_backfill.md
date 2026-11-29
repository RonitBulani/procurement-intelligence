# Audit targeted historical backfill before any import

The first pilot for \`ocds-h6vhtk-0582f9\` returned 7 releases, including
6 earlier releases not present in the 2026-11-27 update-window SQLite
snapshot. The original release identity and canonical payload were
unchanged. The new package contains earlier award \`id: "1"\`, referenced
by the late-November contract amendment.

The new audit is **entirely offline and read-only**. From the repository
root, run:

~~~powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.audit_targeted_ocds_backfill
~~~

The audit verifies:
- All original export files and the saved backfill plan.
- The captured target package SHA-256 against its batch manifest.
- Presence and unchanged payload of all previously observed release IDs.
- Release chronological order by UTC instant (the API returns newest first).
- Baseline compilation reproduces the saved compiled process.
- Recompilation of the returned history twice, independently, with
  \`ocdsmerge==0.8.0\` and the verified offline schema.
- Before/after missing-buyer, unresolved-award-reference and
  missing-classification flags, without imputing values.
- Buyer and tender ID changes across releases (important dimensions
  of history that are not new OCIDs).

The audit never modifies stored SQLite, publisher responses, original
observed exports, BigQuery, or Power BI. Earlier releases are **candidates**
for controlled import only after this gate passes. A targeted API snapshot
cannot by itself prove that every historical release was published or
retrieved.

For later batches, supply their directory with \`--batch-dir\`.
