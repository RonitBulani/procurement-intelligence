"""Explain where two audited 2025 procurement extracts differ.

Read-only: reports process IDs and field-level changes, without copying raw
field values into the JSON report. No BigQuery or network access.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

# Support both `python scripts/inspect_extract_differences.py` and `python -m scripts.inspect_extract_differences`.
if __package__:
    from .compare_procurement_extracts import read_rows
else:
    from compare_procurement_extracts import read_rows


def explain_differences(
    original_main: Path,
    original_awards: Path,
    downloaded_main: Path,
    downloaded_awards: Path,
) -> dict:
    original_headers, original = read_rows(original_main, "ocid")
    downloaded_headers, downloaded = read_rows(downloaded_main, "ocid")
    if any(len(rows) != 1 for rows in list(original.values()) + list(downloaded.values())):
        raise ValueError("The main CSV must contain one row per ocid")

    original_ids, downloaded_ids = set(original), set(downloaded)
    missing_process_ids = original_ids - downloaded_ids
    new_process_ids = downloaded_ids - original_ids
    common_columns = sorted(original_headers & downloaded_headers)
    changed_fields = Counter()
    changed_process_ids = []
    for process_id in sorted(original_ids & downloaded_ids):
        left = original[process_id][0]
        right = downloaded[process_id][0]
        differences = [column for column in common_columns if left[column] != right[column]]
        if differences:
            changed_process_ids.append({"ocid": process_id, "changed_fields": differences})
            changed_fields.update(differences)

    _, original_award_rows = read_rows(original_awards, "main_ocid")
    _, downloaded_award_rows = read_rows(downloaded_awards, "main_ocid")
    old_award_ids, new_award_ids = set(original_award_rows), set(downloaded_award_rows)
    missing_award_ids = old_award_ids - new_award_ids
    awards_only_in_original = {
        process_id: len(original_award_rows[process_id])
        for process_id in sorted(missing_award_ids)
    }
    unexplained = missing_award_ids - missing_process_ids
    return {
        "processes": {
            "only_in_original": sorted(missing_process_ids),
            "only_in_download": sorted(new_process_ids),
            "changed_processes": changed_process_ids,
            "changed_fields_frequency": dict(sorted(changed_fields.items())),
            "compared_columns": len(common_columns),
            "columns_only_in_original": sorted(original_headers - downloaded_headers),
            "columns_only_in_download": sorted(downloaded_headers - original_headers),
        },
        "awards": {
            "process_ids_missing_from_download": awards_only_in_original,
            "missing_award_ids_also_missing_from_main": len(missing_award_ids & missing_process_ids),
            "missing_award_ids_still_in_downloaded_main": sorted(unexplained),
            "removed_award_rows_from_absent_award_ids": sum(awards_only_in_original.values()),
            "note": (
                "This identifies process IDs absent from the downloaded awards table. "
                "The separate comparison report checks content changes for shared IDs. "
                "Neither absence nor change proves a contract was cancelled."
            ),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-main", type=Path, required=True)
    parser.add_argument("--original-awards", type=Path, required=True)
    parser.add_argument("--downloaded-main", type=Path, required=True)
    parser.add_argument("--downloaded-awards", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = explain_differences(
            args.original_main, args.original_awards,
            args.downloaded_main, args.downloaded_awards,
        )
        payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
        print(payload)
        if args.output:
            if args.output.exists():
                raise ValueError(f"Report exists; refusing overwrite: {args.output}")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
            print(f"Details saved to {args.output}")
    except (ValueError, OSError, csv.Error, UnicodeError) as exc:
        parser.exit(1, f"Inspection failed: {exc}\n")


if __name__ == "__main__":
    main()
