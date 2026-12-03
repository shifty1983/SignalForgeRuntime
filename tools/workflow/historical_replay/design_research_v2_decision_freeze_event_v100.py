"""Design the prospective Research V2 decision-freeze event only."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
PREDECESSOR = ROOT / "artifacts/current_run/424_return_exact_research_v2_decision_cutoff_authority_gap_only_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/425_design_research_v2_decision_freeze_event_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "DESIGN_AND_EXECUTE_BOUNDED_RESEARCH_V2_DECISION_CUTOFF_AND_PRODUCER_TIMING_CANARY_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def update_workflow(result_path: Path, result_sha: str) -> None:
    entry = {
        "artifact": str(result_path),
        "artifact_sha256": result_sha,
        "blocker_count": 0,
        "decision": "RESEARCH_V2_DECISION_FREEZE_EVENT_V100_DESIGNED",
        "schema_version": "2.1.0",
        "native_grain": "one row per decision_event_id",
        "economic_mutations": 0,
        "producer_instrumentation": 0,
        "historical_replay": 0,
        "historical_reconstruction": 0,
        "timestamp_fabrication": 0,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "wave3_started": False,
        "next_gate": NEXT_GATE,
        "status": "DESIGNED",
    }
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    paths = [
        ROOT / "workflow/current/signalforge_current_workflow.json",
        ROOT / "workflow/current/signalforge_current_stage_status.json",
        ROOT / "workflow/current/signalforge_current_provenance_manifest.json",
    ]
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["research_v2_decision_freeze_event_v100"] = entry
        payload["active_next_action"] = NEXT_GATE
        payload["active_next_stage_id"] = "RESEARCH_V2_INFRASTRUCTURE_IMPLEMENTATION"
        payload["active_next_substage_id"] = "WAVE_2_DECISION_CUTOFF_AND_PRODUCER_TIMING_CANARY"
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
            "\n## Research V2 Decision Freeze Event Designed\n\n"
            f"Updated UTC: `{now}`\n\n"
            "- Decision: `RESEARCH_V2_DECISION_FREEZE_EVENT_V100_DESIGNED`\n"
            "- Freeze semantics: accepted State/Forecast/Opportunity information is finalized for one decision_event_id immediately before Construction request/candidate choice.\n"
            "- New authority: one immutable `decision_freeze_event` row per `decision_event_id`; candidate identity is excluded.\n"
            "- Schema `2.1.0`; timing-only/lineage-only; native grain unchanged.\n"
            "- Economic/source/schema mutations, producer instrumentation, replay/reconstruction, fabrication, Phase B, holdout, external data, and Wave 3: `0 / 0 / 0 / 0 / 0 / 0 / false / false / false`.\n"
            f"- Result SHA-256: `{result_sha}`\n"
            f"- Next gate: `{NEXT_GATE}`.\n"
        )


def main() -> None:
    predecessor = json.loads(PREDECESSOR.read_text(encoding="utf-8"))
    schema = {
        "artifact_type": "signalforge_decision_freeze_event",
        "schema_version": "2.1.0",
        "native_grain": ["decision_event_id"],
        "fields": {
            "decision_freeze_event_id": "deterministic V2 identity bound one-to-one to decision_event_id",
            "decision_event_id": "inherited stable decision identity",
            "decision_cutoff_timestamp": "actual timezone-aware UTC commit time; immutable; not replay-deterministic",
            "accepted_state_snapshot_id": "inherited upstream identity",
            "accepted_forecast_output_ids": "inherited upstream identities",
            "accepted_opportunity_output_ids": "inherited upstream identities",
            "underlying": "decision context",
            "horizon_days": "decision context",
            "producer": "canonical decision-freeze owner",
            "producer_version": "owner version",
            "semantic_hash": "canonical hash excluding wall-clock timestamp",
            "predecessor_authority_refs": "accepted source artifact/identity references",
        },
        "excluded_fields": ["candidate_key", "system_id", "operator_id", "structure_hash", "valuation_request_id", "execution_attempt_id"],
    }
    owner = {
        "module": "src/signalforge/research/v2/decision_freeze.py",
        "class": "DecisionFreezeOwner",
        "callable": "DecisionFreezeOwner.commit",
        "invocation_seam": "Opportunity output accepted, immediately before Construction request is accepted",
        "upstream_input": "accepted State/Forecast/Opportunity lineage and stable decision_event_id",
        "downstream_consumer": "single_date_construction_adapter_v100.run_single_date_construction and prospective Construction handoff",
        "ownership": "one canonical owner; Construction does not implicitly own cutoff",
    }
    result = {
        "artifact_type": "signalforge_research_v2_decision_freeze_event_design_result_v100",
        "decision": "RESEARCH_V2_DECISION_FREEZE_EVENT_V100_DESIGNED",
        "is_ready": True,
        "blocker_count": 0,
        "authoritative_predecessor": {"artifact": str(PREDECESSOR), "sha256": sha(PREDECESSOR), "decision": predecessor["decision"]},
        "freeze_event": {
            "semantic_definition": "All accepted pre-decision State, Forecast, and Opportunity information has been finalized for this decision_event_id, and no later information may enter the pre-trade predictor set.",
            "occurs": "immediately before Construction request/candidate selection",
            "owner": owner,
            "decision_freeze_event_id": {"type": "deterministic_semantic_hash", "binding": "decision_event_id", "cardinality": "decision_event_id 1:1 decision_freeze_event_id", "timestamp_excluded": True},
            "decision_cutoff_timestamp": {"meaning": "actual UTC wall-clock time at which freeze commit succeeds", "timezone": "UTC", "precision": "runtime clock precision", "serialization": "canonical ISO-8601 timezone-aware", "immutable": True, "rerun_equality_required": False},
            "payload": schema["fields"],
            "schema": schema,
        },
        "accepted_input_lineage": {"State": ["state_snapshot_id", "state semantic hash", "source authority reference"], "Forecast": ["forecast_output_id", "forecast as_of as source/information timing", "producer/version reference"], "Opportunity": ["opportunity_output_id", "producer/version reference", "semantic hash"]},
        "information_boundary": {
            "State": "PRE_DECISION_INFORMATION when accepted by freeze; historical date-only remains insufficient",
            "Forecast": "PRE_DECISION_INFORMATION when availability and freeze membership are authoritative; as_of remains distinct",
            "Opportunity": "PRE_DECISION_INFORMATION when accepted before freeze; historical intent remains irrecoverable",
            "Construction": "request at/after freeze; candidate geometry and identity are DECISION_OUTPUT_INFORMATION",
            "Surface / IV": "field-dependent; pre-freeze source observations may be eligible, post-freeze materialization is not",
            "Valuation": "AT_OR_AFTER_DECISION_FREEZE by default",
            "Execution": "AT_OR_AFTER_DECISION_FREEZE by default; quote observation requires independent authority",
            "Risk": "AT_OR_AFTER_DECISION_FREEZE by default",
        },
        "eligibility": {"rule": "availability_timestamp <= decision_cutoff_timestamp AND allowed pre-decision semantic/timing class", "equal_timestamp": "not sufficient alone; require explicit freeze membership/predecessor or monotonic event ordering", "self_reference": "Construction, valuation, execution, and outcome outputs cannot predict the choice that created them"},
        "dependencies": {"V2-B_FORECAST_SKILL_REQUIRES_DECISION_CUTOFF": False, "V2-C_CUTOFF_REQUIRED_TO_START": False, "V2-D_REQUIRES_DECISION_CUTOFF": True, "V2-D_blocked_until": ["freeze event exists", "producer availability timing exists", "eligibility proven"], "V2-E_pretrade_cutoff_required": True, "V2-E_separate_post_entry_cutoff_later": True},
        "implementation_order": ["implement explicit decision-freeze owner/event", "instrument eight producer timing families", "execute new real prospective/current control", "validate predictor eligibility"],
        "likely_modules_touched": {"freeze_owner": ["src/signalforge/research/v2/decision_freeze.py", "src/signalforge/runtime/historical_replay/single_date_construction_adapter_v100.py"], "producer_timing": ["state_stage_v100.py", "forecast_stage_v100.py", "forecast_native.py", "bounded_candidate_generator.py", "production_current_iv_market_anchor_authority_v100.py", "valuation_stage_v100.py", "feasibility_v1550.py", "defined_risk_capital_authority_v100.py"], "tests": ["new bounded freeze-event contract tests", "identity/cardinality tests", "causal-ordering and seven-control canary tests"]},
        "canary_plan": {"control": "newly executed real prospective/current AMLP control, horizon_5", "sequence": ["State", "Forecast", "Opportunity", "decision FREEZE", "Construction", "Candidate", "Surface/Valuation/Execution/Risk as supported"], "required_proofs": {"decision_freeze_event_emitted": 1, "decision_event_id_exact_binding": True, "freeze_duplicates": 0, "cutoff_authoritative": True, "forecast_as_of_distinct": True, "accepted_upstream_lineage": True, "construction_after_freeze": True, "candidate_after_freeze": True, "causal_ordering_violations": 0, "economic_mutations": 0}, "eligibility": {"pre_freeze_eligible": "at least 1 if legitimate", "post_freeze_not_eligible": "at least 1", "self_referential_rejected": "at least 1", "historical_insufficient_preserved": True}, "negative_controls": {"required": 7, "controls": ["future availability", "POST_ENTRY observation", "OUTCOME_ONLY", "missing availability", "terminal P&L", "future underlying movement", "candidate self-selection"]}, "determinism": ["freeze ID", "upstream lineage", "candidate/economic values", "causal semantics", "eligibility under equivalent ordering"], "wall_clock_timestamp_parity": False},
        "workflow": {"wave_0": "COMPLETE_ACCEPTED", "wave_1": "COMPLETE_ACCEPTED", "wave_2": "DECISION_FREEZE_EVENT_DESIGN", "wave_3": "NOT_STARTED"},
        "safety": {"source_mutations": 0, "economic_mutations": 0, "schema_mutations": 0, "producer_instrumentation": 0, "historical_replay": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "wave3_started": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    result_sha = sha(result_path)
    update_workflow(result_path, result_sha)
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": True, "blocker_count": 0, "schema_version": "2.1.0", "native_grain": "one row per decision_event_id", "freeze_owner": owner["module"] + ":" + owner["callable"], "economic_mutations": 0, "producer_instrumentation": 0, "historical_replay": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "phase_b_accesses": 0, "holdout_exposed": False, "wave3_started": False, "result_path": str(result_path), "result_sha256": result_sha, "next_gate": NEXT_GATE}
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
