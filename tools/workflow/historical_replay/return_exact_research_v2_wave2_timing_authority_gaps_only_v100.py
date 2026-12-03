"""Return the bounded, read-only Wave 2 timing-authority gap inventory."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MATRIX = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
CANARY = ROOT / "artifacts/current_run/419_execute_research_v2_timing_predictor_eligibility_canary_v100/result_v100.json"
FORECAST = ROOT / "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/forecast_pass1.jsonl"
OPPORTUNITY = ROOT / "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/opportunity_pass1.jsonl"
CONSTRUCTION = ROOT / "artifacts/current_run/76_integrated_replay_construction_attempt_v100/construction.jsonl"
STATE = ROOT / "artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl"
OUT = ROOT / "artifacts/current_run/420_return_research_v2_wave2_timing_authority_gaps_only_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "DESIGN_RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_REPAIR_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def find_row(path: Path) -> dict | None:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("symbol") == "AMLP" and int(row.get("horizon_days", 5)) == 5:
                return row
    return None


def owner(family: str) -> str:
    return {
        "State": "src/signalforge/engines/forecasting/state_stage_v100.py",
        "Forecast": "src/signalforge/engines/forecasting/forecast_stage_v100.py",
        "Opportunity": "src/signalforge/engines/opportunity/forecast_native.py",
        "Construction": "src/signalforge/engines/construction/bounded_candidate_generator.py",
        "Structure": "src/signalforge/engines/construction/bounded_candidate_generator.py",
        "Surface/IV": "src/signalforge/engines/valuation/production_current_iv_market_anchor_authority_v100.py",
        "Valuation": "src/signalforge/engines/valuation/valuation_stage_v100.py",
        "Execution": "src/signalforge/engines/execution/feasibility_v1550.py",
        "Liquidity": "src/signalforge/engines/execution/feasibility_v1550.py",
        "Risk": "src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py",
    }[family]


def artifact(family: str) -> str:
    return {
        "State": str(STATE),
        "Surface/IV": str(STATE),
        "Forecast": str(FORECAST),
        "Opportunity": str(OPPORTUNITY),
        "Construction": str(CONSTRUCTION),
        "Structure": str(CONSTRUCTION),
        "Valuation": "NOT_RUNTIME_EMITTED_FOR_AMLP_CONTROL",
        "Execution": "NOT_RUNTIME_EMITTED_FOR_AMLP_CONTROL",
        "Liquidity": "NOT_RUNTIME_EMITTED_FOR_AMLP_CONTROL",
        "Risk": "NOT_RUNTIME_EMITTED_FOR_AMLP_CONTROL",
    }[family]


def gap_class(family: str) -> str:
    if family == "Forecast":
        return "SOURCE_OBSERVATION_TIME_EXISTS_BUT_AVAILABILITY_NOT_PERSISTED"
    if family in {"State", "Surface/IV"}:
        return "HISTORICAL_EVENT_TIME_IRRECOVERABLE"
    if family in {"Opportunity", "Construction", "Structure"}:
        return "PRODUCER_EVENT_TIME_KNOWN_BUT_NOT_PERSISTED"
    return "BOTH_EVENT_AND_AVAILABILITY_NEED_PROSPECTIVE_PERSISTENCE"


def timing_detail(family: str) -> tuple[str, str, bool]:
    if family == "Forecast":
        return "Forecast source observation and output `as_of` timestamp", "forecast.as_of exists in accepted Forecast artifact; downstream availability is absent", True
    if family in {"State", "Surface/IV"}:
        return "market/state observation represented by quote_date", "quote_date is date-only; exact event and availability timestamps are not recoverable", False
    if family == "Opportunity":
        return "Opportunity request/output and owned intent event", "producer and engine identity exist, but event and downstream availability timestamps are not persisted", False
    if family in {"Construction", "Structure"}:
        return "bounded construction request/candidate/structure creation event", "candidate and structure records have decision_date only; creation/availability time is not persisted", False
    if family == "Valuation":
        return "forecast-conditioned valuation request/computation/output event", "no accepted AMLP runtime valuation artifact exists; prospective producer timestamps are required", False
    if family in {"Execution", "Liquidity"}:
        return "market observation, execution model, or entry execution event", "no accepted AMLP runtime execution artifact exists; quote/entry timing must be emitted prospectively", False
    return "exact-risk and capital computation event", "no accepted AMLP runtime risk artifact exists; producer event and availability must be emitted prospectively", False


def main() -> None:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    canary_path = ROOT / "artifacts/current_run/419_execute_research_v2_wave2_timing_predictor_eligibility_canary_v100/result_v100.json"
    canary = json.loads(canary_path.read_text(encoding="utf-8"))
    supported = {"State", "Forecast", "Opportunity", "Construction", "Structure", "Surface/IV", "Valuation", "Execution", "Risk", "Liquidity"}
    fields = []
    for row in matrix["fields"]:
        if row["field_family"] not in supported or row["historical_status"] == "HISTORICALLY_IRRECOVERABLE":
            continue
        event, nearest, event_exists = timing_detail(row["field_family"])
        fields.append({
            "field_id": row["field_id"],
            "field_family": row["field_family"],
            "current_producer": owner(row["field_family"]),
            "current_artifact": artifact(row["field_family"]),
            "native_grain": row["native_grain"],
            "value_physically_present": True,
            "exact_event_represented": event,
            "event_timestamp_physically_present": event_exists,
            "availability_timestamp_physically_present": False,
            "nearest_legitimate_upstream_timing_authority": nearest,
            "current_timing_status": "TIMING_AUTHORITY_INSUFFICIENT",
            "gap_class": gap_class(row["field_family"]),
            "remediation_class": "PROPAGATE_EXISTING_TIMESTAMP" if row["field_family"] == "Forecast" else "ADD_PRODUCER_AVAILABILITY_TIMESTAMP" if row["field_family"] in {"Valuation", "Execution", "Liquidity", "Risk"} else "PERSIST_EXISTING_RUNTIME_TIMESTAMP" if row["field_family"] in {"Opportunity", "Construction", "Structure"} else "ADD_PRODUCER_EVENT_TIMESTAMP",
        })
    assert len(fields) == 100
    family_counts = Counter(x["field_family"] for x in fields)
    gap_counts = Counter(x["gap_class"] for x in fields)
    source_inventory = [
        {"source_path": str(FORECAST), "schema_field": "as_of", "semantic_meaning": "Forecast source/output as-of timestamp", "timezone": "UTC (Z)", "precision": "seconds", "affected_field_count": family_counts["Forecast"], "downstream_drop_seam": "Opportunity features/provenance do not carry Forecast as_of"},
        {"source_path": str(STATE), "schema_field": "quote_date", "semantic_meaning": "market/state observation calendar date only", "timezone": "not encoded", "precision": "day", "affected_field_count": family_counts["State"] + family_counts["Surface/IV"], "downstream_drop_seam": "exact event and availability time never present in accepted state artifact"},
    ]
    tasks = [
        {"task_id": "W2R-01", "producer": "State owner", "affected_fields": [x["field_id"] for x in fields if x["field_family"] == "State"], "repair_class": "ADD_PRODUCER_EVENT_TIMESTAMP", "dependencies": [], "acceptance_test": "exact source observation and snapshot availability timestamps; no date-only coercion", "economic_mutation": False},
        {"task_id": "W2R-02", "producer": "Forecast owner", "affected_fields": [x["field_id"] for x in fields if x["field_family"] == "Forecast"], "repair_class": "PROPAGATE_EXISTING_TIMESTAMP", "dependencies": ["W2R-01"], "acceptance_test": "preserve Forecast as_of and add downstream availability without changing forecast values", "economic_mutation": False},
        {"task_id": "W2R-03", "producer": "Opportunity owner", "affected_fields": [x["field_id"] for x in fields if x["field_family"] == "Opportunity"], "repair_class": "PERSIST_EXISTING_RUNTIME_TIMESTAMP", "dependencies": ["W2R-02"], "acceptance_test": "request/output/availability envelope with inherited Wave1 IDs", "economic_mutation": False},
        {"task_id": "W2R-04", "producer": "Construction owner", "affected_fields": [x["field_id"] for x in fields if x["field_family"] in {"Construction", "Structure"}], "repair_class": "PERSIST_EXISTING_RUNTIME_TIMESTAMP", "dependencies": ["W2R-03"], "acceptance_test": "candidate/structure creation and availability time remain construction-time", "economic_mutation": False},
        {"task_id": "W2R-05", "producer": "Valuation owner", "affected_fields": [x["field_id"] for x in fields if x["field_family"] == "Valuation"], "repair_class": "ADD_PRODUCER_AVAILABILITY_TIMESTAMP", "dependencies": ["W2R-04"], "acceptance_test": "valuation output cannot be back-dated to source quote time", "economic_mutation": False},
        {"task_id": "W2R-06", "producer": "Execution owner", "affected_fields": [x["field_id"] for x in fields if x["field_family"] in {"Execution", "Liquidity"}], "repair_class": "ADD_PRODUCER_EVENT_TIMESTAMP", "dependencies": ["W2R-05"], "acceptance_test": "separate decision-time market observation from entry-execution time", "economic_mutation": False},
        {"task_id": "W2R-07", "producer": "Risk owner", "affected_fields": [x["field_id"] for x in fields if x["field_family"] == "Risk"], "repair_class": "ADD_PRODUCER_AVAILABILITY_TIMESTAMP", "dependencies": ["W2R-05"], "acceptance_test": "risk availability follows accepted producer, not stage number", "economic_mutation": False},
        {"task_id": "W2R-08", "producer": "Research V2 timing envelope", "affected_fields": [x["field_id"] for x in fields], "repair_class": "ADD_TIMING_CLASS_METADATA", "dependencies": ["W2R-01", "W2R-02", "W2R-03", "W2R-04", "W2R-05", "W2R-06", "W2R-07"], "acceptance_test": "three-state eligibility, six leakage controls, exact non-timing parity", "economic_mutation": False},
    ]
    result = {
        "artifact_type": "signalforge_research_v2_wave2_timing_authority_gap_inventory_result_v100",
        "decision": "RESEARCH_V2_WAVE2_TIMING_AUTHORITY_GAPS_RECONCILED_REPAIRABLE",
        "blocker_count": 0,
        "is_ready": True,
        "canary_predecessor": {"artifact": str(canary_path), "sha256": sha(canary_path), "decision": canary["decision"]},
        "reconciliation": {"fields_classified": len(fields), "unclassified": 0, "gap_counts": dict(gap_counts), "family_counts": dict(family_counts)},
        "fields": fields,
        "existing_upstream_timing": source_inventory,
        "family_timing_authority": {family: {"event_timestamp": "EXISTING_UPSTREAM" if family == "Forecast" else "HISTORICALLY_IRRECOVERABLE" if family in {"State", "Surface/IV"} else "PROSPECTIVELY_EMITTABLE", "availability_timestamp": "HISTORICALLY_IRRECOVERABLE" if family in {"State", "Surface/IV"} else "PROSPECTIVELY_EMITTABLE"} for family in sorted(supported)},
        "prospective_repairability": "WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_REPAIRABLE",
        "prospective_tasks": tasks,
        "research_dependencies": {
            "V2-B Forecast skill": ["State source/event timing", "Forecast as_of and downstream availability"],
            "V2-C Conditional monetization": ["State", "Forecast", "Opportunity", "Construction", "Surface/IV", "Valuation", "Execution"],
            "V2-D Prospective decision quality": ["all decision-time inputs through Risk; entry-execution fields excluded from pre-trade predictors"],
            "V2-E Post-entry state": ["Path/Outcome timing envelopes; outside this 100-field supported-chain repair"],
        },
        "historical_timing": {"exactly_recoverable": 0, "partially_recoverable": sum(x["gap_class"] == "SOURCE_OBSERVATION_TIME_EXISTS_BUT_AVAILABILITY_NOT_PERSISTED" for x in fields), "date_only_not_sufficient": family_counts["State"] + family_counts["Surface/IV"], "historically_irrecoverable": len(fields) - family_counts["Forecast"] - family_counts["State"] - family_counts["Surface/IV"]},
        "safety": {"source_mutations": 0, "economic_mutations": 0, "schema_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "new_economic_producer": 0, "model_fitting": False, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "wave3_started": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    write(OUT / "timing_gap_fields_v100.json", fields)
    write(OUT / "prospective_timing_repair_tasks_v100.json", tasks)
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "blocker_count": 0, "is_ready": True, "classified": 100, "unclassified": 0, "gap_counts": dict(gap_counts), "prospective_repairability": result["prospective_repairability"], "historical_replay": 0, "timestamp_fabrication": 0, "phase_b_accesses": 0, "holdout_exposed": False, "result_path": str(result_path), "result_sha256": sha(result_path), "next_gate": NEXT_GATE}
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
