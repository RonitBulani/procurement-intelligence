"""Export observed OCDS processes with double-run audit and immutable provenance.

Offline, SQLite read-only. Dry-run by default; --execute writes a new
directory only after successful fingerprint comparisons.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import tempfile
from pathlib import Path

from scripts.audit_real_ocds_compilation import (
    audit_real_compilation, check_compiled_process, content_hash,
)
from scripts.prepare_ocds_processes import (
    load_processes, prepare_manifest, stable_json,
)


def build_export(database: Path, schema: Path, compiler_factory=None) -> tuple[dict, dict]:
    """Compile once more and match exact hashes from an independent double-run audit."""
    audit = audit_real_compilation(database, schema, compiler_factory=compiler_factory)
    if (audit["status"] != "PASS" or not audit["repeatable"]
            or audit["compilation_errors"] or audit["ordering_warnings"]
            or audit["processes_quarantined"]):
        raise ValueError("Real-data compilation audit did not pass; export blocked")

    groups, conflicts = load_processes(database)
    if conflicts:
        raise ValueError("Conflicting release identities; export blocked")
    summary = prepare_manifest(groups, conflicts)
    if any(audit.get(key) != summary[key] for key in (
            "prepared_sha256", "processes_ready", "releases_ready")):
        raise ValueError("Source database changed since the audit")

    if compiler_factory is None:
        import ocdsmerge
        compiler_factory = lambda: ocdsmerge.Merger(schema=str(schema.resolve()))
    merger = compiler_factory()
    prepared = []
    compiled = []
    for ocid, releases in sorted(groups.items()):
        prepared.append({"ocid": ocid, "releases": releases})
        merged = merger.create_compiled_release(copy.deepcopy(releases))
        check_compiled_process(merged, ocid)
        compiled.append({"ocid": ocid, "compiled_release": merged})

    prepared_hash = content_hash(prepared)
    compiled_hash = content_hash(compiled)
    if (prepared_hash != audit["prepared_sha256"]
            or compiled_hash != audit["compiled_sha256_run_1"]
            or compiled_hash != audit["compiled_sha256_run_2"]
            or len(compiled) != audit["processes_compiled_run_1"]
            or len(compiled) != audit["processes_compiled_run_2"]):
        raise ValueError("Reconstruction differs from independent audit")

    files = {
        "prepared-processes.json": stable_json(prepared),
        "compiled-processes.json": stable_json(compiled),
        "audit.json": stable_json(audit),
    }
    manifest = {
        "status": "AUDITED_OBSERVED_HISTORY_EXPORT",
        "compiler": audit["compiler"],
        "schema_sha256": audit["schema_sha256"],
        "source_manifest_sha256": audit["source_manifest_sha256"],
        "prepared_sha256": prepared_hash,
        "compiled_sha256": compiled_hash,
        "processes": len(compiled),
        "releases": sum(len(p["releases"]) for p in prepared),
        "histories_with_one_release": audit["histories_with_one_release"],
        "histories_with_multiple_releases": audit["histories_with_multiple_releases"],
        "file_sha256": {
            filename: hashlib.sha256(raw).hexdigest()
            for filename, raw in sorted(files.items())
        },
        "note": "Only observed releases compiled. Earlier uncollected history might "
                "change these records. Do not treat as lifetime-complete.",
    }
    files["manifest.json"] = stable_json(manifest)
    return manifest, files


def export_observed(database: Path, schema: Path, output: Path,
                    *, execute: bool = False, compiler_factory=None) -> dict:
    """Never overwrite; stage all output files before publishing final directory."""
    if output.exists():
        raise ValueError(f"Refusing to overwrite: {output}")
    manifest, files = build_export(database, schema, compiler_factory)
    if execute:
        parent = output.parent
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".ocds-export-", dir=parent) as tmp:
            staged = Path(tmp) / "complete"
            staged.mkdir()
            for filename, raw in files.items():
                with (staged / filename).open("xb") as handle:
                    handle.write(raw)
                if hashlib.sha256((staged / filename).read_bytes()).digest() != hashlib.sha256(raw).digest():
                    raise ValueError(f"Written artifact integrity mismatch: {filename}")
            if output.exists():
                raise ValueError(f"Refusing to overwrite: {output}")
            staged.rename(output)
    return {**manifest, "mode": "execute" if execute else "dry-run",
            "saved": bool(execute)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path,
                        default=Path("local_sources") / "ocds_releases.sqlite")
    parser.add_argument("--schema", type=Path,
                        default=Path("local_sources") / "schemas"
                        / "verified-release-schema-1" / "release-schema.json")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("local_sources") / "reconstructed"
                        / "observed-processes-1")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        report = export_observed(
            args.database, args.schema, args.output_dir, execute=args.execute
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Observed process export failed: {exc}\n")


if __name__ == "__main__":
    main()
