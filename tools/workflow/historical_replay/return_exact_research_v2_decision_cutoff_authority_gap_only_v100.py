"""Reconcile the exact prospective decision-cutoff authority gap."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
PREDECESSOR = ROOT / "artifacts/current_run/423_return_exact_research_v2_wave2_repair_blockers_only_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/424_return_exact_research_v2_decision_cutoff_authority_gap_only_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "DESIGN_RESEARCH_V2_DECISION_FREEZE_EVENT_V100"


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
        "decision": "RESEARCH_V2_EXPLICIT_DECISION_FREEZE_EVENT_REQUIRED",
        "classification": "DECISION_CUTOFF_REQUIRES_EXPLICIT_NEW_FREEZE_EVENT",
        "historical_cutoff_authority": "DATE_ONLY_HISTORICAL_CUTOFF_INSUFFICIENT",
        "source_mutations": 0,
        "economic_mutations": 0,
        "schema_mutations": 0,
        "historical_replay": 0,
        "historical_reconstruction": 0,
        "timestamp_fabrication": 0,
        "producer_instrumentation": 0,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "wave3_started": False,
        "next_gate": NEXT_GATE,
        "status": "BLOCKED_PENDING_DESIGN",
    }
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    paths = [
        ROOT / "workflow/current/signalforge_current_workflow.json",
        ROOT / "workflow/current/signalforge_current_stage_status.json",
        ROOT / "workflow/current/signalforge_current_provenance_manifest.json",
    ]
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["research_v2_decision_cutoff_authority_gap_only_v100"] = entry
        payload["active_next_action"] = NEXT_GATE
        payload["active_next_stage_id"] = "RESEARCH_V2_INFRASTRUCTURE_IMPLEMENTATION"
        payload["active_next_substage_id"] = "WAVE_2_DECISION_FREEZE_EVENT_DESIGN"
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
            "\n## Research V2 Decision Cutoff Authority Gap Reconciled\n\n"
            f"Updated UTC: `{now}`\n\n"
            "- Decision: `RESEARCH_V2_EXPLICIT_DECISION_FREEZE_EVENT_REQUIRED`\n"
            "- `decision_event_id` is currently a deterministic identity hash, not a runtime cutoff event.\n"
            "- No accepted exact historical cutoff exists; date-only history remains insufficient.\n"
            "- Forecast `as_of` remains distinct from decision cutoff and is not inherited as cutoff authority.\n"
            "- Source/economic/schema mutations, replay/reconstruction, fabrication, producer instrumentation, Phase B, holdout, external data, and Wave 3: `0 / 0 / 0 / 0 / 0 / 0 / false / false / false`.\n"
            f"- Result SHA-256: `{result_sha}`\n"
            f"- Next gate: `{NEXT_GATE}`.\n"
        )


def main() -> None:
    predecessor = json.loads(PREDECESSOR.read_text(encoding="utf-8"))
    decision_owner = {
        "module": "src/signalforge/research/v2/lineage.py",
        "callable": "bind_real_chain",
        "generation_point": "derived Wave 1 lineage overlay, before any canonical runtime freeze event",
        "semantic_inputs": ["decision_date", "symbol", "horizon_days"],
        "id_semantics": "decision_event_id:<sha256 canonical semantic hash of decision_date, symbol, horizon_days>",
        "first_artifact": "artifacts/current_run/417_execute_research_v2_wave1_p0_identity_lineage_full_propagation_v100/real_producer_lineage_overlay_v100.json",
        "first_downstream_consumer": "Wave 1 lineage overlay consumers; no accepted producer runtime cutoff consumer exists",
        "runtime_event_meaning": "deterministic identity binding only; creation is not itself decision cutoff authority",
    }
    sequence = [
        {"order": 1, "stage": "State", "callable": "state_stage_v100.run_state_stage -> history_from_daily_state.validate_history", "runtime_moment": "State output can be finalized", "inputs_frozen": True, "persisted_cutoff": False},
        {"order": 2, "stage": "Forecast", "callable": "forecast_stage_v100.run_forecast_stage -> historical_native_horizon_ramp_adapter_v100.replay", "runtime_moment": "Forecast output can be accepted", "inputs_frozen": True, "persisted_cutoff": False},
        {"order": 3, "stage": "Opportunity", "callable": "single_date_opportunity_adapter_v100.materialize_single_date_opportunity -> ForecastNativeOpportunityEngine.characterize", "runtime_moment": "Opportunity output can be accepted", "inputs_frozen": True, "persisted_cutoff": False},
        {"order": 4, "stage": "Construction", "callable": "single_date_construction_adapter_v100.run_single_date_construction -> bounded_candidate_generator.generate_bounded_candidates", "runtime_moment": "Construction request and candidate choice are created", "inputs_frozen": False, "persisted_cutoff": False},
        {"order": 5, "stage": "Candidate", "callable": "bounded_candidate_generator.generate_bounded_candidates yield path", "runtime_moment": "candidate decision output is emitted", "inputs_frozen": False, "persisted_cutoff": False},
    ]
    candidates = [
        {"candidate": "decision_event_id created", "owner": decision_owner["module"] + ":bind_real_chain", "meaning": "identity binding", "ordering": "before downstream overlay", "later_information_can_affect_decision": True, "prospective_event_exists": False, "persisted_today": True, "prospectively_persistable": True, "limitation": "ID creation is not semantic cutoff"},
        {"candidate": "State snapshot finalized", "owner": "state_stage_v100.run_state_stage", "meaning": "State output available", "ordering": "before Forecast", "later_information_can_affect_decision": True, "prospective_event_exists": True, "persisted_today": False, "prospectively_persistable": True, "limitation": "too early to freeze full predictor set"},
        {"candidate": "Forecast output accepted", "owner": "forecast_stage_v100.run_forecast_stage", "meaning": "Forecast available", "ordering": "before Opportunity", "later_information_can_affect_decision": True, "prospective_event_exists": True, "persisted_today": False, "prospectively_persistable": True, "limitation": "Opportunity still contributes upstream context"},
        {"candidate": "Opportunity output accepted", "owner": "single_date_opportunity_adapter_v100.materialize_single_date_opportunity", "meaning": "descriptive Opportunity context accepted before Construction", "ordering": "before Construction", "later_information_can_affect_decision": True, "prospective_event_exists": True, "persisted_today": False, "prospectively_persistable": True, "limitation": "requires explicit freeze boundary after acceptance"},
        {"candidate": "Construction request accepted", "owner": "single_date_construction_adapter_v100.run_single_date_construction", "meaning": "candidate decision process begins", "ordering": "after Opportunity", "later_information_can_affect_decision": False, "prospective_event_exists": True, "persisted_today": False, "prospectively_persistable": True, "limitation": "best explicit boundary before candidate output"},
        {"candidate": "Candidate selection decision frozen", "owner": "bounded_candidate_generator.generate_bounded_candidates", "meaning": "decision output emitted", "ordering": "after Construction", "later_information_can_affect_decision": False, "prospective_event_exists": True, "persisted_today": False, "prospectively_persistable": True, "limitation": "too late to define predictors for the same choice"},
    ]
    result = {
        "artifact_type": "signalforge_research_v2_decision_cutoff_authority_gap_only_result_v100",
        "decision": "RESEARCH_V2_EXPLICIT_DECISION_FREEZE_EVENT_REQUIRED",
        "is_ready": False,
        "blocker_count": 1,
        "authoritative_predecessor": {"artifact": str(PREDECESSOR), "sha256": sha(PREDECESSOR), "decision": predecessor["decision"]},
        "real_control": "AMLP|2026-07-10|horizon_5",
        "decision_event": decision_owner,
        "runtime_sequence": sequence,
        "candidate_cutoff_events": candidates,
        "chosen_cutoff": {
            "semantic_event": "explicit decision-freeze event after State/Forecast/Opportunity inputs are accepted and before Construction candidate choice begins",
            "owner": "new canonical decision-event owner",
            "mode": "GENERATED_BY_EXPLICIT_DECISION_FREEZE_EVENT",
            "reason": "decision_event_id currently identifies the boundary but does not timestamp or semantically freeze it",
        },
        "predecision_boundary": {"may_influence_pretrade_decision": "accepted State, Forecast, and Opportunity information available before explicit freeze", "too_late_for_pretrade_predictor": "Construction-created candidate/structure choice and all downstream valuation, execution, and risk outputs", "construction_self_reference": True},
        "forecast_as_of_relationship": {"value": "2026-07-10T23:59:59Z", "relationship": "currently unsupported", "as_of_is_cutoff": False, "as_of_is_availability": False, "equality_assumed": False},
        "opportunity_role": "A: predictor-generating descriptive information before the explicit cutoff; scheduling/intent handoff remains decision context and is not a post-cutoff outcome",
        "construction_role": {"classification": "DECISION_OUTPUT_INFORMATION", "self_referential_fields": ["candidate_key", "system_id", "operator_id", "structure_hash", "selected structure geometry"]},
        "downstream_timing": {"Surface / IV": "mixed by field: source observation may precede cutoff; surface materialization is downstream and must be separately timed", "Valuation": "at/after cutoff", "Execution": "at/after cutoff; quote observation may be pre-cutoff only when explicitly authoritative", "Risk": "after valuation/input receipt and therefore at/after cutoff"},
        "cutoff_contract": {"field": "decision_cutoff_timestamp", "owner": "canonical decision-event owner", "capture_point": "explicit freeze immediately before Construction request/candidate choice", "timezone": "UTC", "precision": "source runtime precision; no artificial sub-second padding", "serialization": "canonical timezone-aware ISO-8601", "relation_to_decision_event_id": "immutable row/artifact binding", "placement": "decision-event artifact and propagated row-level reference", "downstream_propagation": "all producer timing envelopes reference the immutable cutoff"},
        "historical": {"classification": "DATE_ONLY_HISTORICAL_CUTOFF_INSUFFICIENT", "exact_cutoff": "unsupported", "retroactive_upgrade": False},
        "research_dependencies": {"V2-B_FORECAST_SKILL_REQUIRES_DECISION_CUTOFF": False, "V2-C_EXACT_CUTOFF_REQUIRED_TO_START": False, "V2-D_REQUIRES_DECISION_CUTOFF": True, "V2-E_pretrade_cutoff_required": True, "V2-E_separate_post_entry_cutoff_later": True},
        "eligibility": {"rule": "availability_timestamp <= decision_cutoff_timestamp AND allowed pre-decision timing class", "decision_output_fields": "never eligible as predictors of the choice that created them", "equal_timestamp": "equality alone insufficient; require allowed timing class and causal event ordering", "leakage_controls_weakened": False},
        "implementation_order": {"choice": "A", "order": ["instrument explicit decision-freeze owner", "then instrument eight producer timing families", "then execute a new prospective real-control canary"]},
        "next_canary": {"must_be_newly_executed_prospective_control": True, "requirements": ["cutoff emitted and bound to decision_event_id", "Forecast as_of distinct", "producer event/availability timestamps", "causal ordering", "eligible/ineligible where legitimate", "self-reference rejection", "historical date-only insufficient", "6/6 leakage rejection", "economic parity"]},
        "classification": "DECISION_CUTOFF_REQUIRES_EXPLICIT_NEW_FREEZE_EVENT",
        "safety": {"source_mutations": 0, "economic_mutations": 0, "schema_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "producer_instrumentation": 0, "wave3_started": False, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    result_sha = sha(result_path)
    update_workflow(result_path, result_sha)
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": False, "blocker_count": 1, "classification": result["classification"], "historical_cutoff_authority": result["historical"]["classification"], "decision_event_owner": "new canonical decision-event owner", "forecast_as_of_cutoff_relation": "unsupported", "v2_d": True, "source_mutations": 0, "economic_mutations": 0, "schema_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "producer_instrumentation": 0, "phase_b_accesses": 0, "holdout_exposed": False, "wave3_started": False, "result_path": str(result_path), "result_sha256": result_sha, "next_gate": NEXT_GATE}
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("No exact accepted decision cutoff exists; a new explicit decision-freeze event is required. No implementation performed.\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
