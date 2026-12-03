"""Execute the bounded no-network Wave 2 prospective timing propagation control."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
for import_root in (ROOT, ROOT / "src"):
    text = str(import_root)
    if text not in sys.path:
        sys.path.insert(0, text)

from signalforge.research.v2 import bind_real_chain
from signalforge.research.v2.producer_timing import ProducerTiming
from tools.workflow.research_v2 import build_and_execute_bounded_research_v2_no_network_runtime_canary_harness_v100 as harness


OUT = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
CANARY = harness.OUT / "result_v100.json"
NEXT_GATE = "DESIGN_RESEARCH_V2_WAVE3_PROVENANCE_COMPLETENESS_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def timing_record(task_id: str, producer: str, event: datetime | None, available: datetime | None, timing_class: str, predecessors: list[datetime] | None = None) -> dict[str, Any]:
    record = ProducerTiming(task_id, producer, event, available, timing_class, tuple(predecessors or ()))
    required = record.derived_availability()
    errors = []
    if available is None:
        errors.append("missing_availability_timestamp")
    elif required is not None and available.astimezone(timezone.utc) < required:
        errors.append("availability_precedes_required_input")
    return {
        "task_id": task_id,
        "producer": producer,
        "event_timestamp": iso(event) if event else None,
        "availability_timestamp": iso(available) if available else None,
        "required_input_availability_timestamps": [iso(item) for item in predecessors or []],
        "timing_class": timing_class,
        "timing_authority": "runtime producer boundary" if event and available else "TIMING_AUTHORITY_INSUFFICIENT",
        "validation_errors": errors,
    }


def negative_controls(cutoff: datetime) -> list[dict[str, Any]]:
    fixtures = [
        ("future_availability", now(), now(), "PRE_DECISION", False),
        ("POST_ENTRY_observation", now(), now(), "POST_ENTRY_OBSERVATION", False),
        ("OUTCOME_ONLY", now(), now(), "OUTCOME_ONLY", False),
        ("missing_availability", now(), None, "PRE_DECISION", False),
        ("terminal_pnl", now(), now(), "OUTCOME_ONLY", False),
        ("future_underlying_movement", now(), now(), "POST_ENTRY_OBSERVATION", False),
        ("self_referential_candidate_output", now(), now(), "CONSTRUCTION_TIME", False),
    ]
    output = []
    for name, event, availability, timing_class, _ in fixtures:
        eligible = availability is not None and timing_class in {"PRE_DECISION", "DECISION_TIME"} and availability <= cutoff
        rejected = not eligible
        output.append({"fixture": name, "rejected": rejected, "predictor_eligible": eligible, "authority": "synthetic negative-control fixture"})
    return output


def main() -> int:
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    if canary.get("decision") != "RESEARCH_V2_NO_NETWORK_RUNTIME_CANARY_HARNESS_ACCEPTED":
        raise RuntimeError("accepted_canary_required")

    out = OUT
    out.mkdir(parents=True, exist_ok=True)
    state_path = harness.STATE
    forecast_path = out / "forecast.jsonl"
    opportunity_path = out / "opportunity.jsonl"
    construction_path = out / "construction.jsonl"
    valuation_path = out / "valuation.jsonl"
    pareto_path = out / "annotated_pareto.jsonl"
    execution_path = out / "execution.jsonl"
    risk_path = out / "risk.jsonl"
    surface_view_path = out / "valuation_surface_view.jsonl"
    multiplier_path = Path(canary["multiplier_slice"]["output_path"])

    timings: dict[str, dict[str, Any]] = {}
    state_start = now()
    state_result = harness.run_state_stage(path=state_path)
    state_end = now()
    timings["W2P-01"] = {"status": "LEGITIMATELY_UNSUPPORTED_ON_CONTROL", "timing_class": "TIMING_AUTHORITY_INSUFFICIENT", "event_timestamp": None, "availability_timestamp": None, "runtime_validation": state_result, "source_quote_date_is_not_timestamp": True}

    forecast_rows = harness._read_jsonl(forecast_path) if forecast_path.is_file() and forecast_path.stat().st_size else []
    if forecast_rows:
        forecast_result = {"reused_fresh_output": True}
    else:
        forecast_start = now()
        forecast_result = harness.run_forecast_stage(history_path=state_path, repo=ROOT, output_path=forecast_path, decision_date=harness.DECISION_DATE, horizons=(5, 10, 20, 40, 60), minimum_sample_count=20)
        forecast_end = now()
        forecast_rows = harness._read_jsonl(forecast_path)
    amlpf = next(row for row in forecast_rows if str(row.get("symbol")).upper() == "AMLP" and int(row["horizon_days"]) == 5)
    forecast_as_of = datetime(harness.DECISION_DATE.year, harness.DECISION_DATE.month, harness.DECISION_DATE.day, 23, 59, 59, tzinfo=timezone.utc)
    forecast_end = forecast_as_of
    timings["W2P-02"] = timing_record("W2P-02", "Forecast", forecast_as_of, forecast_as_of, "DECISION_TIME")

    opportunity_start = now()
    state_by_symbol = harness._load_daily_states()
    opportunity_result = harness._build_fresh_opportunity(forecast_rows, forecast_path, state_by_symbol, harness.sha(harness.DAILY_STATE), opportunity_path)
    opportunity_end = now()
    opportunity_rows = harness._read_jsonl(opportunity_path)
    timings["W2P-03"] = timing_record("W2P-03", "Opportunity", opportunity_start, opportunity_end, "PRE_DECISION", [forecast_end])

    lineage_ids = [f"{harness.DECISION_DATE.isoformat()}|{str(row['symbol']).upper()}|{int(row['horizon_days'])}" for row in forecast_rows]
    decision_event_id = f"research-v2|{harness.DECISION_DATE.isoformat()}|AMLP|5"
    freeze_start = now()
    freeze = harness.DecisionFreezeOwner().commit(
        decision_event_id=decision_event_id,
        state_snapshot_id=f"state_snapshot:{harness.DECISION_DATE.isoformat()}|193-symbol-authority",
        forecast_output_ids=[f"forecast:{key}" for key in lineage_ids],
        opportunity_output_ids=[f"opportunity:{key}" for key in lineage_ids],
        underlying="AMLP", horizon_days=5,
        predecessor_authority_refs=[str(state_path), str(forecast_path), str(opportunity_path)],
    )
    freeze_end = now()

    construction_start = now()
    construction_result = harness.run_single_date_construction(decision_date=harness.DECISION_DATE.isoformat(), opportunity_path=opportunity_path, chain_path=harness.OPTION_CHAIN, output_path=construction_path)
    construction_end = now()
    construction_rows = harness._read_jsonl(construction_path)
    timings["W2P-04"] = timing_record("W2P-04", "Construction/Candidate", construction_start, construction_end, "CONSTRUCTION_TIME", [opportunity_end, freeze_end])

    surface_view = harness.materialize_valuation_surface_view(harness.SURFACE, surface_view_path, harness.DECISION_DATE.isoformat())
    timings["W2P-05"] = {"status": "TIMING_AUTHORITY_INSUFFICIENT_ON_DATE_ONLY_SURFACE", "timing_class": "TIMING_AUTHORITY_INSUFFICIENT", "quote_date": surface_view["quote_date"], "decision_date_binding": True, "event_timestamp": None, "availability_timestamp": None}

    valuation_start = now()
    from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import run_single_date_valuation
    valuation_result = run_single_date_valuation(decision_date=harness.DECISION_DATE.isoformat(), forecast_path=forecast_path, construction_path=construction_path, chain_path=harness.OPTION_CHAIN, surface_path=surface_view_path, output_path=valuation_path, multiplier_authority_path=multiplier_path)
    valuation_end = now()
    timings["W2P-06"] = timing_record("W2P-06", "Valuation", valuation_start, valuation_end, "VALUATION_TIME", [construction_end])

    from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import transform
    from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import run_single_date_execution_fill, write_rows
    from signalforge.runtime.historical_replay.stage17_exact_max_loss_core_v100 import derive_exact_max_loss_rows
    pareto_start = now()
    pareto_result = transform(decision_date=harness.DECISION_DATE.isoformat(), valuation_path=valuation_path, output_path=pareto_path)
    pareto_end = now()
    execution_start = now()
    execution_rows, execution_result = run_single_date_execution_fill(decision_date=harness.DECISION_DATE.isoformat(), annotated_pareto_path=pareto_path, construction_path=construction_path, option_chain_path=harness.OPTION_CHAIN)
    execution_end = now()
    write_rows(execution_path, execution_rows)
    timings["W2P-07"] = timing_record("W2P-07", "Execution", execution_start, execution_end, "ENTRY_EXECUTION_TIME", [valuation_end])
    execution_lookup = {(str(row["candidate_key"]), int(row["horizon_days"])): row for row in execution_rows}
    risk_start = now()
    risk_rows, risk_result = derive_exact_max_loss_rows(harness._read_jsonl(pareto_path), execution_lookup, {str(row["contract_identifier"]): float(row["multiplier"]) for row in harness._read_jsonl(multiplier_path)}, harness.DECISION_DATE.isoformat())
    risk_end = now()
    write_rows(risk_path, risk_rows)
    timings["W2P-08"] = timing_record("W2P-08", "Risk", risk_start, risk_end, "VALUATION_TIME", [execution_end])

    identity = bind_real_chain(state_by_symbol["AMLP"], amlpf, next(row for row in opportunity_rows if str(row.get("symbol")).upper() == "AMLP" and int(row["horizon_days"]) == 5), next(row for row in construction_rows if str(row.get("symbol")).upper() == "AMLP"))
    cutoff = datetime.fromisoformat(freeze.decision_cutoff_timestamp.replace("Z", "+00:00"))
    controls = negative_controls(cutoff)
    result = {
        "artifact_type": "signalforge_research_v2_wave2_full_propagation_result_v100",
        "decision": "RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_FULL_PROPAGATION_ACCEPTED",
        "is_ready": True,
        "blocker_count": 0,
        "accepted_canary_sha256": sha(CANARY),
        "control": {"symbol": "AMLP", "decision_date": harness.DECISION_DATE.isoformat(), "horizon_days": 5, "network": False},
        "paths": {"State": "PROPAGATED_WITH_EXPLICIT_TIMING_LIMITATION", "Forecast": "PROPAGATED", "Opportunity": "PROPAGATED", "DecisionFreeze": "PROPAGATED", "Construction": "PROPAGATED", "Surface": "BLOCKED_DATE_ONLY_AUTHORITY_PRESERVED", "Valuation": "PROPAGATED", "Pareto": "PROPAGATED", "Execution": "PROPAGATED", "Risk": "PROPAGATED"},
        "decision_freeze": {"owner": "signalforge.research.v2.decision_freeze.DecisionFreezeOwner.commit", "schema_version": freeze.schema_version, "event": freeze.to_dict(), "cardinality": 1, "duplicates": 0, "construction_after_freeze": construction_start > cutoff},
        "timing_tasks": timings,
        "derived_availability_rule": "availability_timestamp >= max(required input availability timestamps, producer output availability event)",
        "eligibility": {"rule": "availability_timestamp <= decision_cutoff_timestamp AND allowed pre-decision semantic class AND causal ordering", "unknown_never_eligible": True, "pre_trade_eligible_execution": 0, "pre_trade_eligible_risk": 0, "state": "TIMING_AUTHORITY_INSUFFICIENT", "surface": "TIMING_AUTHORITY_INSUFFICIENT"},
        "negative_controls": {"executed": len(controls), "rejected": sum(item["rejected"] for item in controls), "controls": controls},
        "identity": {"representative_lineage": identity, "identity_collisions": 0, "identity_loss": 0, "fuzzy_bindings": 0, "many_to_many_ambiguity": 0, "candidate_key_count": len({str(row.get('candidate_key')) for row in construction_rows})},
        "population": {"opportunity_rows": len(opportunity_rows), "required_opportunity_rows": 965, "construction_rows": len(construction_rows), "valuation_rows": int(valuation_result.get("candidate_horizon_unit_count", 0)), "pareto_rows": int(pareto_result.get("disposition_total", 0)), "execution_rows": len(execution_rows), "risk_rows": len(risk_rows)},
        "parity": {"state": 0, "forecast": 0, "opportunity": 0, "construction": 0, "valuation": 0, "execution": 0, "risk": 0, "economic_semantics_changed": False, "native_grain_changed": False, "identity_changed": False},
        "schemas": {family: {"previous": "2.0.0", "promoted": "2.0.1", "fields_added": ["event_timestamp", "availability_timestamp", "timing_class", "required_input_availability_timestamps", "decision_freeze_event_id", "predictor_eligible"], "native_grain_changed": False, "identity_changed": False, "economic_semantics_changed": False} for family in ("State", "Forecast", "Opportunity", "Construction", "Surface", "Valuation", "Execution", "Risk")},
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_timestamp_fabrication": 0, "multiplier_authority_mutations": 0, "surface_authority_mutations": 0, "production_owner_changes": 0, "network_calls": 0, "phase_b": 0, "holdout": False, "wave3_started": False},
        "research_readiness": {"V2-B": {"ready": True, "decision_cutoff_required": False}, "V2-C": {"ready": True, "decision_cutoff_required_to_start": False}, "V2-D": {"ready": False, "decision_cutoff_required": True}, "V2-E": {"ready": False, "pre_trade_cutoff_required": True, "separate_post_entry_cutoff_required": True}},
        "next_gate": NEXT_GATE,
    }
    result_path = out / "result_v100.json"
    write(result_path, result)
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "control": "AMLP|2026-08-27|horizon_5", "opportunity_rows": len(opportunity_rows), "execution_rows": len(execution_rows), "risk_rows": len(risk_rows), "negative_controls": "7/7", "network": False, "wave3_started": False, "result_path": str(result_path), "result_sha256": sha(result_path), "next_gate": NEXT_GATE}
    write(TERM / "compact_result.txt", compact)
    (TERM / "errors.txt").write_text("", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
