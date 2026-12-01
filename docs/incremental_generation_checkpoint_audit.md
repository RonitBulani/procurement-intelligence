# Local generation lifecycle checkpoint audit

The immutable pilot-v1 snapshot, point-in-time BigQuery full-content
verification receipt, and locally saved publication-selection proposal have
been validated individually. The checkpoint auditor checks their joint
identity, generation hash, stage evidence, and target scope without
performing any BigQuery query or write.

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_audit_ocds_generation_checkpoints -v
python -m unittest discover -s tests_python
python -m scripts.audit_ocds_generation_checkpoints `
  --snapshot-dir local_sources/incremental_snapshots/pilot-v1 `
  --receipt-dir local_sources/incremental_receipts/pilot-v1 `
  --proposal-dir local_sources/incremental_selections/pilot-v1
```

Expected suite total: **391 tests** (385 prior + 6 checkpoint tests).
Expected audit status: `OCDS_GENERATION_LOCAL_CHECKPOINT_AUDIT`
with all three local checkpoints `VALIDATED`.

Missing receipts or proposals are reported as incomplete; mismatched
lineage, unexpectedly claimed publication or invalid evidence fail closed.
No automatic resubmission of BigQuery batch jobs occurs. The audit cannot
attest that historical tables still exist; a **fresh bounded cloud readback**
is required before any actual publication. The audit is not a full
recovery executor or a recurring scheduler.

Next development priorities: journal every attempted cloud load with
recoverable job IDs, distinguish `NOT_STARTED`, `STARTED_UNCERTAIN`,
`METADATA_VERIFIED`, `CONTENT_VERIFIED`, `RECEIPT_SAVED`,
`PROPOSAL_SAVED` and `PUBLICATION_NOT_AUTHORIZED`; offer
read-only recovery inspection before any retry; implement scalable
verification beyond 100 rows and archival/retention strategy before
unattended runs.
