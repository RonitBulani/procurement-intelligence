# Prioritized OCDS historical backfill

Use the immutable local observed-process export as the single planning input.
The planning code calls the complete export integrity validator first and
then classifies all 434 observed OCIDs without network requests.

Priority definitions:
- P0: a compiled contract refers to an unseen award ID OR the compiled process
  lacks a top-level buyer. Investigate structural context first.
- P1: a process has exactly one observed release with an update, cancellation
  or amendment tag and no P0 finding.
- P2: another process with only one observed release; not evidence by itself
  that earlier releases exist.
- P3: a process with multiple observed releases and no P0/P1 finding.

A missing top-level tender classification ID is retained as an observation,
not automatically escalated. A process may satisfy multiple reason flags but
is assigned exactly one priority.

Run from the repo root:

~~~powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.plan_ocds_history_backfill
~~~

The default is a fully read-only dry run. To preserve the full stable plan
under the gitignored local_sources directory:

~~~powershell
python -m scripts.plan_ocds_history_backfill --execute
~~~

The plan has a canonical list of all OCIDs with release identities, tags,
reason flags, source export SHA fingerprints and per-priority counts. The
script refuses to overwrite the existing plan.

The government's Find a Tender OCDS API supports filtering by OCID
(https://www.gov.uk/government/publications/open-contracting).
A *separate* bounded collector should be implemented and API-tested
before making history retrieval requests. Do not assume the OCID's
record history or its completeness from the 2026-11-27/28 update windows.
No SQLite, BigQuery or Power BI data is changed by this script.
