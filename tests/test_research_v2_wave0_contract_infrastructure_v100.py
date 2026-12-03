import unittest
import sys
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from signalforge.research.v2 import (
    CARDINALITIES,
    TIMING_CLASSES,
    EvidenceEnvelope,
    canonical_semantic_hash,
    predictor_eligible,
    structure_hash,
    validate_envelope,
    validate_grain,
    validate_no_fuzzy_join,
    validate_relationship,
    validate_schema_evolution,
    value_parity,
)


class Wave0ContractTests(unittest.TestCase):
    def test_frozen_sets(self):
        self.assertEqual(len(TIMING_CLASSES), 8)
        self.assertEqual(len(CARDINALITIES), 3)

    def test_predictor_eligibility_requires_supported_availability(self):
        cutoff = datetime(2026, 9, 23, 16, tzinfo=timezone.utc)
        self.assertTrue(predictor_eligible(datetime(2026, 9, 23, 15, tzinfo=timezone.utc), cutoff))
        self.assertFalse(predictor_eligible(datetime(2026, 9, 23, 17, tzinfo=timezone.utc), cutoff))
        self.assertFalse(predictor_eligible(None, cutoff))

    def test_hash_and_structure_determinism(self):
        payload = {"b": 2, "a": 1}
        self.assertEqual(canonical_semantic_hash(payload), canonical_semantic_hash({"a": 1, "b": 2}))
        legs = [{"right": "call", "side": "long", "strike": 100, "expiration": "2026-10-01", "quantity": 1, "multiplier": 100}]
        self.assertEqual(structure_hash(legs, "SPY"), structure_hash(legs, "SPY"))
        self.assertNotEqual(structure_hash(legs, "SPY"), structure_hash([{**legs[0], "strike": 101}], "SPY"))

    def test_contract_validators(self):
        self.assertEqual(validate_grain(["id"], [{"id": "x"}]), [])
        self.assertTrue(validate_grain(["id"], [{}]))
        self.assertEqual(validate_relationship([{"id": 1}], [{"id": 1}], ["id"], "one_to_one"), [])
        self.assertTrue(validate_relationship([{"id": 1}, {"id": 1}], [{"id": 1}], ["id"], "one_to_one"))
        self.assertTrue(validate_no_fuzzy_join({"same_date": True}))
        self.assertTrue(validate_schema_evolution(2, 2, "identity"))
        self.assertEqual(validate_schema_evolution(2, 3, "identity"), [])

    def test_envelope_and_value_parity(self):
        envelope = EvidenceEnvelope(
            artifact_type="test", schema_version="2.0.0", producer="test", producer_version="1",
            source_artifacts=("source.json",), source_shas=("a" * 64,), predecessor_authority=("root",),
            physical_sha256="b" * 64, semantic_hash="c" * 64, native_grain=("id",), row_count=1,
            decision_date_min="2026-09-23", decision_date_max="2026-09-23", event_timestamp="2026-09-23T15:00:00Z",
            availability_timestamp="2026-09-23T15:30:00Z", timing_class="DECISION_TIME", predictor_eligible=True,
            lineage=(("id", "x"),),
        )
        self.assertEqual(validate_envelope(envelope), [])
        self.assertEqual(value_parity([{"id": "x", "pnl": 1}], [{"id": "x", "pnl": 1}], ["pnl"]), [])
        self.assertTrue(value_parity([{"id": "x", "pnl": 1}], [{"id": "x", "pnl": 2}], ["pnl"]))


if __name__ == "__main__":
    unittest.main()
