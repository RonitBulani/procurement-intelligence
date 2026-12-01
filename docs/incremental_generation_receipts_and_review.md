# Versioned generation verification receipt and publication eligibility

The pilot snapshot `pilot-v1` passed live BigQuery exact readback on
2026-12-01: `VERSIONED_GENERATION_FULL_CONTENT_VERIFIED`, 4 matching rows
across 8 generation-specific tables. Cloud readback job:
`c5063183-42d1-4609-bb3e-fe90964aca90`.

The new receipt command **repeats** the bounded read-only cloud comparison
rather than trusting copied terminal output, then writes a new immutable
local folder containing `receipt.json`. Its fields include generation ID,
snapshot SHA256, parent manifest, all eight table destinations/counts,
the fresh BigQuery query job ID, point-in-time verification timestamp and
per-table full-content matches.

## Commands

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_record_ocds_versioned_generation -v
python -m unittest tests_python.test_review_ocds_generation_publication -v
python -m unittest discover -s tests_python
python -m scripts.record_ocds_versioned_generation --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --output-dir local_sources/incremental_receipts/pilot-v1
python -m scripts.record_ocds_versioned_generation --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --output-dir local_sources/incremental_receipts/pilot-v1 --execute
python -m scripts.review_ocds_generation_publication --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --receipt-dir local_sources/incremental_receipts/pilot-v1
```

Full expected test count: **377** (369 + 6 receipt + 2 review).
The receipt command --execute performs **one bounded read-only BigQuery query**
and writes ONLY local files. Never repeat it to an existing output path.
The review command is fully offline. No command changes cloud data, models,
billing, reporting consumers or live publication pointers.

The receipt is **historical evidence, not a cryptographic signature or a
guarantee that expiring BigQuery tables still exist**. Local files can be
changed by their owners; integrity requires separately trusted backups and
access controls. The eligibility review does not make the snapshot live;
publication requires design and approval for consumer switching, atomicity,
rollback and retention. Current full-content readback supports only
snapshots of <=100 rows. Larger generations must receive a scalable
verification strategy before production use.
