# Read-only full-content verification of the versioned pilot

The four versioned generation BigQuery batch jobs completed successfully with
status `VERSIONED_GENERATION_BATCH_LOADS_METADATA_VERIFIED`. These results
prove job completion and table metadata/counts, **not yet every field value**.

The new independent verifier loads the immutable local snapshot, checks the
generation-specific eight-table inventory and row counts, runs one bounded
read-only SELECT across all eight exact versioned tables, compares canonical
row values and multiset counts, and rechecks inventory. It refuses snapshots
above the current 100-row proof-of-concept comparison limit. Larger future
generations require a separately built paged/hash verification strategy.

## Run

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_verify_ocds_versioned_generation -v
python -m unittest discover -s tests_python
python -m scripts.verify_ocds_versioned_generation --snapshot-dir local_sources/incremental_snapshots/pilot-v1
python -m scripts.verify_ocds_versioned_generation --snapshot-dir local_sources/incremental_snapshots/pilot-v1 --check
```

Expected full-suite total: **369 tests**. Successful readback status is
`VERSIONED_GENERATION_FULL_CONTENT_VERIFIED`, total rows 4, every
`exact_content_match=true`. Query budget bound: 100,000,000 bytes billed
and 120,000 ms server timeout, with 150-second client timeout. No writes,
load retries, billing modifications, DML, model or reporting publication.

After success, the generation is a readback-verified *isolated snapshot*.
Neither a durable publication receipt nor a reporting selection pointer is
created here. Those require separately validated controls. In particular,
versions have 60-day sandbox table expiration and local source/receipt
retention cannot depend on BigQuery alone.
