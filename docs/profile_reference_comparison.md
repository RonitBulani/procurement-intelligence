# Independent offline profile-builder comparison

The original profile snapshot is read-only, verified by SHA-256, and
contains the entire runtime dependency closure. The reference comparison
uses `ocdsextensionregistry==0.7.0` and its documented
`ProfileBuilder(...).patched_release_schema(schema=...)` interface.

Since `ProfileBuilder` accepts local extension directories, the script
constructs temporary copies of all 17 extension directories with
`extension.json` and their relevant patch files. It removes dependency
URLs **only in the temporary metadata copies**, because all dependency
extensions are supplied explicitly. No original metadata is modified.

Install the pinned optional tool:

```powershell
python -m pip install ocdsextensionregistry==0.7.0
python -m unittest discover -s tests_python -v
python -m scripts.compare_ocds_profile_reference
```

If it reports `REFERENCE_NORMALIZED_MATCH`, the reference library's
profile building is compatible with at least one locally tested patch
order after annotation normalization. If `REFERENCE_DIFFERENCE` or an
exception occurs, do not compile: investigate the discrepancy.

**Important caveats:** The reference tool's handling of local directories
must be exercised in the user's environment. The metadata used by the
reference tool has been copied with dependencies removed to ensure
self-contained closure input, so this is not an independent fetch of the
publisher's original remote profile. It also does not prove historical
publisher extension-version fidelity. If the library unexpectedly
initiates remote requests, stop and investigate; it should not need
to download extension metadata or patches when local directories are used.
