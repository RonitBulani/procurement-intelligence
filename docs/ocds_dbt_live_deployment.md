# Controlled live OCDS dbt deployment (approved scope)

This script is limited to the user's approval to create twelve new BigQuery
**views** and run their 28 dbt tests in the isolated 2026 pilot sandbox;
then compare the two 434-row marts with independent local reference rows.
The original 2025 datasets, Power BI and `main` must remain untouched.

The eight landing tables have been loaded and independently listed. The
models destination dataset was empty at last check. Recheck that live state.

## Step 1 — local and read-only preflight

On `feature/portfolio-readiness`, in the repository root and virtualenv:

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.deploy_ocds_dbt_sandbox
python -m scripts.deploy_ocds_dbt_sandbox --check
```

The offline command revalidates the immutable source, the isolated project
and parsed manifest. The cloud `--check` checks billing disabled, exact
source tables/counts, location/60-day expiration and an empty destination
using BigQuery metadata only. Neither invocation writes cloud objects.

## Step 2 — separately confirmed live execution

Only after successful preflight and reviewing exact scope:

```powershell
python -m scripts.deploy_ocds_dbt_sandbox --execute --confirm-scope DEPLOY_12_OCDS_VIEWS_AND_28_TESTS
```

This command repeats read-only checks, runs fixed `dbt run --fail-fast`
then checks the 12 view objects and each dbt run-result status. It rechecks
disabled billing, runs `dbt test --fail-fast` with 28 tests, then dry-runs
and executes two bounded, ordered mart SELECT queries. The output is
reconciled row by row and fingerprinted against independently computed
Python references. The BigQuery adapter profile limits each query to
100,000,000 bytes billed and uses one thread; **this is not a total budget**.

The initial model build can partly succeed before an error. If a failure
occurs, do not rerun execution, delete any view or change billing; inspect
the console output, dbt `run_results.json`, and actual cloud inventory for
a scoped recovery plan. `CREATE OR REPLACE VIEW` is not an atomic
create-only operation; concurrent mutations to the empty dataset remain a
risk. Keep external writers out of the sandbox during deployment.

The script does not perform migrations, install packages, contact websites,
send email, read secrets directly or change cloud billing configuration.

**Verification limits:** The script checks destination object inventory and
process-mart row equivalence, but does not assert nationwide coverage or
interpret tender/award/contract published values as actual expenditure.
