"""Verify a saved OCDS observed-history export and report quality limitations.

Fully offline and read-only. Validates file hashes, cross-file identities
and audit consistency, then reports non-fatal completeness observations.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


UPDATE_TAGS = frozenset({
    "tenderUpdate", "awardUpdate", "contractUpdate", "contractAmendment",
    "contractTermination", "tenderCancellation", "planningUpdate",
})


def serialized(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")) + "\n").encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def validate_export(directory: Path) -> dict:
    names = ("manifest.json", "audit.json", "prepared-processes.json",
             "compiled-processes.json")
    for name in names:
        if not (directory / name).is_file():
            raise ValueError(f"Missing required export file: {name}")
    blobs = {name: (directory / name).read_bytes() for name in names}
    data = {name: json.loads(blob) for name, blob in blobs.items()}
    manifest, audit = data["manifest.json"], data["audit.json"]
    prepared, compiled = data["prepared-processes.json"], data["compiled-processes.json"]

    if manifest.get("status") != "AUDITED_OBSERVED_HISTORY_EXPORT":
        raise ValueError("Not an audited observed-history export")
    if set(manifest.get("file_sha256", {})) != set(names) - {"manifest.json"}:
        raise ValueError("Unexpected file checksum entries")
    for name in names[1:]:
        if sha(blobs[name]) != manifest["file_sha256"][name]:
            raise ValueError(f"File SHA-256 mismatch: {name}")
        if blobs[name] != serialized(data[name]):
            raise ValueError(f"Export file not in canonical serialized form: {name}")

    if audit.get("status") != "PASS" or audit.get("repeatable") is not True:
        raise ValueError("The included real-data audit did not pass")
    if (audit.get("compilation_errors") != 0
            or audit.get("ordering_warnings") != 0
            or audit.get("processes_quarantined") != 0):
        raise ValueError("The included real-data audit reports excluded or invalid processes")
    for key in ("schema_sha256", "source_manifest_sha256", "prepared_sha256"):
        if manifest.get(key) != audit.get(key):
            raise ValueError(f"Audit and export manifest differ: {key}")
    if (manifest.get("compiled_sha256") != audit.get("compiled_sha256_run_1")
            or manifest.get("compiled_sha256") != audit.get("compiled_sha256_run_2")):
        raise ValueError("Compiled fingerprint differs from audit runs")
    if (manifest.get("compiled_sha256") != sha(blobs["compiled-processes.json"])
            or manifest.get("prepared_sha256") != sha(blobs["prepared-processes.json"])):
        raise ValueError("Logical fingerprint differs from serialized files")
    if not isinstance(prepared, list) or not isinstance(compiled, list):
        raise ValueError("Prepared and compiled payloads must be arrays")

    def check_process_rows(records, label):
        ids = []
        for row in records:
            if not isinstance(row, dict) or not isinstance(row.get("ocid"), str):
                raise ValueError(f"{label} has malformed process entry")
            ids.append(row["ocid"])
        if ids != sorted(set(ids)):
            raise ValueError(f"{label} process identifiers are duplicated or unordered")
        return ids

    p_ids = check_process_rows(prepared, "Prepared")
    c_ids = check_process_rows(compiled, "Compiled")
    if p_ids != c_ids:
        raise ValueError("Compiled and prepared process IDs do not match")

    release_counts = Counter()
    update_only_single = 0
    release_count = 0
    for row in prepared:
        ocid = row["ocid"]
        releases = row.get("releases")
        if not isinstance(releases, list) or not releases:
            raise ValueError(f"Missing observed releases for {ocid}")
        release_counts[len(releases)] += 1
        release_count += len(releases)
        identities = set()
        for release in releases:
            if (not isinstance(release, dict)
                    or release.get("ocid") != ocid
                    or not isinstance(release.get("id"), str)
                    or not isinstance(release.get("tag"), list)):
                raise ValueError(f"Invalid observed release identity for {ocid}")
            if release["id"] in identities:
                raise ValueError(f"Duplicate observed release ID for {ocid}")
            identities.add(release["id"])
        if len(releases) == 1 and UPDATE_TAGS.intersection(releases[0]["tag"]):
            update_only_single += 1

    buyer_missing = []
    buyer_role_without_top_level_buyer = 0
    tender_classification_missing = 0
    orphan_contract_award_refs = []
    buyer_not_in_parties = []
    supplier_not_in_parties = []
    for row in compiled:
        ocid = row["ocid"]
        value = row.get("compiled_release")
        if (not isinstance(value, dict) or value.get("ocid") != ocid
                or value.get("tag") != ["compiled"]):
            raise ValueError(f"Invalid compiled release identity or tag: {ocid}")
        parties = value.get("parties", [])
        awards = value.get("awards", [])
        contracts = value.get("contracts", [])
        if not all(isinstance(seq, list) for seq in (parties, awards, contracts)):
            raise ValueError(f"Malformed compiled party, award or contract array: {ocid}")
        for name, items in (("parties", parties), ("awards", awards), ("contracts", contracts)):
            if any(not isinstance(item, dict) for item in items):
                raise ValueError(f"Malformed {name} entry for {ocid}")
            ids = [item.get("id") for item in items if item.get("id") is not None]
            encoded = [json.dumps(key, sort_keys=True) for key in ids]
            if len(encoded) != len(set(encoded)):
                raise ValueError(f"Duplicate compiled {name} ID for {ocid}")

        party_ids = {p.get("id") for p in parties if isinstance(p.get("id"), str)}
        buyer = value.get("buyer")
        if not isinstance(buyer, dict) or not buyer.get("id"):
            buyer_missing.append(ocid)
            if any("buyer" in p.get("roles", []) for p in parties
                   if isinstance(p.get("roles"), list)):
                buyer_role_without_top_level_buyer += 1
        elif buyer["id"] not in party_ids:
            buyer_not_in_parties.append(ocid)
        tender = value.get("tender")
        if not isinstance(tender, dict):
            raise ValueError(f"Missing compiled tender object for {ocid}")
        classification = tender.get("classification")
        if not isinstance(classification, dict) or not classification.get("id"):
            tender_classification_missing += 1
        award_ids = {json.dumps(a.get("id"), sort_keys=True) for a in awards
                     if a.get("id") is not None}
        for contract in contracts:
            if contract.get("awardID") is not None and (
                    json.dumps(contract["awardID"], sort_keys=True) not in award_ids):
                orphan_contract_award_refs.append(ocid)
        for award in awards:
            suppliers = award.get("suppliers", [])
            if isinstance(suppliers, list):
                for supplier in suppliers:
                    if (isinstance(supplier, dict)
                            and supplier.get("id")
                            and supplier["id"] not in party_ids):
                        supplier_not_in_parties.append(ocid)

    total = len(p_ids)
    one = release_counts[1]
    multi = total - one
    checks = {
        "processes": total,
        "releases": release_count,
        "histories_with_one_release": one,
        "histories_with_multiple_releases": multi,
    }
    if (any(manifest.get(k) != v for k, v in checks.items())
            or audit.get("processes_ready") != total
            or audit.get("releases_ready") != release_count
            or audit.get("processes_compiled_run_1") != total
            or audit.get("processes_compiled_run_2") != total
            or audit.get("histories_with_one_release") != one
            or audit.get("histories_with_multiple_releases") != multi):
        raise ValueError("Export counts differ from audit or manifest")

    observations = {
        "one_release_processes_with_update_or_cancellation_tags": update_only_single,
        "compiled_processes_missing_top_level_buyer": len(buyer_missing),
        "buyer_role_present_when_top_level_buyer_missing":
            buyer_role_without_top_level_buyer,
        "contracts_with_unresolved_award_reference": len(orphan_contract_award_refs),
        "compiled_processes_without_top_level_tender_classification_id":
            tender_classification_missing,
        "buyer_id_not_in_parties": len(buyer_not_in_parties),
        "award_supplier_id_not_in_parties": len(supplier_not_in_parties),
    }
    samples = {
        "missing_buyer_ocids": buyer_missing[:10],
        "unresolved_award_reference_ocids": sorted(set(orphan_contract_award_refs))[:10],
        "buyer_not_in_parties_ocids": buyer_not_in_parties[:10],
    }
    return {
        "status": "INTEGRITY_PASS_WITH_QUALITY_OBSERVATIONS"
                  if any(observations.values()) else "INTEGRITY_PASS",
        "mode": "offline-read-only",
        "manifest_sha256": sha(blobs["manifest.json"]),
        "compiled_sha256": manifest["compiled_sha256"],
        "prepared_sha256": manifest["prepared_sha256"],
        **checks,
        "release_count_distribution": {str(k): v for k, v in sorted(release_counts.items())},
        "observations": observations,
        "samples": samples,
        "note": "Integrity checks passed, but missing buyer, classification and "
                "award references are quality observations, not proved compiler errors. "
                "Observed update windows do not establish complete histories. "
                "The script never writes files or accesses the network.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-dir", type=Path,
                        default=Path("local_sources") / "reconstructed"
                        / "observed-processes-1")
    args = parser.parse_args()
    try:
        print(json.dumps(validate_export(args.export_dir), indent=2))
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Observed export validation failed: {exc}\n")


if __name__ == "__main__":
    main()
