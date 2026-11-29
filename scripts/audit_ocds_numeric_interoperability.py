"""Read-only audit for JSON numeric literals unsafe in binary64/Python floats.

The publisher may encode an effectively unlimited value as 1e9999.
This is a valid JSON numeric literal, but Python's default json.loads()
coerces it to float('inf'). json.dumps() then emits non-standard
Infinity unless explicitly guarded. We preserve original raw bytes
and report the source locations instead of silently changing values.
"""
from __future__ import annotations

import json
import math
from decimal import Decimal


def _reject_constant(token: str):
    raise ValueError(f"Non-standard JSON numeric token: {token}")


def _pointer(parent: str, part: str | int) -> str:
    return parent + "/" + str(part).replace("~", "~0").replace("/", "~1")


def inspect_numeric_interoperability(raw: bytes) -> list[dict]:
    """Find parsed JSON exponent values that overflow binary64, with source IDs.

    Uses Decimal to avoid introducing infinity when reading valid source JSON.
    Caller still verifies original package identity and SHA fingerprints.
    """
    document = json.loads(
        raw, parse_float=Decimal, parse_constant=_reject_constant,
    )
    if not isinstance(document, dict):
        raise ValueError("Expected OCDS release package object")
    releases = document.get("releases")
    if not isinstance(releases, list):
        raise ValueError("Expected OCDS releases array")

    findings = []

    def walk(value, path: str, rid: str):
        if isinstance(value, dict):
            for key, member in value.items():
                walk(member, _pointer(path, key), rid)
        elif isinstance(value, list):
            for i, member in enumerate(value):
                walk(member, _pointer(path, i), rid)
        elif isinstance(value, Decimal):
            # Valid on the wire, but not finite when parsed into Python float.
            try:
                converted = float(value)
            except (OverflowError, ValueError):
                converted = math.inf
            if not math.isfinite(converted):
                findings.append({
                    "release_id": rid,
                    "json_pointer": path,
                    "exact_decimal": str(value),
                    "reason": "JSON number overflows binary64; never export as Infinity",
                })

    for i, release in enumerate(releases):
        rid = release.get("id") if isinstance(release, dict) else None
        if not isinstance(rid, str):
            raise ValueError(f"Release {i} lacks a string ID")
        walk(release, f"/releases/{i}", rid)
    return sorted(findings, key=lambda row: (
        row["release_id"], row["json_pointer"]
    ))


def nonfinite_paths(value: object) -> list[str]:
    """Report in-memory nonfinite numbers without changing the object."""
    paths = []

    def walk(v, path):
        if isinstance(v, dict):
            for key, member in v.items():
                walk(member, _pointer(path, key))
        elif isinstance(v, list):
            for i, member in enumerate(v):
                walk(member, _pointer(path, i))
        elif isinstance(v, float) and not math.isfinite(v):
            paths.append(path)
        elif isinstance(v, Decimal) and not v.is_finite():
            paths.append(path)
    walk(value, "")
    return sorted(paths)
