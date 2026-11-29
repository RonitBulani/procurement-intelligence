"""Dataset-wide semantic screening; no source, warehouse or output writes."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.audit_consolidated_ocds_semantics import (
    audit_snapshot, process_signals, sha, strict_json,
)


def simple_snapshot(root):
    first = {"ocid": "ocds-test-1", "id": "a", "tag": ["tender"],
             "buyer": {"id": "buyer-1"}}
    second = {"ocid": "ocds-test-1", "id": "b", "tag": ["tenderUpdate"],
              "buyer": {"id": "buyer-2"}}
    prepared = [{"ocid": "ocds-test-1", "releases": [first, second]}]
    compiled = [{"ocid": "ocds-test-1", "compiled_release": {
        "ocid": "ocds-test-1", "tender": {
            "status": "active", "value": {"amount": 100, "amountGross": 125,
                                        "currency": "GBP"},
            "lots": [{"id": "1", "value": {"amount": 100, "amountGross": 125,
                                             "currency": "GBP"}}],
        },
        "awards": [{"id": "x", "status": "pending"}],
    }}]
    provenance = [{"ocid": "ocds-test-1", "semantic_review_flags": ["x"]}]
    previous = [{"ocid": "ocds-test-1", "flags": ["x"]}]
    audit = {"status": "P0_P1_CONSOLIDATION_VALIDATED",
             "combined_release_versions": 2}
    payloads = {"prepared-processes.json": prepared,
                "compiled-processes.json": compiled,
                "process-provenance.json": provenance,
                "semantic-review.json": previous,
                "consolidation-audit.json": audit}
    blobs = {name: (json.dumps(content, sort_keys=True) + '\n').encode()
             for name, content in payloads.items()}
    manifest = {"status": "P0_P1_CONSOLIDATED_OBSERVED_HISTORY_EXPORT",
                "all_processes": 1, "releases": 2,
                "p0_processes": 0, "p1_processes": 1,
                "compiled_sha256": sha(blobs["compiled-processes.json"]),
                "file_sha256": {name: sha(raw) for name, raw in blobs.items()}}
    blobs["manifest.json"] = (json.dumps(manifest, sort_keys=True) + '\n').encode()
    for name, raw in blobs.items():
        (root / name).write_bytes(raw)


class SemanticSnapshotTests(unittest.TestCase):
    def test_currency_and_unusual_ratio_are_flags_not_fixes(self):
        releases = [{"buyer": {"id": "a"}}, {"buyer": {"id": "b"}}]
        compiled = {"tender": {"value": {"amount": 100, "amountGross": 125,
                                         "currency": "GBP"},
                               "lots": [{"id": "1", "value": {
                                   "amount": 100, "amountGross": 125,
                                   "currency": "AED"}}]}}
        flags = process_signals(releases, compiled)
        self.assertIn("tender_lot_currency_mismatch", flags)
        self.assertIn("gross_to_net_ratio_above_1_21_review", flags)
        self.assertIn("historically_multiple_buyer_identifiers", flags)
        self.assertNotIn("tender_net_equals_lot_net_sum_do_not_double_count", flags)

    def test_lot_values_are_not_added_as_spending(self):
        compiled = {"tender": {"value": {"amount": 100, "currency": "GBP"},
                               "lots": [{"value": {"amount": 40, "currency": "GBP"}},
                                        {"value": {"amount": 60, "currency": "GBP"}}]}}
        self.assertIn("tender_net_equals_lot_net_sum_do_not_double_count",
                      process_signals([], compiled))

    def test_pending_zero_and_cancelled_lot_require_review(self):
        compiled = {"tender": {"lots": [{"id": "a", "status": "cancelled"}]},
                    "awards": [{"id": "1", "status": "pending",
                                "value": {"amount": 0}},
                               {"id": "2", "status": "active", "relatedLots": ["a"]}],
                    "contracts": [{"amendments": [{"id": "x"}]}]}
        flags = process_signals([], compiled)
        for expected in ("pending_award_requires_review",
                         "published_zero_award_value_review",
                         "active_award_and_cancelled_lot_review",
                         "contract_amendment_value_not_incremental_spend"):
            self.assertIn(expected, flags)

    def test_strict_json_rejects_overflow_and_infinity(self):
        for raw in (b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1e9999}'):
            with self.assertRaises((ValueError, OverflowError)):
                strict_json(raw)

    def test_successful_inventory_read_only_and_hash_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            simple_snapshot(root)
            before = {p.name: sha(p.read_bytes()) for p in root.iterdir()}
            output = audit_snapshot(root)
            self.assertEqual(output["status"], "CONSOLIDATED_SEMANTIC_INVENTORY_PASS")
            self.assertEqual(output["processes"], 1)
            self.assertEqual(output["release_versions"], 2)
            self.assertEqual(output["prior_targeted_semantic_review_processes"], 1)
            self.assertEqual(output["signal_counts_by_distinct_process"][
                "gross_to_net_ratio_above_1_21_review"], 1)
            self.assertEqual(before, {p.name: sha(p.read_bytes()) for p in root.iterdir()})

    def test_tampered_compiled_checksum_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            simple_snapshot(root)
            path = root / "compiled-processes.json"
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "Manifest SHA mismatch"):
                audit_snapshot(root)

    def test_duplicate_release_identity_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            simple_snapshot(root)
            path = root / "prepared-processes.json"
            rows = json.loads(path.read_bytes())
            rows[0]["releases"][1]["id"] = "a"
            raw = (json.dumps(rows, sort_keys=True) + '\n').encode()
            path.write_bytes(raw)
            manifest = root / "manifest.json"
            meta = json.loads(manifest.read_bytes())
            meta["file_sha256"][path.name] = sha(raw)
            manifest.write_bytes((json.dumps(meta, sort_keys=True) + '\n').encode())
            with self.assertRaisesRegex(ValueError, "Duplicate or foreign release"):
                audit_snapshot(root)


if __name__ == "__main__":
    unittest.main()
