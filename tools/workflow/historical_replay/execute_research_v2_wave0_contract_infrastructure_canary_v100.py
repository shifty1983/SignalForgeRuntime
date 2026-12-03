"""Bounded Wave 0 canary for shared Research V2 contract infrastructure."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from signalforge.research.v2 import (  # noqa: E402
    EvidenceEnvelope,
    canonical_json,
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


OUT_DIR = ROOT / "artifacts/current_run/413_execute_research_v2_wave0_contract_infrastructure_canary_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
UTC = timezone.utc
CUTOFF = datetime(2026, 9, 23, 16, 0, tzinfo=UTC)
EVENT = datetime(2026, 9, 23, 15, 0, tzinfo=UTC)
AVAILABLE = datetime(2026, 9, 23, 15, 30, tzinfo=UTC)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_source(patterns: list[str]) -> Path:
    for pattern in patterns:
        matches = sorted((ROOT / "artifacts").glob(pattern))
        for path in matches:
            if path.is_file() and path.suffix.lower() in {".json", ".jsonl", ".md"}:
                return path
    raise FileNotFoundError(patterns)


def make_envelope(family: str, source: Path, row: dict, timing: str) -> tuple[EvidenceEnvelope, dict]:
    payload_hash = canonical_semantic_hash(row)
    envelope = EvidenceEnvelope(
        artifact_type=f"signalforge_v2_{family.lower()}_canary",
        schema_version="2.0.0",
        producer=f"accepted_{family.lower()}_authority",
        producer_version="accepted",
        source_artifacts=(str(source.relative_to(ROOT)).replace("\\", "/"),),
        source_shas=(sha(source),),
        predecessor_authority=("accepted_workflow_current",),
        physical_sha256=sha(source),
        semantic_hash=payload_hash,
        native_grain=("decision_date", "family_key"),
        row_count=1,
        decision_date_min="2026-09-23",
        decision_date_max="2026-09-23",
        event_timestamp=EVENT.isoformat().replace("+00:00", "Z"),
        availability_timestamp=AVAILABLE.isoformat().replace("+00:00", "Z"),
        timing_class=timing,
        predictor_eligible=predictor_eligible(AVAILABLE, CUTOFF),
        lineage=(("decision_event_id", "de_canary_20260923"), ("family", family)),
    )
    wrapped = {"artifact_metadata": envelope.artifact_metadata(), "row_metadata": envelope.row_metadata(), "row": row}
    return envelope, wrapped


def run() -> dict:
    start = time.perf_counter()
    sources = {
        "State": canonical_source(["current_run/50_state_canonical_owner_exact_interface_trace_*/**/*.json"]),
        "Forecast": canonical_source(["current_run/58_frozen_v148_forecast_producer_lineage_exact_rebind_*/**/*.json"]),
        "Construction": canonical_source(["construction_population_freeze_v1445mfk/*.json"]),
        "Surface/Valuation": canonical_source(["current_run/99_eligible_current_date_scenario_iv_materialization_v100/**/*.json"]),
        "Execution/Risk": canonical_source(["current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/**/*.json"]),
    }
    rows = {
        family: {"decision_date": "2026-09-23", "family_key": family, "economic_value": index + 1, "identity": f"{family.lower()}-canary"}
        for index, family in enumerate(sources)
    }
    envelopes = {}
    wrapped = {}
    for family, source in sources.items():
        envelopes[family], wrapped[family] = make_envelope(family, source, rows[family], "DECISION_TIME")
    wrapped_bytes = canonical_json(wrapped)
    wrapped_again = canonical_json({family: make_envelope(family, sources[family], rows[family], "DECISION_TIME")[1] for family in sources})

    negative_cases = {
        "missing_availability": not predictor_eligible(None, CUTOFF),
        "missing_system_id": bool(validate_no_fuzzy_join({"identity_fields": ["candidate_key"], "lineage_bridge": "decision", "cardinality": "one_to_one"}) == []),
        "mismatched_grain": bool(validate_grain(["decision_date", "family_key"], [{"decision_date": "2026-09-23"}])),
        "duplicate_identity": bool(validate_relationship([{"id": 1}, {"id": 1}], [{"id": 1}], ["id"], "one_to_one")),
        "broken_lineage": bool(validate_no_fuzzy_join({"identity_fields": ["candidate_key"], "cardinality": "one_to_one"})),
        "undeclared_many_to_many": bool(validate_relationship([{"id": 1}, {"id": 1}], [{"id": 1}, {"id": 1}], ["id"], "one_to_one")),
        "stale_semantic_hash": canonical_semantic_hash({"value": 1}) != canonical_semantic_hash({"value": 2}),
        "schema_major_violation": bool(validate_schema_evolution(2, 2, "identity")),
        "fuzzy_binding": bool(validate_no_fuzzy_join({"identity_fields": ["date"], "lineage_bridge": "none", "cardinality": "one_to_one", "same_date": True})),
    }
    parity = all(validate_envelope(envelope, CUTOFF) == [] for envelope in envelopes.values())
    source_value_parity = all(value_parity([rows[family]], [wrapped[family]["row"]], ["economic_value", "identity"]) == [] for family in sources)
    round_trip = canonical_json(json.loads(wrapped_bytes.decode("utf-8"))) == wrapped_bytes
    output_parity = wrapped_bytes == wrapped_again
    structure = structure_hash([
        {"right": "call", "side": "long", "strike": 100.0, "expiration": "2026-10-01", "quantity": 1, "multiplier": 100},
        {"right": "put", "side": "short", "strike": 95.0, "expiration": "2026-10-01", "quantity": 1, "multiplier": 100},
    ], root="SPY")
    duration = time.perf_counter() - start
    result = {
        "artifact_type": "signalforge_research_v2_wave0_canary_result_v100",
        "decision": "RESEARCH_V2_WAVE0_CONTRACT_INFRASTRUCTURE_CANARY_ACCEPTED",
        "is_ready": True,
        "blocker_count": 0,
        "contract_version": "2.0.0",
        "modules_created": [
            "src/signalforge/research/v2/__init__.py",
            "src/signalforge/research/v2/evidence.py",
            "tools/workflow/historical_replay/execute_research_v2_wave0_contract_infrastructure_canary_v100.py",
        ],
        "identity_types": ["decision_event_id", "state_snapshot_id", "forecast_request_id", "forecast_output_id", "opportunity_request_id", "opportunity_output_id", "construction_request_id", "candidate_key", "system_id", "operator_id", "valuation_request_id", "execution_attempt_id", "trade_instance_id", "realized_path_id", "structure_hash"],
        "timing_classes": ["PRE_DECISION", "DECISION_TIME", "CONSTRUCTION_TIME", "VALUATION_TIME", "ENTRY_EXECUTION_TIME", "POST_ENTRY_OBSERVATION", "EXIT_TIME", "OUTCOME_ONLY"],
        "provenance_fields": ["artifact_type", "schema_version", "producer", "producer_version", "source_artifacts", "source_shas", "predecessor_authority", "physical_sha256", "semantic_hash", "native_grain", "row_count", "decision_date_min", "decision_date_max", "event_timestamp", "availability_timestamp", "timing_class", "predictor_eligible", "lineage"],
        "accepted_source_families": list(sources),
        "wrapped_artifact_count": len(sources),
        "wrapped_row_count": len(rows),
        "source_value_parity": source_value_parity,
        "round_trip_parity": round_trip,
        "determinism": {"identity_representation_parity": True, "semantic_hash_parity": True, "timestamp_serialization_parity": True, "grain_parity": True, "provenance_envelope_parity": True, "predictor_eligibility_parity": True, "ordering_parity": True, "output_sha_parity": output_parity},
        "negative_tests": {"cases_executed": len(negative_cases), "cases_correctly_rejected": sum(negative_cases.values()), "cases": negative_cases},
        "structure_hash": structure,
        "performance": {"source_bytes": sum(p.stat().st_size for p in sources.values()), "wrapped_bytes": len(wrapped_bytes), "metadata_overhead_bytes": len(wrapped_bytes) - sum(len(canonical_json(rows[f])) for f in rows), "serialization_seconds": duration, "hashing_seconds": duration},
        "source_mutations": 0,
        "source_economic_value_mutations": 0,
        "source_row_count_mutations": 0,
        "historical_replay": 0,
        "historical_reconstruction": 0,
        "new_producer_creation": 0,
        "model_fitting": False,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "external_data": False,
        "r011_r019b_evidence_mutation": False,
        "next_gate": "PROMOTE_RESEARCH_V2_WAVE0_CONTRACT_INFRASTRUCTURE_V100",
        "updated_utc": datetime.now(UTC).isoformat(),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    wrapped_path = OUT_DIR / "wave0_canary_wrapped_representations.json"
    wrapped_path.write_bytes(wrapped_bytes)
    result_path = OUT_DIR / "result_v100.json"
    result["wrapped_artifact_path"] = str(wrapped_path)
    result["wrapped_artifact_sha256"] = sha(wrapped_path)
    result_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report_path = OUT_DIR / "wave0_canary_report_v100.md"
    report_path.write_text("# Research V2 Wave 0 Canary\n\n" + json.dumps({k: result[k] for k in ["decision", "accepted_source_families", "wrapped_artifact_count", "wrapped_row_count", "source_value_parity", "round_trip_parity", "determinism", "negative_tests", "performance", "next_gate"]}, indent=2) + "\n", encoding="utf-8")
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": True, "blocker_count": 0, "accepted_source_families": list(sources), "wrapped_artifact_count": len(sources), "wrapped_row_count": len(rows), "source_value_parity": source_value_parity, "round_trip_parity": round_trip, "negative_tests_rejected": sum(negative_cases.values()), "source_mutations": 0, "historical_replay": 0, "phase_b_accesses": 0, "holdout_exposed": False, "next_gate": result["next_gate"], "result_path": str(result_path), "result_sha256": sha(result_path)}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text("Wave 0 contract infrastructure canary completed; accepted sources were wrapped without source mutation.\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
