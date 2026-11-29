"""Check the two procurement CSVs before using them in BigQuery.

The normal run only checks local files. Loading is optional and uses a separate
staging dataset, so the tables behind the current report stay untouched.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

MAIN_COLUMNS = {
    "ocid", "buyer_id", "buyer_name", "tender_title", "tender_status",
    "tender_mainProcurementCategory",
    "tender_techniques_hasDynamicPurchasingSystem",
}
AWARD_COLUMNS = {"main_ocid", "value_amount", "date"}
# Figures from the extract used to build the original Power BI report.
# New downloads can differ, so these are comparison points rather than hard limits.
BASELINE = {
    "main_rows": 50_265,
    "award_rows": 60_344,
    "missing_amount_rows": 54_663,
    "missing_date_rows": 54_687,
}

# These datasets already serve the project. The loader should never write to them.
PROTECTED_DATASETS = {"procurement_raw", "procurement_analytics", "procurement_dbt_dev"}


def checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_headers(headers: list[str] | None, required: set[str], filename: str) -> None:
    """Reject ambiguous or incomplete headers before row mapping."""
    if not headers or any(not h or not h.strip() for h in headers):
        raise ValueError(f"{filename}: missing or blank CSV headers")
    if len(headers) != len(set(headers)):
        raise ValueError(f"{filename}: duplicated CSV headers")
    absent = sorted(required - set(headers))
    if absent:
        raise ValueError(f"{filename}: required columns missing: {absent}")


def scan_csv(path: Path, required: set[str], identifier: str,
             missing_columns: tuple[str, ...] = ()) -> dict:
    """Validate, count and fingerprint one UTF-8 CSV export."""
    if not path.is_file():
        raise ValueError(f"File not found: {path}")

    identifiers: set[str] = set()
    duplicate_ids = 0
    rows = 0
    missing = {column: 0 for column in missing_columns}

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(
                file, restkey="__extra_columns__", restval=None, strict=True
            )
            headers = reader.fieldnames
            validate_headers(
                headers, required | {identifier} | set(missing_columns), path.name
            )
            for row in reader:
                if "__extra_columns__" in row or any(value is None for value in row.values()):
                    raise ValueError(
                        f"{path.name}: malformed row near CSV line {reader.line_num}"
                    )
                key = row[identifier].strip()
                if not key:
                    raise ValueError(
                        f"{path.name}: blank {identifier} at CSV line {reader.line_num}"
                    )
                rows += 1
                if key in identifiers:
                    duplicate_ids += 1
                identifiers.add(key)
                for column in missing:
                    if not row[column].strip():
                        missing[column] += 1
    except UnicodeError as exc:
        raise ValueError(f"{path.name}: invalid UTF-8 CSV content") from exc
    except csv.Error as exc:
        raise ValueError(f"{path.name}: CSV parsing failed: {exc}") from exc

    if not rows:
        raise ValueError(f"{path.name}: CSV has no data rows")
    return {
        "filename": path.name,
        "sha256": checksum(path),
        "headers": headers,
        "rows": rows,
        "identifiers": identifiers,
        "duplicate_identifiers": duplicate_ids,
        "missing": missing,
    }


def audit(main_path: Path, awards_path: Path) -> tuple[dict, list[str]]:
    main = scan_csv(main_path, MAIN_COLUMNS, "ocid")
    awards = scan_csv(
        awards_path, AWARD_COLUMNS, "main_ocid",
        missing_columns=("value_amount", "date"),
    )
    unknown_ids = awards["identifiers"] - main["identifiers"]
    if main["duplicate_identifiers"]:
        raise ValueError(f"Duplicate main ocids: {main['duplicate_identifiers']}")
    if unknown_ids:
        raise ValueError(
            f"Award CSV has {len(unknown_ids)} distinct process ID(s) "
            "that aren't in the main CSV"
        )

    stats = {
        "main_rows": main["rows"],
        "award_rows": awards["rows"],
        "missing_amount_rows": awards["missing"]["value_amount"],
        "missing_date_rows": awards["missing"]["date"],
    }
    differences = [
        f"{name}: observed {stats[name]:,}; original extract {expected:,}"
        for name, expected in BASELINE.items()
        if stats[name] != expected
    ]
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "note": "Only empty CSV cells count as missing. Keep source files outside Git.",
        "stats": stats,
        "original_extract_comparison": differences or ["All four counts match"],
        "files": {
            "main": {"filename": main["filename"], "sha256": main["sha256"]},
            "awards": {"filename": awards["filename"], "sha256": awards["sha256"]},
        },
    }
    return report, differences


def check_staging_dataset(source_dataset: str, target_dataset: str) -> None:
    """Catch a wrong destination before we connect to BigQuery."""
    if (
        source_dataset.casefold() == target_dataset.casefold()
        or target_dataset.casefold() in PROTECTED_DATASETS
    ):
        raise ValueError(
            "Choose a separate staging dataset. The existing raw, dbt and "
            "reporting datasets are protected."
        )


def verify_loaded_count(table_name: str, expected: int, actual: int) -> None:
    """Fail visibly if warehouse row totals differ from audited input."""
    if actual != expected:
        raise ValueError(
            f"{table_name}: loaded {actual:,} rows but audited {expected:,} CSV rows; "
            "inspect the staging table before using it"
        )


def load_staging(project: str, source_dataset: str, target_dataset: str,
                 location: str, paths: dict[str, Path],
                 expected_rows: dict[str, int] | None = None) -> None:
    """Load new staging tables with schemas taken from the existing raw tables."""
    check_staging_dataset(source_dataset, target_dataset)
    try:
        from google.api_core.exceptions import NotFound
        from google.cloud import bigquery
    except ImportError as exc:
        raise ValueError(
            "BigQuery library missing. Install requirements-ingest.txt first."
        ) from exc

    client = bigquery.Client(project=project, location=location)
    dataset = client.get_dataset(f"{project}.{target_dataset}")
    if dataset.location.lower() != location.lower():
        raise ValueError(
            f"Target dataset is in {dataset.location}, not {location}"
        )

    jobs = []
    for table_name, file_path in paths.items():
        source = client.get_table(f"{project}.{source_dataset}.{table_name}")
        target = f"{project}.{target_dataset}.{table_name}"
        try:
            client.get_table(target)
        except NotFound:
            pass
        else:
            raise ValueError(f"Staging table already exists; refusing overwrite: {target}")

        with file_path.open("r", encoding="utf-8-sig", newline="") as source_csv:
            headers = next(csv.reader(source_csv), [])
        schema_columns = [field.name for field in source.schema]
        if headers != schema_columns:
            raise ValueError(
                f"{file_path.name} headers/order differ from {source_dataset}.{table_name}. "
                "Compare the actual CSV export with the existing BigQuery table schema."
            )
        jobs.append((table_name, target, file_path, source.schema))

    for table_name, destination, file_path, schema in jobs:
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.CSV,
            skip_leading_rows=1,
            schema=schema,
            autodetect=False,
            allow_quoted_newlines=True,
            max_bad_records=0,
            write_disposition=bigquery.WriteDisposition.WRITE_EMPTY,
        )
        with file_path.open("rb") as data:
            job = client.load_table_from_file(
                data, destination, job_config=config, location=location
            )
        job.result()
        actual = client.get_table(destination).num_rows
        if expected_rows is not None:
            verify_loaded_count(table_name, expected_rows[table_name], actual)
        print(f"Loaded {actual:,} rows -> {destination}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main-csv", type=Path, required=True)
    parser.add_argument("--awards-csv", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, help="Optional local JSON audit record")
    parser.add_argument("--load-staging", action="store_true", help="Opt in to cloud writes")
    parser.add_argument("--allow-different-extract", action="store_true",
                        help="Acknowledge differences from the original 2025 extract")
    parser.add_argument("--project", help="Google Cloud project (required for upload)")
    parser.add_argument("--source-dataset", default="procurement_raw")
    parser.add_argument("--staging-dataset", default="procurement_ingest_dev")
    parser.add_argument("--location", default="europe-west2")
    args = parser.parse_args()

    try:
        report, differences = audit(args.main_csv, args.awards_csv)
        print(json.dumps(report, indent=2))
        if args.manifest:
            args.manifest.parent.mkdir(parents=True, exist_ok=True)
            args.manifest.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(f"Audit saved to {args.manifest}")
        if args.load_staging:
            if not args.project:
                parser.error("--project is required with --load-staging")
            if differences and not args.allow_different_extract:
                parser.error(
                    "Counts differ from the original extract; review them first. "
                    "Use --allow-different-extract only when this is intentional."
                )
            load_staging(
                args.project, args.source_dataset, args.staging_dataset,
                args.location,
                {"main_2025": args.main_csv, "awards_2025": args.awards_csv},
                expected_rows={
                    "main_2025": report["stats"]["main_rows"],
                    "awards_2025": report["stats"]["award_rows"],
                },
            )
        else:
            print("Local audit only: no BigQuery tables were changed.")
    except (ValueError, OSError, csv.Error) as exc:
        parser.exit(1, f"Validation failed: {exc}\n")


if __name__ == "__main__":
    main()
