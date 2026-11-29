"""Collect bounded Find a Tender OCDS release-package updates.

Dry-run by default. Preserves raw JSON pages and resumes from a local checkpoint.
No BigQuery credentials, writes or reporting-table changes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

API = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
MAX_PAGE_BYTES = 6 * 1024 * 1024
TRANSIENT_HTTP = {429, 500, 502, 503, 504}


def validate_time(value: str) -> str:
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")
    except ValueError as exc:
        raise ValueError("Use YYYY-MM-DDTHH:MM:SS for update windows") from exc
    return value


def start_url(updated_from: str, updated_to: str, limit: int) -> str:
    if validate_time(updated_from) > validate_time(updated_to):
        raise ValueError("updated-from must be before or equal to updated-to")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be 1 to 100")
    return API + "?" + urlencode({
        "updatedFrom": updated_from,
        "updatedTo": updated_to,
        "limit": limit,
    })


def safe_next_url(value: str | None) -> str | None:
    if not value:
        return None
    if not isinstance(value, str):
        raise ValueError("links.next must be a URL string")
    candidate = urljoin(API, value)
    original, target = urlparse(API), urlparse(candidate)
    if (target.scheme != "https" or target.hostname != original.hostname
            or target.port is not None or target.path != original.path
            or target.username or target.password or target.fragment):
        raise ValueError("Pagination URL is outside the trusted API endpoint")
    return candidate


def fetch_page(url: str, attempts: int = 3) -> bytes:
    safe_next_url(url)
    for attempt in range(attempts):
        try:
            request = Request(url, headers={
                "Accept": "application/json",
                "User-Agent": "ProcurementIntelligence/1.0",
            })
            with urlopen(request, timeout=30) as response:
                data = response.read(MAX_PAGE_BYTES + 1)
                if len(data) > MAX_PAGE_BYTES:
                    raise ValueError("Response exceeds the per-page size limit")
                return data
        except HTTPError as exc:
            if exc.code not in TRANSIENT_HTTP or attempt == attempts - 1:
                raise
        except URLError:
            if attempt == attempts - 1:
                raise
        time.sleep(min(2 ** attempt, 4))
    raise RuntimeError("Retry limit reached")


def inspect_page(raw: bytes) -> tuple[int, str | None]:
    try:
        document = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("API returned invalid JSON") from exc
    if not isinstance(document, dict) or not isinstance(document.get("releases"), list):
        raise ValueError("Expected an OCDS release package with a releases array")
    releases = document["releases"]
    if any(not isinstance(item, dict) or not item.get("ocid") or not item.get("id")
           for item in releases):
        raise ValueError("Release is missing an ocid or id")
    links = document.get("links") or {}
    if not isinstance(links, dict):
        raise ValueError("links must be an object")
    next_url = safe_next_url(links.get("next"))
    return len(releases), next_url


def checkpoint_write(path: Path, state: dict) -> None:
    temporary = path.with_suffix(".tmp")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(state, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def collect(updated_from: str, updated_to: str, directory: Path, *,
            limit: int = 100, max_pages: int = 2,
            resume: bool = False, fetcher=fetch_page) -> dict:
    first = start_url(updated_from, updated_to, limit)
    if max_pages < 1:
        raise ValueError("max-pages must be positive")
    state_path = directory / "checkpoint.json"
    if resume:
        if not state_path.is_file():
            raise ValueError("No checkpoint to resume")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if (state.get("updated_from"), state.get("updated_to"), state.get("limit")) != (
            updated_from, updated_to, limit
        ):
            raise ValueError("Resume parameters do not match the checkpoint")
        if state["completed"]:
            return state
    else:
        directory.mkdir(parents=True, exist_ok=False)
        state = {
            "updated_from": updated_from, "updated_to": updated_to,
            "limit": limit, "next_url": first,
            "completed": False, "pages": [],
            "total_releases": 0, "source": API,
        }
        checkpoint_write(state_path, state)

    for _ in range(max_pages):
        url = state["next_url"]
        if url is None:
            state["completed"] = True
            checkpoint_write(state_path, state)
            break
        safe_next_url(url)
        number = len(state["pages"]) + 1
        page_file = directory / f"page-{number:05d}.json"
        if page_file.exists():
            # The process may have stopped after saving the page, before
            # committing the checkpoint. Consume this saved copy on resume.
            raw = page_file.read_bytes()
        else:
            raw = fetcher(url)
            count, next_url = inspect_page(raw)
            # Exclusive create avoids silently replacing a saved API response.
            with page_file.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        count, next_url = inspect_page(raw)
        state["pages"].append({
            "file": page_file.name,
            "request_url": url,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "release_count": count,
            "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        })
        state["total_releases"] += count
        state["next_url"] = next_url
        state["completed"] = next_url is None
        checkpoint_write(state_path, state)
        if state["completed"]:
            break
    return state


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updated-from", required=True)
    parser.add_argument("--updated-to", required=True)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--max-pages", type=int, default=2)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    try:
        url = start_url(args.updated_from, args.updated_to, args.limit)
        if args.max_pages < 1:
            raise ValueError("max-pages must be positive")
        destination = args.output_dir or Path("local_sources") / "api_updates" / (
            args.updated_from.replace(":", "-") + "__" +
            args.updated_to.replace(":", "-")
        )
        if not args.execute:
            print(f"Dry run: {url}")
            print(f"Output directory: {destination}")
            print("No requests or files written; add --execute to collect.")
            return
        report = collect(
            args.updated_from, args.updated_to, destination,
            limit=args.limit, max_pages=args.max_pages, resume=args.resume,
        )
        print(json.dumps({
            "pages_saved": len(report["pages"]),
            "releases_saved": report["total_releases"],
            "completed": report["completed"],
            "output_dir": str(destination),
        }, indent=2))
        if not report["completed"]:
            print("Window incomplete: use --execute --resume with the same arguments.")
    except (ValueError, OSError, HTTPError, URLError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Collection failed: {exc}\n")


if __name__ == "__main__":
    main()
