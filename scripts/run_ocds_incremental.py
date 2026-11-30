"""Run one bounded OCDS update window through collection and local release storage.

Safe by default: without --execute, only prints a plan. Execution never modifies
BigQuery, dbt views, the original 2025 datasets, or the Power BI report.
A complete API window is required before releases are promoted into SQLite.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from scripts.collect_ocds_updates import collect, start_url
from scripts.store_ocds_releases import import_pages
from scripts.plan_ocds_incremental_changes import plan_changes


def window_name(updated_from: str, updated_to: str) -> str:
    # start_url validates both timestamps and their order.
    start_url(updated_from, updated_to, 100)
    return updated_from.replace(":", "-") + "__" + updated_to.replace(":", "-")


def run_window(
    updated_from: str,
    updated_to: str,
    *,
    directory: Path,
    database: Path,
    max_pages: int,
    page_limit: int = 100,
    resume: bool = False,
    fetcher=None,
) -> dict:
    """Collect, require a complete checkpoint, then import; do not run cloud writes."""
    if max_pages < 1:
        raise ValueError("max-pages must be positive")
    start_url(updated_from, updated_to, page_limit)
    kwargs = {"limit": page_limit, "max_pages": max_pages, "resume": resume}
    if fetcher is not None:
        kwargs["fetcher"] = fetcher
    state = collect(updated_from, updated_to, directory, **kwargs)
    if not state["completed"]:
        return {
            "status": "INCOMPLETE_NOT_PROMOTED",
            "pages": len(state["pages"]),
            "releases": state["total_releases"],
            "window": directory.as_posix(),
            "next_action": "Resume with --execute --resume and the same window",
            "cloud_changes": False,
        }

    # Persist the pre-import delta: after an interrupted SQLite write, a
    # freshly computed delta could incorrectly report no new changes.
    identity = {
        "window": str(directory.resolve()),
        "database": str(database.resolve()),
        "updated_from": updated_from,
        "updated_to": updated_to,
        "pages": [{"file": p["file"], "sha256": p["sha256"]}
                  for p in state["pages"]],
    }
    identity_sha256 = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    journal_path = directory / "pending-promotion.json"
    report_path = directory / "local-run-report.json"
    if journal_path.exists():
        pending = json.loads(journal_path.read_text(encoding="utf-8"))
        if (pending.get("schema_version") != 1
                or pending.get("identity_sha256") != identity_sha256
                or pending.get("identity") != identity
                or not isinstance(pending.get("delta"), dict)
                or pending["delta"].get("status") != "LOCAL_DELTA_PLAN"):
            raise ValueError("Saved promotion journal differs from verified window; stop for review")
        delta = pending["delta"]
    else:
        if report_path.exists():
            raise ValueError("Legacy run report without promotion journal; stop for review")
        delta = plan_changes(directory, database)
        pending = {
            "schema_version": 1,
            "identity": identity,
            "identity_sha256": identity_sha256,
            "delta": delta,
            "status": "PENDING_DOWNSTREAM_PROMOTION",
        }
        with journal_path.open("xb") as handle:
            handle.write((json.dumps(pending, indent=2) + chr(10)).encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())

    # Revalidate raw pages before every SQLite import. Keep this journal
    # until future warehouse logic explicitly acknowledges the delta.
    imported = import_pages(directory, database, allow_partial=False)
    result = {
        "status": "COMPLETE_LOCAL_LANDING",
        "window": directory.as_posix(),
        "updated_from": updated_from,
        "updated_to": updated_to,
        "pages": len(state["pages"]),
        "releases": state["total_releases"],
        "landing": imported,
        "delta": delta,
        "cloud_changes": False,
        "next_action": "Review and validate affected OCIDs before any warehouse refresh",
    }
    # A local receipt is not a warehouse publication acknowledgement.
    # Unique temporary report files allow retry after interrupted writes.
    if not report_path.exists():
        temporary = directory / ("local-run-report-" + uuid4().hex + ".tmp")
        try:
            with temporary.open("x", encoding="utf-8") as handle:
                json.dump(
                    {**result, "reported_utc": datetime.now(timezone.utc).isoformat()},
                    handle,
                    indent=2,
                )
                handle.write(chr(10))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, report_path)
        finally:
            temporary.unlink(missing_ok=True)
    result["pending_downstream_promotion"] = True
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updated-from", required=True)
    parser.add_argument("--updated-to", required=True)
    parser.add_argument("--max-pages", type=int, default=2)
    parser.add_argument("--page-limit", type=int, default=100)
    parser.add_argument("--output-root", type=Path, default=Path("local_sources/api_updates"))
    parser.add_argument("--database", type=Path, default=Path("local_sources/ocds_releases.sqlite"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    try:
        name = window_name(args.updated_from, args.updated_to)
        if args.max_pages < 1:
            raise ValueError("max-pages must be positive")
        start_url(args.updated_from, args.updated_to, args.page_limit)
        directory = args.output_root / name
        if args.resume and not args.execute:
            raise ValueError("--resume requires --execute")
        if not args.execute:
            print(json.dumps({
                "status": "DRY_RUN",
                "window": str(directory),
                "database": str(args.database),
                "max_pages": args.max_pages,
                "page_limit": args.page_limit,
                "cloud_changes": False,
            }, indent=2))
            return
        result = run_window(
            args.updated_from, args.updated_to, directory=directory,
            database=args.database, max_pages=args.max_pages,
            page_limit=args.page_limit, resume=args.resume,
        )
        print(json.dumps(result, indent=2))
        if result["status"] != "COMPLETE_LOCAL_LANDING":
            parser.exit(2, "Window incomplete: no releases promoted to SQLite.\n")
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, "Pipeline stopped: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
