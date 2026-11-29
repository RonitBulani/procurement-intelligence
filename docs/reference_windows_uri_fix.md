# Windows reference builder URI correction

The first reference comparison reported 17 unsupported URL-scheme warnings
because native Windows paths like `C:\\Users\\...\\extension-000` were
passed to a URL reader. Its returned result did not apply the extensions.
The resulting `REFERENCE_DIFFERENCE` is **not a valid schema comparison**.

The corrected script passes `Path.resolve().as_uri() + "/"` for each
temporary extension directory and treats reference `ExtensionWarning`
as a hard failure. It also checks that the schema actually changed from
the core input. The original schema snapshot is not modified.

```powershell
git pull --ff-only
python -m unittest discover -s tests_python -v
python -m scripts.compare_ocds_profile_reference
```

Documentation confirms `file://` local sources:
https://ocdsextensionregistry.readthedocs.io/en/latest/api/extension_registry.html

No release compilation is authorized until a valid reference comparison
succeeds on the complete 17-extension snapshot.
