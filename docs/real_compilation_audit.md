# Read-only audit of observed Find a Tender release compilation

After the synthetic compiler smoke test passes, check the actual saved
release database without exporting any reconstructed data.

Run from the repo root:

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.audit_real_ocds_compilation
```

The command checks the SHA-256 of the verified patched schema and the
pinned ocdsmerge version. It loads existing SQLite release versions
read-only, preserving quarantine of conflicting identities. For each
process, it checks release timestamp ordering, compiles in memory using
two independent merger instances and checks compiled OCID/tag, duplicate
award/contract/party IDs, and repeated-run SHA-256 fingerprints.

The report includes success counts, release-history distribution,
sample errors and source/schema fingerprints. If any process is excluded,
fails compilation, or differs across runs, status is REVIEW_REQUIRED
and the command returns a non-zero exit code.

This is a *smoke audit*, not a complete validation against a publisher-
authoritative historical record. A process with one observed release may
have earlier releases that were outside the collected update windows.
Full source history/backfill, output validation and warehouse integration
remain separate milestones. This command never writes SQLite, compiled
JSON, BigQuery or Power BI data.
