"""Download and preserve a yearly Find a Tender CSV archive.

Dry-run by default. Does not connect to BigQuery or change reporting tables.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

URL_TEMPLATE = "https://data.open-contracting.org/en/publication/41/download?name={year}.csv.tar.gz"
MAX_ARCHIVE_BYTES = 300 * 1024 * 1024
MAX_CSV_BYTES = 1024 * 1024 * 1024
REQUIRED_FILES = ("main.csv", "awards.csv")


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_required_csvs(archive: Path, directory: Path) -> dict[str, dict]:
    """Read only expected CSV members; never extract archive-provided paths."""
    selected: dict[str, tarfile.TarInfo] = {}
    with tarfile.open(archive, mode="r:gz") as tar:
        for member in tar:
            name = member.name.replace("\\", "/")
            parts = PurePosixPath(name).parts
            if ".." in parts or name.startswith("/"):
                raise ValueError(f"Unsafe archive member path: {member.name}")
            if not member.isfile():
                continue
            filename = PurePosixPath(name).name
            if filename not in REQUIRED_FILES:
                continue
            if filename in selected:
                raise ValueError(f"Multiple archive members named {filename}")
            if member.size > MAX_CSV_BYTES:
                raise ValueError(f"{filename} is larger than the extraction limit")
            selected[filename] = member
        missing = set(REQUIRED_FILES) - selected.keys()
        if missing:
            raise ValueError(f"Archive is missing required CSV files: {sorted(missing)}")
        details: dict[str, dict] = {}
        for filename in REQUIRED_FILES:
            member = selected[filename]
            stream = tar.extractfile(member)
            if stream is None:
                raise ValueError(f"Unable to read {filename} from archive")
            destination = directory / filename
            with stream, destination.open("wb") as output:
                shutil.copyfileobj(stream, output, length=1024 * 1024)
            details[filename] = {
                "bytes": destination.stat().st_size,
                "sha256": hash_file(destination),
            }
        return details


def fetch_archive(url: str, destination: Path) -> None:
    request = Request(url, headers={"User-Agent": "ProcurementIntelligence/1.0"})
    total = 0
    with urlopen(request, timeout=60) as response, destination.open("wb") as output:
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_ARCHIVE_BYTES:
                raise ValueError("Download exceeds the archive size limit")
            output.write(chunk)
    if not total:
        raise ValueError("The source returned an empty archive")


def run(year: int, output_dir: Path) -> dict:
    if output_dir.exists():
        raise ValueError(f"Destination already exists; refusing overwrite: {output_dir}")
    url = URL_TEMPLATE.format(year=year)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".procurement-download-", dir=output_dir.parent) as tmp:
        work = Path(tmp)
        archive = work / f"{year}.csv.tar.gz"
        fetch_archive(url, archive)
        source = {
            "source_url": url,
            "retrieved_utc": datetime.now(timezone.utc).isoformat(),
            "year": year,
            "archive_sha256": hash_file(archive),
            "archive_bytes": archive.stat().st_size,
        }
        source["extracted_files"] = extract_required_csvs(archive, work)
        (work / "source_manifest.json").write_text(
            json.dumps(source, indent=2) + "\n", encoding="utf-8"
        )
        # Keep the source archive, CSV exports and manifest together.
        work.rename(output_dir)
    return source


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=2025)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--execute", action="store_true", help="Opt in to downloading files")
    args = parser.parse_args()
    if not 2021 <= args.year <= 2100:
        parser.error("Choose a publication year between 2021 and 2100")
    destination = args.output_dir or Path("local_sources") / str(args.year)
    url = URL_TEMPLATE.format(year=args.year)
    if not args.execute:
        print(f"Dry run: would download {url}")
        print(f"Destination: {destination.resolve()}")
        print("Nothing was downloaded or changed. Add --execute to proceed.")
        return
    try:
        manifest = run(args.year, destination)
    except (ValueError, OSError, tarfile.TarError) as exc:
        parser.exit(1, f"Download failed: {exc}\n")
    print(json.dumps(manifest, indent=2))
    print(f"Source files saved to {destination}")


if __name__ == "__main__":
    main()
