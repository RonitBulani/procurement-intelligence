# Bounded OCID history lookup (pilot)

The verified 434-process backfill plan gives 18 P0, 27 P1, 372 P2,
17 P3. A first network pilot should query **one P0 OCID** to learn how
Find a Tender's individual release-package endpoint behaves before
retrieving more.

The UK government's publication page documents an OCDS release package
API that supports targeting a procurement process by OCID:
https://www.gov.uk/government/publications/open-contracting
Additional publicly documented examples use:
`https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages/{ocid}`.
The endpoint response shape must still be confirmed against live
service behaviour.

The first command is read-only and makes no network call:

~~~powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.retrieve_targeted_ocds_history
~~~

Inspect the planned URL and first P0 identifier. To perform one bounded
network fetch and capture its exact response:

~~~powershell
python -m scripts.retrieve_targeted_ocds_history --execute
~~~

Default output:
`local_sources/targeted_backfill/p0-start-000-count-001/`
contains one raw JSON response and a SHA manifest.

**Safeguards:** the plan must match a freshly verified export; each URL
must match the fixed trusted API host and path; HTTP redirects to another
URL are rejected; response bytes are capped at 6 MiB; every release must
match the OCID; an unexpected response format, duplicate/conflicting ID,
or pagination cursor halts the batch. The batch is capped at three
processes and never overwrites a directory.

Compare returned release IDs with previously observed IDs. A returned
earlier release is a **candidate backfill**; no automatic SQLite import
or recomputation occurs. An observed release absent from the returned
payload is NOT proof of deletion. Even a successful response cannot by
itself guarantee a complete lifetime release history.

If the first request works, use `--start-index 1` to inspect the next
P0. Do not expand the bound without checking response size, latency,
pagination, and release identity consistency.
