# Incremental OCDS pilot: verified two-generation walkthrough

This is a controlled, local-first update demonstration alongside the original
2025 procurement analytics and the separate 434-process OCDS reporting pilot.
It is **not** the source of the existing Power BI report, an unattended service
or a statement about UK-wide procurement totals.

## Demonstrated path

1. Inspect the priority backfill observations and identify an unseen process.
2. Capture available publisher release history from Find a Tender into an
   immutable local folder. For `ocds-h6vhtk-0582f9`, the publisher returned
   seven releases, six not seen in our earlier single-release observation.
3. Verify the capture and bridge it to an isolated SQLite release store.
4. Compile its release history against the pinned schema and project eight
   analytical tables; check identities, grain and references.
5. Reconcile with `pilot-v1` into immutable cumulative `pilot-v2`.
6. Plan, provision, then load a *new* isolated BigQuery generation after
   separate scoped authorizations. Its eight jobs use WRITE_EMPTY/CREATE_NEVER
   and an immutable local event journal.
7. Check exact cloud content, save a point-in-time verification receipt and
   generate a **non-binding** offline selection proposal.
8. Preserve evidence in a checksum-verified local backup, restore into an
   isolated directory and validate restored lineage. Test failed-job states
   using mocks only.

```text
Find a Tender release packages
    -> raw capture + provenance
    -> isolated SQLite + verified analytical candidate
    -> immutable cumulative snapshot (pilot-v1 -> pilot-v2)
    -> separate approval -> eight versioned BigQuery tables
    -> journal -> exact-content readback -> local receipt
    -> offline selection proposal (NOT a live switch)
    -> checksum backup -> isolated restore -> offline audit
```

## Verified evidence (1 December 2026)

| Checkpoint | pilot-v1 | pilot-v2 |
| --- | --- | --- |
| Process count | 1 | 2 |
| Release events | 1 | 8 |
| Total analytical rows | 4 | 22 |
| Snapshot SHA-256 | `d71e324850d12c5de97d2a127714deabe8284566a9f3a2d92627b73363b1f32e` | `eaffef65ab7041306c37a238b0d8886cf3038ade116ab94f4112e72851ba9af4` |
| Generation suffix | `v_d71e324850d12c5de97d2a12` | `v_eaffef65ab7041306c37a238` |

The full `pilot-v2` generation contains 2 processes, 8 release events,
2 lots, 1 award, 1 contract, 6 parties, 1 award-supplier link and 1 award-lot
link. All 22 rows matched the local snapshot in BigQuery content readback.
The eight load jobs produced 24 journal events, with all eight states
`METADATA_VERIFIED` and no manual review required.

The `pilot-v2` readback receipt SHA-256 is
`bb95e582560e499ed81744c3ba17bc94cae82a3f015b058ae7f9d7d3d5d57fa0`.
The offline proposal SHA-256 is
`b5048e78d958dd15b1f111b5c157a20cba405fe50d2b881082b7c0bc3b6e5dc2`.
Both are evidence of the historical check, not proof of continuous cloud
availability. The restored local evidence passed all three snapshot/receipt/
proposal checkpoints.

The separate backup contains 65 files (372,073 payload bytes), with manifest
SHA-256 `9cc315f6dc98bb3d83442461ba9c79edddee629f0c40abe35f66ac925ff29dd9`.
Its isolated restore passed checksum and semantic validation. Backups left
on the same physical drive still need copying to independent storage.

The local Python regression suite passed **460 tests**, including nine
simulated interrupted-job recovery tests. Those mock tests do not establish
real cloud disaster recovery.

## Safe commands for reviewers

From the repository root, with Python dependencies installed and access to
the **locally generated, gitignored** evidence directories:

```powershell
python -m unittest discover -s tests_python

python -m scripts.audit_ocds_generation_checkpoints `
  --snapshot-dir local_sources/incremental_snapshots/pilot-v2 `
  --receipt-dir local_sources/incremental_receipts/pilot-v2 `
  --proposal-dir local_sources/incremental_selections/pilot-v2

python -m scripts.inspect_ocds_versioned_load_journal `
  --snapshot-dir local_sources/incremental_snapshots/pilot-v2 `
  --journal-dir local_sources/incremental_load_journals/pilot-v2

python -m scripts.backup_ocds_incremental_evidence verify `
  --backup-dir local_backups/ocds-evidence-pilot-v2
```

These commands are local read-only. The original source captures, snapshots,
receipts, journals and backup packages are **not included in Git**. A fresh
clone can run mock/unit tests, but it cannot reproduce these evidence audits
without separately obtained local inputs. Do not commit publisher exports,
SQLite stores, backup payloads, credentials or identifying operational data.

## Boundaries and remaining work

- The original 2025 BigQuery/dbt/Power BI implementation and 434-process
  OCDS reporting pilot were **not** changed by this two-process update.
- The selection proposal does not activate a reporting pointer. No dbt or
  Power BI switch has been authorized or executed.
- BigQuery Sandbox generation tables can expire after 60 days. The local
  backup restores evidence files; it does not automatically restore cloud
  tables. Off-drive retention and a cloud re-provisioning runbook are still
  needed.
- The current exact-content readback verifier is bounded to 100 rows.
  Larger generations need scalable, bounded verification.
- Multi-table BigQuery loads are non-atomic. Journal uncertainty must
  trigger inspection, never blind automatic retries; interrupted-job tests
  here are simulations, not proven automatic recovery.
- Source coverage is observational and not necessarily lifetime-complete.
  Tender, contract and award amounts are **published values**, not paid
  expenditure or additive government spending.
- This remains a controlled incremental workflow, not a scheduled,
  unattended ingestion and reporting system.

For the original analysis and dashboards, return to the [README](../README.md).
For the source-format bridge, see
[incremental second capture bridge](incremental_second_capture_bridge.md).
