# Independent verification of staged OCDS data

After four independent BigQuery load jobs successfully staged one process,
one release event, one lot and one party, source-file checksums and load-job
metadata matched expectations. That alone does not prove the BigQuery stored
values are identical to the local analytical source.

This stage reads all eight isolated staging tables in **one bounded
read-only query**, JSON-serializes each stored row, normalizes UTC timestamp
formatting, then compares complete field/value records against the verified
local candidate. It also verifies that the expected zero-row tables are
actually empty and that no unknown records or extra fields are present.

## Run

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_verify_ocds_incremental_stage -v
python -m unittest discover -s tests_python
python -m scripts.verify_ocds_incremental_stage
python -m scripts.verify_ocds_incremental_stage --check
```

The expected full-suite count is 313 tests. Default command is completely
offline. The `--check` command first validates the local candidate and
staging table metadata, then issues **one** BigQuery `SELECT` query restricted
to `procurement_ocds_incremental_stage`. The job uses:
- GoogleSQL, no cached query results;
- maximum 100,000,000 bytes billed;
- 30-second server-side job timeout, 60-second client wait;
- maximum 100 output rows, matching exactly four expected rows.

The query does not alter any data or billing configuration, create objects,
or reference the lab target or earlier 2025/OCDS datasets. It checks
full row payloads, not just counts or selected columns. If the query times
out or row values differ, verification fails closed and the staged data is
**not** approved for transactional publication.

A successful `INCREMENTAL_STAGE_CONTENT_VERIFIED` report means only that
the current staging snapshot matches the local candidate. It is not a
transactional write authorization, and it does not by itself guarantee
snapshot isolation from other cloud writers in subsequent operations.
