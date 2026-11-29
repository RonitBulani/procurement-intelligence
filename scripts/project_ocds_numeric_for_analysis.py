"""Read-only, explicitly lossy analytical projection for one publisher numeric sentinel.

The exact source release package stays unchanged. This only omits the published
1e9999 value from the optional tender.lotDetails.maximumLotsBidPerSupplier
field in an in-memory analytical copy, and records each omission. Other
numerical overflows are blocked, never silently normalized.
"""
from __future__ import annotations

import copy
import json
import math
import re

from scripts.audit_ocds_numeric_interoperability import (
    inspect_numeric_interoperability, nonfinite_paths,
)

_APPROVED_POINTER = re.compile(
    r"^/releases/(?:0|[1-9][0-9]*)/tender/lotDetails/maximumLotsBidPerSupplier$"
)


def safe_analytical_projection(
    releases: list[dict], raw_package: bytes
) -> tuple[list[dict], list[dict]]:
    """Make strict-JSON-safe derived compiler input with an omission ledger."""
    projection = copy.deepcopy(releases)
    by_id = {release["id"]: release for release in projection}
    if len(by_id) != len(projection):
        raise ValueError("Duplicate release IDs in analytical projection")

    omissions = []
    for finding in inspect_numeric_interoperability(raw_package):
        pointer, rid = finding["json_pointer"], finding["release_id"]
        if not _APPROVED_POINTER.fullmatch(pointer):
            raise ValueError(f"Unapproved numeric overflow location: {rid} {pointer}")
        if finding["exact_decimal"] != "1E+9999":
            raise ValueError(
                f"Unapproved numeric overflow value: {rid} {finding['exact_decimal']}"
            )
        release = by_id.get(rid)
        if release is None:
            raise ValueError(f"Numeric overflow refers to unknown release: {rid}")
        tender = release.get("tender")
        lot_details = tender.get("lotDetails") if isinstance(tender, dict) else None
        if not isinstance(lot_details, dict):
            raise ValueError(f"Missing expected lotDetails object: {rid}")
        original = lot_details.get("maximumLotsBidPerSupplier")
        if not (isinstance(original, float) and math.isinf(original) and original > 0):
            raise ValueError(f"Expected positive floating overflow is absent: {rid}")
        del lot_details["maximumLotsBidPerSupplier"]
        omissions.append({
            "release_id": rid,
            "source_json_pointer": pointer,
            "source_exact_decimal": finding["exact_decimal"],
            "action": "omit_only_in_derived_in_memory_analytical_copy",
            "meaning": "No numeric limit inferred; source is preserved in raw package",
        })

    leftovers = nonfinite_paths(projection)
    if leftovers:
        raise ValueError(
            "Unapproved nonfinite numeric values remain in derived release: "
            + ", ".join(leftovers[:5])
        )
    json.dumps(projection, allow_nan=False)
    return projection, sorted(
        omissions, key=lambda row: (row["release_id"], row["source_json_pointer"])
    )
