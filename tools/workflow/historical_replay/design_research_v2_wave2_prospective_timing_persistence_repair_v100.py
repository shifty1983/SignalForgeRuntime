"""Freeze the eight-task prospective Wave 2 timing persistence repair plan."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GAPS = ROOT / "artifacts/current_run/420_return_research_v2_wave2_timing_authority_gaps_only_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/421_design_research_v2_wave2_prospective_timing_persistence_repair_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "EXECUTE_RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_REPAIR_CANARY_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    gaps = json.loads(GAPS.read_text(encoding="utf-8"))
    fields = gaps["fields"]
    by_family = {}
    for family in {x["field_family"] for x in fields}:
        by_family[family] = [x["field_id"] for x in fields if x["field_family"] == family]
    tasks = [
        {
            "task_id": "W2P-01",
            "producer_family": "State timing envelope",
            "module_function": "src/signalforge/engines/forecasting/state_stage_v100.py:run_state_stage",
            "affected_field_ids": by_family["State"],
            "gap_classes_resolved": ["HISTORICAL_EVENT_TIME_IRRECOVERABLE", "BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"],
            "event_timestamp_authority": "exact source observation timestamp from the accepted State input; snapshot creation event from the State producer; never decision_date or quote_date alone",
            "availability_timestamp_authority": "State producer output availability event, persisted at row emission",
            "timing_level": "ROW_LEVEL_REQUIRED",
            "schema_additions": ["event_timestamp", "availability_timestamp", "timing_class", "decision_event_id", "decision_cutoff_ref", "predictor_eligibility_state"],
            "dependencies": [],
            "acceptance_tests": ["exact timezone-aware source/snapshot timestamps", "date-only historical rows remain insufficient", "non-timing State values and grain unchanged"],
            "economic_mutation_allowed": False,
        },
        {
            "task_id": "W2P-02",
            "producer_family": "Forecast as_of propagation",
            "module_function": "src/signalforge/engines/forecasting/forecast_stage_v100.py:run_forecast_stage",
            "affected_field_ids": by_family["Forecast"],
            "gap_classes_resolved": ["SOURCE_OBSERVATION_TIME_EXISTS_BUT_AVAILABILITY_NOT_PERSISTED", "BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"],
            "event_timestamp_authority": "existing Forecast `as_of` UTC timestamp for source/output timing; preserve without recomputation or replacement",
            "availability_timestamp_authority": "Forecast output emission to downstream Opportunity, distinct from source `as_of`",
            "timing_level": "ROW_LEVEL_REQUIRED",
            "schema_additions": ["event_timestamp=forecast.as_of", "availability_timestamp", "timing_class", "decision_event_id", "decision_cutoff_ref", "predictor_eligibility_state"],
            "dependencies": ["W2P-01"],
            "acceptance_tests": ["as_of byte/value parity", "downstream availability is not back-dated", "horizon rows retain exact existing values and grain"],
            "economic_mutation_allowed": False,
        },
        {
            "task_id": "W2P-03",
            "producer_family": "Opportunity request/output timing",
            "module_function": "src/signalforge/engines/opportunity/forecast_native.py:ForecastNativeOpportunityEngine.run",
            "affected_field_ids": by_family["Opportunity"],
            "gap_classes_resolved": ["PRODUCER_EVENT_TIME_KNOWN_BUT_NOT_PERSISTED", "BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"],
            "event_timestamp_authority": "Opportunity request and output computation events emitted by the Opportunity producer",
            "availability_timestamp_authority": "Opportunity output completion before Construction consumption",
            "timing_level": "ROW_LEVEL_REQUIRED",
            "schema_additions": ["request_event_timestamp", "event_timestamp", "availability_timestamp", "timing_class", "decision_event_id", "forecast_output_id", "decision_cutoff_ref", "predictor_eligibility_state"],
            "dependencies": ["W2P-02"],
            "acceptance_tests": ["request/output ordering", "availability precedes Construction consumption", "historical intent remains unrecoverable"],
            "economic_mutation_allowed": False,
        },
        {
            "task_id": "W2P-04",
            "producer_family": "Construction/candidate timing",
            "module_function": "src/signalforge/engines/construction/bounded_candidate_generator.py:generate_bounded_candidates and _emit_candidate",
            "affected_field_ids": by_family["Construction"] + by_family["Structure"],
            "gap_classes_resolved": ["PRODUCER_EVENT_TIME_KNOWN_BUT_NOT_PERSISTED", "BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"],
            "event_timestamp_authority": "Construction request and candidate/structure creation event at the bounded generator owner",
            "availability_timestamp_authority": "candidate/structure emission completion after validation; never Forecast time",
            "timing_level": "ROW_LEVEL_REQUIRED",
            "schema_additions": ["construction_request_event_timestamp", "candidate_creation_event_timestamp", "availability_timestamp", "timing_class", "decision_event_id", "candidate_key", "structure_hash", "decision_cutoff_ref", "predictor_eligibility_state"],
            "dependencies": ["W2P-03"],
            "acceptance_tests": ["creation time is Construction-time", "Wave1 identity and structure hash unchanged", "candidate population and ordering unchanged"],
            "economic_mutation_allowed": False,
        },
        {
            "task_id": "W2P-05",
            "producer_family": "Surface/IV timing",
            "module_function": "src/signalforge/engines/valuation/production_current_iv_market_anchor_authority_v100.py:resolve_current_iv_market_anchor",
            "affected_field_ids": by_family["Surface/IV"],
            "gap_classes_resolved": ["HISTORICAL_EVENT_TIME_IRRECOVERABLE", "BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"],
            "event_timestamp_authority": "exact market observation timestamp from the accepted quote/surface source; historical quote_date remains date-only",
            "availability_timestamp_authority": "surface snapshot materialization/completion before Valuation",
            "timing_level": "ROW_LEVEL_REQUIRED",
            "schema_additions": ["market_observation_timestamp", "surface_snapshot_timestamp", "availability_timestamp", "timing_class", "surface_snapshot_id", "decision_cutoff_ref", "predictor_eligibility_state"],
            "dependencies": ["W2P-01", "W2P-04"],
            "acceptance_tests": ["no same-day eligibility assumption", "no IV recomputation", "historical date-only authority remains insufficient"],
            "economic_mutation_allowed": False,
        },
        {
            "task_id": "W2P-06",
            "producer_family": "Valuation timing",
            "module_function": "src/signalforge/engines/valuation/valuation_stage_v100.py:run_valuation_stage",
            "affected_field_ids": by_family["Valuation"],
            "gap_classes_resolved": ["BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"],
            "event_timestamp_authority": "valuation request and computation event at the forecast-conditioned valuation owner",
            "availability_timestamp_authority": "valuation output emission after all required surface/scenario inputs; not source quote time",
            "timing_level": "ROW_LEVEL_REQUIRED",
            "schema_additions": ["valuation_request_event_timestamp", "event_timestamp", "availability_timestamp", "timing_class", "valuation_request_id", "decision_cutoff_ref", "predictor_eligibility_state"],
            "dependencies": ["W2P-05"],
            "acceptance_tests": ["VALUTION_TIME classification", "derived availability >= max(input availability, producer output event)", "valuation values unchanged"],
            "economic_mutation_allowed": False,
        },
        {
            "task_id": "W2P-07",
            "producer_family": "Execution timing",
            "module_function": "src/signalforge/engines/execution/feasibility_v1550.py:QuotedTouchExecutionFeasibilityEngine",
            "affected_field_ids": by_family["Execution"] + by_family["Liquidity"],
            "gap_classes_resolved": ["PRODUCER_EVENT_TIME_KNOWN_BUT_NOT_PERSISTED", "BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"],
            "event_timestamp_authority": "market quote observation and execution-attempt event timestamps from the execution source",
            "availability_timestamp_authority": "quote/model output availability; entry-execution-only fields remain ineligible pre-trade",
            "timing_level": "ROW_LEVEL_REQUIRED",
            "schema_additions": ["quote_timestamp", "execution_attempt_event_timestamp", "availability_timestamp", "timing_class", "decision_cutoff_ref", "predictor_eligibility_state"],
            "dependencies": ["W2P-05", "W2P-06"],
            "acceptance_tests": ["decision-time versus ENTRY_EXECUTION_TIME separation", "entry-execution-only eligible count zero", "execution economics unchanged"],
            "economic_mutation_allowed": False,
        },
        {
            "task_id": "W2P-08",
            "producer_family": "Risk timing",
            "module_function": "src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py:derive",
            "affected_field_ids": by_family["Risk"],
            "gap_classes_resolved": ["BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"],
            "event_timestamp_authority": "exact-risk computation event at the Risk producer",
            "availability_timestamp_authority": "Risk output emission after accepted valuation/structure inputs; never inferred from stage numbering",
            "timing_level": "ROW_LEVEL_REQUIRED",
            "schema_additions": ["risk_computation_event_timestamp", "availability_timestamp", "timing_class", "decision_cutoff_ref", "predictor_eligibility_state"],
            "dependencies": ["W2P-06", "W2P-07"],
            "acceptance_tests": ["availability follows accepted Risk producer", "derived availability lower-bound rule", "risk values and capital semantics unchanged"],
            "economic_mutation_allowed": False,
        },
    ]
    assert len(tasks) == 8
    assert sum(len(x["affected_field_ids"]) for x in tasks) == 100
    result = {
        "artifact_type": "signalforge_research_v2_wave2_prospective_timing_persistence_repair_design_result_v100",
        "decision": "RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_REPAIR_V100_DESIGNED",
        "blocker_count": 0,
        "is_ready": True,
        "predecessor": {"artifact": str(GAPS), "sha256": sha(GAPS), "decision": gaps["decision"]},
        "fields_reconciled": 100,
        "unclassified": 0,
        "tasks": tasks,
        "frozen_rules": {
            "derived_availability_timestamp": "availability_timestamp >= max(required input availability timestamps, producer output availability event)",
            "predictor_eligibility": "availability_timestamp <= decision_cutoff",
            "unknown_timing": "TIMING_AUTHORITY_INSUFFICIENT; never eligible",
            "forecast_as_of": "propagate existing authoritative UTC timestamp exactly; do not recompute or replace",
            "historical_date_only": "insufficient; no exact timestamp fabrication or backfill",
        },
        "canary_design": {
            "control": "AMLP|2026-07-10|horizon_5",
            "required_proofs": ["propagated authoritative Forecast as_of", "new producer event timestamp", "new producer availability timestamp", "one ELIGIBLE field", "one NOT_ELIGIBLE field", "one TIMING_AUTHORITY_INSUFFICIENT historical/date-only field", "6/6 leakage controls rejected", "economic/source mismatches 0"],
            "execution_started": False,
        },
        "schema": {"timing_metadata_only": True, "economic_semantics_changed": False, "native_grain_changed": False, "identity_changed": False, "version_plan": "additive Wave2 timing envelope; no economic producer replacement"},
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "timestamp_fabrication": 0, "historical_replay": 0, "historical_reconstruction": 0, "new_economic_producer": 0, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "wave3_started": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    write(OUT / "prospective_timing_repair_tasks_v100.json", tasks)
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "blocker_count": 0, "is_ready": True, "fields_reconciled": 100, "unclassified": 0, "task_count": 8, "economic_mutations": 0, "schema_only": True, "historical_replay": 0, "phase_b_accesses": 0, "holdout_exposed": False, "wave3_started": False, "result_path": str(result_path), "result_sha256": sha(result_path), "next_gate": NEXT_GATE}
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
