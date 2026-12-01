"""Portable, local-only OCDS evidence backup with checksum verification and isolated restore.

No network, cloud access, billing, or reporting publication. The source is
never modified. Creation and restoration refuse pre-existing destinations.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path, PurePosixPath

from scripts.prepare_ocds_analytical_rows import stable_json

FORMAT = "OCDS_PORTABLE_EVIDENCE_BACKUP_V1"
SOURCE_DIRS = (
    "local_sources/incremental_snapshots/pilot-v1",
    "local_sources/incremental_snapshots/pilot-v2",
    "local_sources/incremental_receipts/pilot-v1",
    "local_sources/incremental_receipts/pilot-v2",
    "local_sources/incremental_selections/pilot-v1",
    "local_sources/incremental_selections/pilot-v2",
    "local_sources/incremental_load_journals/pilot-v2",
    "local_sources/targeted_backfill/incremental-second-pilot",
    "local_sources/targeted_incremental/second-pilot-0582f9",
    "local_sources/incremental_analytical/ocds-h6vhtk-0582f9",
)
MAX_FILE_BYTES = 100_000_000
MAX_TOTAL_BYTES = 500_000_000
MAX_FILES = 10_000


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for part in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def safe_name(name: str) -> Path:
    parsed = PurePosixPath(name)
    if (not isinstance(name, str) or not name or name.startswith("/")
            or "\\" in name or ":" in name or any(p in (".", "..") for p in parsed.parts)
            or str(parsed) != name):
        raise ValueError("Unsafe backup relative path")
    return Path(*parsed.parts)


def inventory(root: Path) -> list[dict]:
    root = root.resolve()
    found = []
    size_sum = 0
    for relative in SOURCE_DIRS:
        directory = root / relative
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError("Required evidence directory missing or linked: " + relative)
        files = sorted(directory.rglob("*"))
        contained = 0
        for path in files:
            if path.is_symlink():
                raise ValueError("Refusing evidence symlink: " + str(path))
            if path.is_dir():
                continue
            if not path.is_file():
                raise ValueError("Unexpected non-file evidence path: " + str(path))
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                raise ValueError("Evidence file too large: " + str(path))
            size_sum += size
            if size_sum > MAX_TOTAL_BYTES or len(found) >= MAX_FILES:
                raise ValueError("Evidence exceeds bounded backup limits")
            found.append({"path": path.relative_to(root).as_posix(),
                          "bytes": size, "sha256": digest(path)})
            contained += 1
        if not contained:
            raise ValueError("Required evidence directory empty: " + relative)
    return sorted(found, key=lambda e: e["path"])


def verify(backup: Path) -> dict:
    if backup.is_symlink() or not backup.is_dir():
        raise ValueError("Backup directory missing or symlinked")
    metadata = backup / "backup-manifest.json"
    if metadata.is_symlink() or not metadata.is_file():
        raise ValueError("Backup manifest missing or symlinked")
    manifest = json.loads(metadata.read_bytes())
    if (manifest.get("format") != FORMAT or manifest.get("source_dirs") != list(SOURCE_DIRS)
            or manifest.get("cloud_changes") is not False
            or manifest.get("reporting_publication_authorized") is not False):
        raise ValueError("Invalid backup manifest identity")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries or len(entries) > MAX_FILES:
        raise ValueError("Invalid backup file inventory")
    names = set()
    total = 0
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"path", "bytes", "sha256"}:
            raise ValueError("Invalid backup file entry")
        name = entry["path"]
        path = safe_name(name)
        if name in names or not any(name.startswith(directory + "/") for directory in SOURCE_DIRS):
            raise ValueError("Duplicate or out-of-scope backup path")
        names.add(name)
        size = entry["bytes"]
        if not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= MAX_FILE_BYTES:
            raise ValueError("Invalid backed-up file size")
        total += size
        if total > MAX_TOTAL_BYTES:
            raise ValueError("Backup exceeds total size limit")
        expected = entry["sha256"]
        if not isinstance(expected, str) or len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            raise ValueError("Invalid backed-up checksum")
        file = backup / "payload" / path
        if (not file.is_file() or file.is_symlink()
                or any(p.is_symlink() for p in file.parents if p != file.anchor and p != backup.parent)
                or file.stat().st_size != size or digest(file) != expected):
            raise ValueError("Backup file missing, linked or checksum mismatch: " + name)
    stored = (backup / "payload")
    actual = set()
    for file in stored.rglob("*"):
        if file.is_symlink():
            raise ValueError("Backup contains linked path")
        if file.is_file():
            actual.add(file.relative_to(stored).as_posix())
    if actual != names:
        raise ValueError("Unexpected or missing payload files")
    if manifest.get("file_count") != len(names) or manifest.get("total_bytes") != total:
        raise ValueError("Backup inventory totals do not match")
    return {"status": "OCDS_EVIDENCE_BACKUP_VERIFIED",
            "file_count": len(names), "total_bytes": total,
            "manifest_sha256": digest(metadata), "cloud_changes": False}


def backup(root: Path, output: Path, *, execute=False) -> dict:
    if output.exists() or output.is_symlink():
        raise ValueError("Backup destination already exists; refusing overwrite")
    files = inventory(root)
    report = {"status": "OCDS_EVIDENCE_BACKUP_OFFLINE_PLAN",
              "file_count": len(files), "total_bytes": sum(e["bytes"] for e in files),
              "output_dir": str(output), "cloud_changes": False}
    if not execute:
        return report
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-evidence-backup-", dir=output.parent) as temporary:
        stage = Path(temporary) / "backup"
        stage.mkdir()
        for entry in files:
            target = stage / "payload" / safe_name(entry["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            source = root.resolve() / safe_name(entry["path"])
            if source.is_symlink() or source.stat().st_size != entry["bytes"] or digest(source) != entry["sha256"]:
                raise ValueError("Source changed during backup: " + entry["path"])
            shutil.copyfile(source, target)
            if digest(target) != entry["sha256"]:
                raise ValueError("Copied file checksum mismatch")
        manifest = {"format": FORMAT, "source_dirs": list(SOURCE_DIRS),
                    "files": files, "file_count": len(files),
                    "total_bytes": report["total_bytes"],
                    "cloud_changes": False, "reporting_publication_authorized": False}
        (stage / "backup-manifest.json").write_bytes(stable_json(manifest))
        verify(stage)
        if output.exists():
            raise ValueError("Destination appeared during backup")
        stage.rename(output)
    return {**report, **verify(output), "output_dir": str(output)}


def restore(backup_dir: Path, output: Path, *, execute=False) -> dict:
    check = verify(backup_dir)
    if output.exists() or output.is_symlink():
        raise ValueError("Restore destination already exists; refusing overwrite")
    result = {**check, "status": "OCDS_EVIDENCE_RESTORE_OFFLINE_PLAN",
              "output_dir": str(output)}
    if not execute:
        return result
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocds-evidence-restore-", dir=output.parent) as tmp:
        stage = Path(tmp) / "restored"
        stage.mkdir()
        manifest = json.loads((backup_dir / "backup-manifest.json").read_bytes())
        for item in manifest["files"]:
            relative = safe_name(item["path"])
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(backup_dir / "payload" / relative, target)
            if target.stat().st_size != item["bytes"] or digest(target) != item["sha256"]:
                raise ValueError("Restore checksum mismatch")
        if output.exists():
            raise ValueError("Restore destination appeared during execution")
        stage.rename(output)
    return {**result, "status": "OCDS_EVIDENCE_RESTORED_ISOLATED"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="operation", required=True)
    create = modes.add_parser("create")
    create.add_argument("--source-root", type=Path, default=Path("."))
    create.add_argument("--output-dir", type=Path, required=True)
    create.add_argument("--execute-local-only", action="store_true")
    check = modes.add_parser("verify")
    check.add_argument("--backup-dir", type=Path, required=True)
    recover = modes.add_parser("restore")
    recover.add_argument("--backup-dir", type=Path, required=True)
    recover.add_argument("--output-dir", type=Path, required=True)
    recover.add_argument("--execute-local-only", action="store_true")
    args = parser.parse_args()
    try:
        if args.operation == "create":
            result = backup(args.source_root, args.output_dir, execute=args.execute_local_only)
        elif args.operation == "verify":
            result = verify(args.backup_dir)
        else:
            result = restore(args.backup_dir, args.output_dir, execute=args.execute_local_only)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, "Evidence backup/restore stopped safely: " + str(exc) + chr(10))


if __name__ == "__main__":
    main()
