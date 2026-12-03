"""Return the exact Wave 2 producer and cutoff blockers.

This is source/producer inspection only.  It does not implement instrumentation,
replay history, or mutate any economic producer.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CANARY = ROOT / "artifacts/current_run/422_execute_research_v2_wave2_prospective_timing_persistence_repair_canary_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/423_return_exact_research_v2_wave2_repair_blockers_only_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "RETURN_EXACT_RESEARCH_V2_DECISION_CUTOFF_AUTHORITY_GAP_ONLY"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def update_workflow(result_path: Path, result_sha: str) -> None:
    entry = {
        "artifact": str(result_path),
        "artifact_sha256": result_sha,
        "blocker_count": 1,
        "decision": "RESEARCH_V2_WAVE2_PRODUCER_AND_DECISION_CUTOFF_AUTHORITY_BLOCKED",
        "classification": "WAVE2_MIXED_PRODUCER_AND_CUTOFF_BLOCKERS",
        "source_mutations": 0,
        "economic_mutations": 0,
        "schema_mutations": 0,
        "historical_replay": 0,
        "historical_reconstruction": 0,
        "timestamp_fabrication": 0,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "wave3_started": False,
        "next_gate": NEXT_GATE,
        "status": "BLOCKED",
    }
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    paths = [
        ROOT / "workflow/current/signalforge_current_workflow.json",
        ROOT / "workflow/current/signalforge_current_stage_status.json",
        ROOT / "workflow/current/signalforge_current_provenance_manifest.json",
    ]
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["research_v2_wave2_repair_blockers_only_v100"] = entry
        payload["active_next_action"] = NEXT_GATE
        payload["active_next_stage_id"] = "RESEARCH_V2_INFRASTRUCTURE_IMPLEMENTATION"
        payload["active_next_substage_id"] = "WAVE_2_DECISION_CUTOFF_AUTHORITY_BLOCKED"
        payload["next_gate"] = NEXT_GATE
        payload["updated_utc"] = now
        write(path, payload)
    lock_path = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    for path in paths:
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    write(lock_path, lock)
    with (ROOT / "workflow/current/workflow_ledger.md").open("a", encoding="utf-8") as handle:
        handle.write(
            "\n## Research V2 Wave 2 Repair Blockers Reconciled\n\n"
            f"Updated UTC: `{now}`\n\n"
            "- Decision: `RESEARCH_V2_WAVE2_PRODUCER_AND_DECISION_CUTOFF_AUTHORITY_BLOCKED`\n"
            "- Real AMLP control: `2026-07-10 | horizon 5`; source inspection only.\n"
            "- Producer event/availability persistence is not present in the accepted real chain; historical date-only authority remains unchanged.\n"
            "- Decision cutoff is not an accepted exact persisted authority and is not inferred from Forecast `as_of`.\n"
            "- Source/economic/schema mutations, historical replay/reconstruction, timestamp fabrication, Phase B, holdout, external data, and Wave 3: `0 / 0 / 0 / 0 / 0 / 0 / false / false / false`.\n"
            f"- Result SHA-256: `{result_sha}`\n"
            f"- Next gate: `{NEXT_GATE}`.\n"
        )


def main() -> None:
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    modules = {
        "State": {
            "runtime_status": "RUNTIME_EXERCISED",
            "module": "src/signalforge/engines/forecasting/state_stage_v100.py",
            "callable": "run_state_stage -> signalforge.engines.forecasting.history_from_daily_state.validate_history",
            "current_timing_fields": ["quote_date"],
            "event_capture_seam": "state producer output finalization after validate_history returns",
            "availability_capture_seam": "successful State output serialization/emission",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "quote_date-only records remain unsupported",
        },
        "Forecast": {
            "runtime_status": "RUNTIME_EXERCISED",
            "module": "src/signalforge/engines/forecasting/forecast_stage_v100.py",
            "callable": "run_forecast_stage -> signalforge.engines.forecasting.historical_native_horizon_ramp_adapter_v100.replay",
            "current_timing_fields": ["as_of"],
            "event_capture_seam": "existing Forecast replay output emission; preserve row as_of unchanged",
            "availability_capture_seam": "successful Forecast output handoff to Opportunity",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "source as_of is not downstream availability authority",
        },
        "Opportunity": {
            "runtime_status": "RUNTIME_EXERCISED",
            "module": "src/signalforge/runtime/historical_replay/single_date_opportunity_adapter_v100.py and src/signalforge/engines/opportunity/forecast_native.py",
            "callable": "materialize_single_date_opportunity -> ForecastNativeOpportunityEngine.characterize",
            "current_timing_fields": ["Opportunity.as_of in typed object only; no persisted request/output availability fields"],
            "event_capture_seam": "request acceptance and characterize return",
            "availability_capture_seam": "Opportunity output serialization before Construction consumption",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "historical Opportunity exact timing not persisted",
        },
        "Construction": {
            "runtime_status": "RUNTIME_EXERCISED",
            "module": "src/signalforge/runtime/historical_replay/single_date_construction_adapter_v100.py and src/signalforge/engines/construction/bounded_candidate_generator.py",
            "callable": "run_single_date_construction -> generate_bounded_candidates; candidate emission occurs in the generator yield path",
            "current_timing_fields": ["decision_date", "search_sequence"],
            "event_capture_seam": "request accepted before generate_bounded_candidates",
            "availability_capture_seam": "candidate validation complete immediately before yielded candidate is consumed",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "no historical creation timestamp reconstruction",
        },
        "Candidate": {
            "runtime_status": "RUNTIME_EXERCISED",
            "module": "src/signalforge/engines/construction/bounded_candidate_generator.py",
            "callable": "generate_bounded_candidates",
            "current_timing_fields": ["decision_date", "search_sequence"],
            "event_capture_seam": "candidate accepted after validate_candidate_grammar",
            "availability_capture_seam": "candidate emission to downstream consumer",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "candidate creation is not back-dated to Forecast/State",
        },
        "Surface / IV": {
            "runtime_status": "PROSPECTIVE_CONTRACT_VALIDATED_NOT_RUNTIME_EXERCISED_IN_WAVE1",
            "module": "src/signalforge/engines/valuation/production_current_iv_market_anchor_authority_v100.py",
            "callable": "resolve_current_iv_market_anchor",
            "current_timing_fields": ["quote_date in historical source; no exact source timestamp"],
            "event_capture_seam": "source quote observation when supplied to CurrentIVMarketAnchorInput",
            "availability_capture_seam": "surface anchor result finalization before Valuation",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "quote_date-only source remains insufficient",
        },
        "Valuation": {
            "runtime_status": "PROSPECTIVE_CONTRACT_VALIDATED_NOT_RUNTIME_EXERCISED_IN_WAVE1",
            "module": "src/signalforge/engines/valuation/valuation_stage_v100.py and src/signalforge/runtime/historical_replay/single_date_valuation_adapter_v100.py",
            "callable": "run_valuation_stage; run_single_date_valuation",
            "current_timing_fields": [],
            "event_capture_seam": "valuation component pipeline completion",
            "availability_capture_seam": "run_single_date_valuation output construction before downstream handoff",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "no timing backfill",
        },
        "Execution / Liquidity": {
            "runtime_status": "PROSPECTIVE_CONTRACT_VALIDATED_NOT_RUNTIME_EXERCISED_IN_WAVE1",
            "module": "src/signalforge/runtime/historical_replay/single_date_execution_fill_adapter_v100.py and src/signalforge/engines/execution/feasibility_v1550.py",
            "callable": "run_single_date_execution_fill; QuotedTouchExecutionFeasibilityEngine.evaluate",
            "current_timing_fields": ["quote_timestamp where present in accepted option-chain quote rows"],
            "event_capture_seam": "quote observation and execution attempt evaluation",
            "availability_capture_seam": "execution/fill model output finalization",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "quote observation is not execution availability",
        },
        "Risk": {
            "runtime_status": "PROSPECTIVE_CONTRACT_VALIDATED_NOT_RUNTIME_EXERCISED_IN_WAVE1",
            "module": "src/signalforge/runtime/historical_replay/stage17_exact_max_loss_core_v100.py and src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py",
            "callable": "derive_exact_max_loss_rows -> derive",
            "current_timing_fields": [],
            "event_capture_seam": "risk calculation completion after derive returns",
            "availability_capture_seam": "Stage17 risk row emission",
            "repair_class": "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION",
            "historical_limit": "risk timing cannot be inferred from stage numbering",
        },
    }
    patch_set = []
    for task_id, family, module, callable_name, fields, capture, deps, tests in [
        ("W2P-01", "State", modules["State"]["module"], modules["State"]["callable"], ["event_timestamp", "availability_timestamp", "timing_class", "decision_cutoff_ref", "predictor_eligibility_state"], "producer finalization and successful output emission", [], ["date-only historical rows remain insufficient", "value/grain parity"]),
        ("W2P-02", "Forecast propagation", modules["Forecast"]["module"], modules["Forecast"]["callable"], ["event_timestamp=as_of", "availability_timestamp", "timing_class", "timing_authority_ref"], "preserve existing as_of; capture successful downstream handoff", ["W2P-01"], ["as_of parity", "no back-dated availability"]),
        ("W2P-03", "Opportunity", modules["Opportunity"]["module"], modules["Opportunity"]["callable"], ["request_event_timestamp", "event_timestamp", "availability_timestamp", "inherited_timing_refs"], "request acceptance, characterize return, serialization before Construction", ["W2P-02"], ["request/output ordering", "payload parity"]),
        ("W2P-04", "Construction/Candidate", modules["Construction"]["module"], modules["Construction"]["callable"], ["construction_request_event_timestamp", "candidate_creation_event_timestamp", "availability_timestamp"], "request acceptance and candidate emission after validation", ["W2P-03"], ["candidate ordering/population parity", "creation not back-dated"]),
        ("W2P-05", "Surface/IV", modules["Surface / IV"]["module"], modules["Surface / IV"]["callable"], ["market_observation_timestamp", "surface_event_timestamp", "availability_timestamp"], "capture source timestamp only when supplied; capture result finalization", ["W2P-01", "W2P-04"], ["quote_date remains insufficient", "no IV recomputation"]),
        ("W2P-06", "Valuation", modules["Valuation"]["module"], modules["Valuation"]["callable"], ["valuation_event_timestamp", "availability_timestamp", "input_timing_refs"], "valuation pipeline finalization and output handoff", ["W2P-05"], ["availability lower bound", "value parity"]),
        ("W2P-07", "Execution/Liquidity", modules["Execution / Liquidity"]["module"], modules["Execution / Liquidity"]["callable"], ["quote_timestamp", "execution_attempt_event_timestamp", "availability_timestamp"], "quote observation, attempt evaluation, fill/model output finalization", ["W2P-05", "W2P-06"], ["decision vs entry execution", "execution economics parity"]),
        ("W2P-08", "Risk", modules["Risk"]["module"], modules["Risk"]["callable"], ["risk_computation_event_timestamp", "availability_timestamp", "valuation_timing_refs"], "derive return and Stage17 row emission", ["W2P-06", "W2P-07"], ["risk value/capital parity", "availability lower bound"]),
    ]:
        patch_set.append({"task_id": task_id, "family": family, "module": module, "callable": callable_name, "fields_added": fields, "capture_point": capture, "dependencies": deps, "tests": tests, "economic_mutation_allowed": False})

    result = {
        "artifact_type": "signalforge_research_v2_wave2_repair_blockers_only_result_v100",
        "decision": "RESEARCH_V2_WAVE2_PRODUCER_AND_DECISION_CUTOFF_AUTHORITY_BLOCKED",
        "is_ready": False,
        "blocker_count": 1,
        "authoritative_predecessor": {"artifact": str(CANARY), "sha256": sha(CANARY), "decision": canary["decision"]},
        "real_control": "AMLP|2026-07-10|horizon_5",
        "real_chain": modules,
        "forecast_as_of_trace": {
            "value": "2026-07-10T23:59:59Z",
            "last_artifact": "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/forecast_pass1.jsonl",
            "first_drop_seam": "src/signalforge/runtime/historical_replay/single_date_opportunity_adapter_v100.py:materialize_single_date_opportunity output serialization; adapter _as_of derives the typed boundary from decision_date and the persisted Opportunity row does not carry Forecast as_of",
            "downstream_as_of_persisted": False,
            "persistence_only": True,
            "forecast_as_of_is_availability": False,
        },
        "canary_contradiction_causes": [
            "canary wrapper had no authority to mutate producer output",
            "producer code was not yet instrumented",
            "producer runtime event may exist at execution boundaries but no accepted persisted field exists",
            "real control reused already-materialized accepted artifacts for State/Forecast/Opportunity/Construction",
            "accepted artifacts lack producer completion metadata",
            "accepted real control did not exercise accepted runtime Valuation/Execution/Risk handoffs",
        ],
        "instrumentation_classification": {"PROPAGATION_ONLY": 0, "ADD_TIMESTAMP_EMISSION": 0, "ADD_OUTPUT_AVAILABILITY_EMISSION": 0, "ADD_BOTH_EVENT_AND_AVAILABILITY_EMISSION": 8, "CURRENT_RUNTIME_CANNOT_AUTHORITATIVELY_EMIT": 0},
        "historical_authority_boundary": {"State_exact_time": "unsupported where quote_date-only", "Surface_exact_time": "unsupported where quote_date-only", "Opportunity_exact_time": "unsupported where not persisted", "historical_upgrade_from_new_code": False},
        "timestamp_capture_semantics": {"availability_definition": "successful producer result finalization may be used prospectively", "clock": "timezone-aware UTC wall clock at the producer-owned finalization point", "serialization": "canonical UTC ISO-8601 timestamp", "causal_order": "downstream availability must be >= required input availability and producer output event", "rerun_wall_clock_identity": "not required"},
        "determinism_clarification": {"wall_clock_timestamp_parity": "not semantically valid for newly captured runtime timestamps", "preserve": ["identity/value parity", "timing semantic parity", "causal-order parity", "eligibility-result parity where cutoff relationship is unchanged"], "leakage_controls_weakened": False, "bounded_contract_clarification_required": True},
        "decision_cutoff": {"status": "UNSUPPORTED", "physically_persisted_exact_timestamp": False, "derivable_from_forecast_as_of": False, "date_only": False, "reason": "accepted AMLP control does not persist an exact decision cutoff, and Forecast as_of is not accepted as cutoff semantics by implication", "eligible_classification_allowed": False},
        "implementation_patch_set": patch_set,
        "retry_contract": {"scope": "newly executed prospective/current control after producer instrumentation", "requirements": ["producer event timestamp emitted", "producer availability timestamp emitted", "Forecast as_of propagated unchanged", "causal ordering valid", "decision cutoff authoritative", "one legitimate eligible field if available", "one legitimate post-cutoff not-eligible field if available", "historical/date-only remains insufficient", "6/6 leakage controls rejected", "economics unchanged"], "historical_backfill": False},
        "classification": "WAVE2_MIXED_PRODUCER_AND_CUTOFF_BLOCKERS",
        "safety": {"source_mutations": 0, "economic_mutations": 0, "schema_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "phase_b_accesses": 0, "holdout_exposed": False, "wave3_started": False, "external_data": False},
        "worktree_changes": {"source": [], "tests": [], "workflow": ["workflow/current/*"], "generated_artifacts": [str(OUT)]},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    result_sha = sha(result_path)
    update_workflow(result_path, result_sha)
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": False, "blocker_count": 1, "classification": result["classification"], "producer_families": 8, "producer_instrumentation_required": True, "decision_cutoff_authority": "UNSUPPORTED", "source_mutations": 0, "economic_mutations": 0, "schema_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "phase_b_accesses": 0, "holdout_exposed": False, "wave3_started": False, "result_path": str(result_path), "result_sha256": result_sha, "next_gate": NEXT_GATE}
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("Producer timestamp instrumentation and exact decision-cutoff authority remain blocked; no source or economic mutation performed.\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
