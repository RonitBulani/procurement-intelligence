"""Compare two procurement CSV extracts without modifying either source file.

Report ID additions/removals and content changes. Award records have no
verified unique award ID here, so compare them as per-process multisets.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path


def read_rows(path: Path, key_column: str) -> tuple[set[str], dict[str, list[dict[str, str]]]]:
    """Read a CSV with structural validation and group rows by process ID."""
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        headers = reader.fieldnames
        if not headers or len(headers) != len(set(headers)) or key_column not in headers:
            raise ValueError(f"{path}: invalid headers or missing {key_column}")
        if any(not column.strip() for column in headers):
            raise ValueError(f"{path}: blank header")
        grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{path}: malformed CSV row near line {reader.line_num}")
            key = row[key_column].strip()
            if not key:
                raise ValueError(f"{path}: empty {key_column} near line {reader.line_num}")
            grouped[key].append(row)
        return set(headers), dict(grouped)


def fingerprints(rows: list[dict[str, str]], columns: list[str]) -> Counter[str]:
    """Compare raw values for shared fields, ignoring column order and row order."""
    values: Counter[str] = Counter()
    for row in rows:
        content = json.dumps([row[column] for column in columns], ensure_ascii=False)
        values[hashlib.sha256(content.encode("utf-8")).hexdigest()] += 1
    return values


def compare_pair(original: Path, updated: Path, identifier: str,
                 unique_processes: bool = False) -> dict:
    original_headers, old = read_rows(original, identifier)
    updated_headers, new = read_rows(updated, identifier)
    if unique_processes and any(len(rows) != 1 for rows in list(old.values()) + list(new.values())):
        raise ValueError(f"Duplicate {identifier} in process-level CSV")
    old_ids, new_ids = set(old), set(new)
    shared = old_ids & new_ids
    common_columns = sorted(original_headers & updated_headers)
    if not common_columns:
        raise ValueError("No common columns between extracts")
    changed = 0
    unchanged = 0
    added_rows = sum(len(new[x]) for x in new_ids - old_ids)
    removed_rows = sum(len(old[x]) for x in old_ids - new_ids)
    for key in shared:
        a = fingerprints(old[key], common_columns)
        b = fingerprints(new[key], common_columns)
        if a == b:
            unchanged += 1
        else:
            changed += 1
            added_rows += sum((b - a).values())
            removed_rows += sum((a - b).values())
    return {
        "original_rows": sum(map(len, old.values())),
        "downloaded_rows": sum(map(len, new.values())),
        "original_process_ids": len(old_ids),
        "downloaded_process_ids": len(new_ids),
        "ids_only_in_original": len(old_ids - new_ids),
        "ids_only_in_download": len(new_ids - old_ids),
        "ids_in_both": len(shared),
        "ids_with_matching_rows": unchanged,
        "ids_with_changed_rows": changed,
        "added_row_versions": added_rows,
        "removed_row_versions": removed_rows,
        "columns_only_in_original": sorted(original_headers - updated_headers),
        "columns_only_in_download": sorted(updated_headers - original_headers),
        "compared_columns": len(common_columns),
        "note": (
            "Row-version counts use shared columns. A changed row contributes "
            "one removal and one addition. Award rows are compared as multisets "
            "because unique award identifiers were not established."
        ),
    }


def compare_extracts(original_main: Path, original_awards: Path,
                     downloaded_main: Path, downloaded_awards: Path) -> dict:
    return {
        "processes": compare_pair(original_main, downloaded_main, "ocid", unique_processes=True),
        "awards": compare_pair(original_awards, downloaded_awards, "main_ocid"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-main", type=Path, required=True)
    parser.add_argument("--original-awards", type=Path, required=True)
    parser.add_argument("--downloaded-main", type=Path, required=True)
    parser.add_argument("--downloaded-awards", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="Optional JSON summary location")
    args = parser.parse_args()
    try:
        report = compare_extracts(
            args.original_main, args.original_awards,
            args.downloaded_main, args.downloaded_awards
        )
        payload = json.dumps(report, indent=2) + "\n"
        print(payload)
        if args.output:
            if args.output.exists():
                raise ValueError(f"Report exists; refusing overwrite: {args.output}")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
            print(f"Comparison saved to {args.output}")
    except (ValueError, OSError, csv.Error, UnicodeError) as exc:
        parser.exit(1, f"Comparison failed: {exc}\n")


if __name__ == "__main__":
    main()
