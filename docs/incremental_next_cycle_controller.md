# Offline next-cycle controller and no-op prevention

The first verified snapshot `pilot-v1` is still the baseline. The
incremental-cycle controller accepts a previous *verified snapshot*,
its local full-content verification receipt, its offline selection
proposal and one or more validated local analytical candidates.

It validates the complete baseline evidence, compares every candidate's
manifest SHA256 with the baseline's per-OCID source lineage, and refuses
duplicate OCIDs or pre-existing output paths. If all candidates are
already present unchanged, it returns `OCDS_INCREMENTAL_CYCLE_NO_CHANGE`:
no second snapshot or cloud generation is needed.

If a candidate changed, it invokes the existing snapshot reconciler to
replace all rows of affected OCIDs, removing obsolete related rows. By
default this is a pure offline plan. `--execute-local-only` saves only
a new immutable local snapshot; **never creates BigQuery tables, uploads
data, changes billing, or activates a reporting version.**

## Validate against the already-applied pilot

```powershell
git pull --ff-only origin feature/automated-incremental-pipeline
python -m unittest tests_python.test_orchestrate_ocds_incremental_cycle -v
python -m unittest discover -s tests_python
python -m scripts.orchestrate_ocds_incremental_cycle `
  --base-snapshot local_sources/incremental_snapshots/pilot-v1 `
  --base-receipt local_sources/incremental_receipts/pilot-v1 `
  --base-proposal local_sources/incremental_selections/pilot-v1 `
  --candidate-dir local_sources/incremental_analytical/ocds-h6vhtk-07c63d `
  --output-dir local_sources/incremental_snapshots/pilot-v2
```

Expected complete suite: **426 tests** (418 before plus eight new
cycle-controller tests). The existing candidate has already been
reconciled, so the expected status is `OCDS_INCREMENTAL_CYCLE_NO_CHANGE`;
`new_generation_required=false`. The proposed `pilot-v2` path is
*not* created.

Do not use `--execute-local-only` against a new candidate until it
has been independently captured, prepared and approved for local use.
A new candidate or updated publisher history is not fabricated by
this controller. No live source discovery or network fetch is performed.

For a real later snapshot, continue with separate guarded versioned
dataset/table planning and explicit approvals for each cloud write,
then fresh content verification, local receipt and selection proposal.
The 100-row verification cap, Sandbox expiry and publication boundary
remain outstanding. No automatic repeat or retry is authorized.
