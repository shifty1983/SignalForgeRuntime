import hashlib
from pathlib import Path

from signalforge.research.v2.provenance import ProvenanceEnvelope, validate_provenance


def test_provenance_validator_fails_closed_on_missing_source_sha() -> None:
    source = Path(__file__).resolve()
    envelope = ProvenanceEnvelope(
        provenance_schema_version="3.0.0",
        producer="Forecast",
        producer_version="1",
        schema_version="2.1.0",
        native_grain=("symbol",),
        physical_source_refs=({"source_role": "forecast", "path": str(source), "sha256": ""},),
        predecessor_ids=(),
        output_identity={"id": "forecast:1"},
        authority_class="COMPLETE",
        timing_authority_class="DECISION_TIME",
        semantic_payload={"value": 1},
        semantic_hash="0" * 64,
    )
    assert "missing_physical_source_sha" in validate_provenance(envelope, source.parents[3])


def test_provenance_canonical_source_and_predecessor_order_is_stable() -> None:
    source = Path(__file__).resolve()
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    kwargs = dict(
        provenance_schema_version="3.0.0", producer="Forecast", producer_version="1", schema_version="2.1.0",
        native_grain=("symbol",), physical_source_refs=({"source_role": "forecast", "path": str(source), "sha256": source_sha},),
        output_identity={"id": "forecast:1"}, authority_class="COMPLETE", timing_authority_class="DECISION_TIME",
        semantic_payload={"value": 1}, row_count=1,
    )
    first = ProvenanceEnvelope(predecessor_ids=({"source_role": "a", "identity": "a", "semantic_hash": "1" * 64}, {"source_role": "b", "identity": "b", "semantic_hash": "2" * 64}), semantic_hash="", **kwargs)
    second = ProvenanceEnvelope(predecessor_ids=tuple(reversed(first.predecessor_ids)), semantic_hash="", **kwargs)
    assert first.canonical_bytes() == second.canonical_bytes()
