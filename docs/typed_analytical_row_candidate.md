# Typed analytical staging: offline candidate

The script `scripts/prepare_ocds_analytical_rows.py` creates a grain-safe preview
from the hash-verified immutable P0+P1 snapshot. The default is read-only.

From the repository root in the project virtual environment:

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.prepare_ocds_analytical_rows
```

**Do not run --execute before reviewing its dry-run output.** After approval:

```powershell
python -m scripts.prepare_ocds_analytical_rows --execute
```

This saves a new, non-overwriting directory at
`local_sources/analytical_staging/p0-p1-rows-1`.

Eight NDJSON tables and their composite keys:
- processes (ocid): 434
- release_events (ocid, release_id): 554
- lots (ocid, lot_id): 532
- awards (ocid, award_id): 439
- contracts (ocid, contract_id): 238
- parties (ocid, party_id): 1137
- award_supplier_links (ocid, award_id, supplier_id): 651
- award_lot_links (ocid, award_id, lot_id): 413

Saved candidates also contain `logical-schema.json`, `candidate-audit.json`,
and `manifest.json` with file SHA-256 hashes.

Amounts are decimal strings reflecting values *already present* in the
verified derived compiled JSON. They do not recover unavailable publisher
precision. Null remains null, published zero remains "0", and source
currencies are never converted or silently corrected. Timestamp instants
are normalised to UTC.

Every row includes source_file and source_json_pointer locating the entity
in the verified derived snapshot. These are NOT field-level provenance for
individual publisher releases. The source P0+P1 snapshot and its two
documented numerical omissions remain unchanged.

Tender, lot, award and contract amounts have fundamentally different
meanings and must not be summed together as expenditure. An award may be
pending; a contract value may be a revised lifetime value; neither proves
actual payment. Further warehouse casts and financial controls are required.

The collector, SQLite, source captures, immutable snapshot, BigQuery,
Power BI and main branch are untouched.
