# Safe local generation-selection proposal

Generation `v_d71e324850d12c5de97d2a12` has completed full cloud
readback. The local verification receipt is at
`local_sources/incremental_receipts/pilot-v1` (receipt SHA256:
`ed5fb1c1c02a6417da693944ed9a8d0e8df0fae2e9950690adb8f923adc48ed7`).
This feature proposes a **local-only**, non-binding selection for review.

## Offline commands

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_propose_ocds_generation_selection -v
python -m unittest discover -s tests_python
python -m scripts.propose_ocds_generation_selection --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --receipt-dir local_sources/incremental_receipts/pilot-v1 --output-dir local_sources/incremental_selections/pilot-v1
python -m scripts.propose_ocds_generation_selection --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --receipt-dir local_sources/incremental_receipts/pilot-v1 --output-dir local_sources/incremental_selections/pilot-v1 --execute
```

Expected suite count: **385 tests** (377 previously plus 8 tests).

`--execute` creates only an immutable proposal directory locally. It
neither makes a generation active nor writes to BigQuery, dbt, Power BI,
billing settings or the original reporting datasets.

Future candidates may include `--previous-snapshot` and
`--previous-receipt` to demonstrate exact one-step lineage advancement
from a verified predecessor. The program rejects skipped parent hashes,
duplicate generation selection, declining process counts, and older
verification evidence. Deletions, branching updates, and rollbacks require
separate policy/review; they are not inferred safe from an older receipt.

## Still to build

- Live re-verification of generation state and expiration ahead of a switch
- Durable off-cloud backups, cryptographic integrity/trust anchors and
  restoration procedures for 60-day Sandbox table expiry
- Atomic single-point consumer routing with rollback/permission boundaries
- Scalable full-content readback beyond the 100-row pilot limit
- Recovery journal plus orchestration across source capture, reconciliation,
  staging, cloud uploads and publication with non-atomic failure handling
- Scheduling and alerts after repeated end-to-end tests

Until a consumer switch is explicitly implemented and approved, every
selection proposal is an offline review artifact only.
