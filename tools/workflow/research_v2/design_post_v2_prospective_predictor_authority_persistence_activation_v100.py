"""Design additive activation of frozen prospective predictor persistence."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "artifacts/current_run/470_reconcile_and_freeze_post_v2_prospective_predictor_authority_persistence_v100/post_v2_prospective_predictor_authority_persistence_frozen_v100.json"
FROZEN_RESULT = ROOT / "artifacts/current_run/470_reconcile_and_freeze_post_v2_prospective_predictor_authority_persistence_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/471_design_post_v2_prospective_predictor_authority_persistence_activation_v100/post_v2_prospective_predictor_authority_persistence_activation_design_v100.json"
RESULT = ROOT / "artifacts/current_run/471_design_post_v2_prospective_predictor_authority_persistence_activation_v100/result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

FROZEN_SHA = "d994ed4a5fb74597e62a7201db0b20224d37a7040a8b245a33be0012388a5ecc"
FROZEN_RESULT_SHA = "0fe07ac06cb7cefe9bcbafeb9bef063fbbd69af252cdb0388e1cab88b97626f1"
DECISION = "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_ACTIVATION_V100_DESIGNED"
OLD_GATE = "DESIGN_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_ACTIVATION_V100"
NEXT_GATE = "EXECUTE_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_ACTIVATION_CANARY_V100"
OLD_SUBSTAGE = "design_post_v2_prospective_predictor_authority_persistence_activation"
NEXT_SUBSTAGE = "execute_post_v2_prospective_predictor_authority_activation_canary"
KEY = "research_v2_prospective_predictor_authority_persistence_activation_v100"
BLOCKS = [
    "context_category:State",
    "context_category:Forecast-derived context",
    "context_category:market history",
    "context_category:volatility context",
    "context_category:cross-sectional context",
    "context_category:calendar context",
]
REQUIRED = BLOCKS[:2]
OPTIONAL = BLOCKS[2:]
HORIZONS = [5, 10, 20, 40, 60]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    frozen_result = json.loads(FROZEN_RESULT.read_text(encoding="utf-8"))
    if sha(FROZEN) != FROZEN_SHA or sha(FROZEN_RESULT) != FROZEN_RESULT_SHA:
        raise RuntimeError("accepted frozen predecessor SHA mismatch")
    if frozen.get("decision") != "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED" or frozen_result.get("blocker_count") != 0:
        raise RuntimeError("accepted frozen predecessor is not clean")
    if frozen.get("predictor_blocks") != BLOCKS or frozen.get("required_core", {}).get("block_ids") != REQUIRED or frozen.get("optional_predeclared", {}).get("block_ids") != OPTIONAL:
        raise RuntimeError("frozen six-block contract mismatch")
    if frozen.get("long_run_collection") != "NOT_STARTED" or frozen.get("predictive_research") != "NOT_STARTED_PROSPECTIVELY":
        raise RuntimeError("activation design cannot start from an active collection/research state")
    if frozen.get("workflow_state", {}).get("phase_b") != "SEALED" or frozen.get("workflow_state", {}).get("holdout") != "UNEXPOSED":
        raise RuntimeError("phase boundary mismatch")

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    design = {
        "artifact_type": "signalforge_post_v2_prospective_predictor_authority_persistence_activation_design_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_only": True,
        "collection_started": False,
        "authoritative_predecessor": {"frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": FROZEN_SHA, "result_artifact": str(FROZEN_RESULT.resolve()), "result_sha256": FROZEN_RESULT_SHA},
        "frozen_contract_reused": {"predictor_blocks": BLOCKS, "required_core": REQUIRED, "optional_predeclared": OPTIONAL, "new_producer_contracts": 4, "persistence_only_contracts": 2, "timing_authority": "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED", "decision_freeze": "PRE_CONSTRUCTION_DECISION_FREEZE", "snapshot_schema": frozen["snapshot"]["schema"], "completeness_schema": frozen["completeness_manifest"]["schema"]},
        "activation_question": {"single_canonical_runtime_hook": "src/signalforge/decision_architecture/pipeline.py:SixLayerDecisionPipeline.decide", "normal_invocation_path": "EngineRegistry.pipeline().decide(context)", "decision_event_id_owner": "DecisionContext.decision_id with frozen lineage identity contract", "decision_freeze_owner": "src/signalforge/research/v2/decision_freeze.py:DecisionFreezeOwner.commit", "exact_insertion_point": "after causal State/Forecast/Opportunity evidence and DecisionFreezeOwner.commit, immediately before construction_engine.construct(context, opportunity)", "snapshot_finalization": "additive research activation hook finalizes immediately before Construction; no downstream outcome fields available", "production_dependency": False},
        "runtime_ownership": {"orchestrator_module": "src/signalforge/decision_architecture/pipeline.py", "orchestrator_callable": "SixLayerDecisionPipeline.decide", "registry_module": "src/signalforge/decision_architecture/registry.py", "registry_callable": "EngineRegistry.pipeline", "freeze_module": "src/signalforge/research/v2/decision_freeze.py", "freeze_callable": "DecisionFreezeOwner.commit", "persistence_owner_design": "one centralized activation hook owned by the pipeline seam; producer evidence adapters remain producer-owned", "historical_replay_owner": False},
        "execution_sequence": ["State producer event", "Forecast producer event with existing as_of propagated", "Opportunity producer event", "DecisionFreezeOwner.commit", "producer-level evidence persistence for all available six blocks", "immutable predictor snapshot finalization", "completeness manifest validation and atomic commit", "ConstructionEngine.construct(context, opportunity)", "downstream production decision path continues unchanged"],
        "producer_order": {"state": "canonical State producer before Forecast", "forecast": "canonical Forecast producer before Opportunity", "opportunity": "canonical Opportunity producer before DecisionFreeze", "optional_producers": "emit only at their canonical producer seams before freeze", "reordering": False, "required_core": REQUIRED, "optional_predeclared": OPTIONAL},
        "required_core_failure": {"research_effect": "snapshot incomplete with frozen required-block state; fail closed for research authority and persist/log failure", "production_effect": "continue according to existing production contract", "research_persistence_production_dependency": False, "automatic_production_failure": False},
        "optional_failure": {"legitimate_absence": "COMPLETE_OPTIONAL_ABSENT with exact disposition", "malformed_or_inconsistent": "invalid manifest state; never converted to optional absence", "research_effect": "snapshot remains explicitly classified", "production_effect": "unchanged according to existing production contract"},
        "idempotency": {"canonical_event_identity": "decision_event_id plus frozen evidence identity and snapshot_version", "one_event_one_snapshot": True, "duplicate_guard": "atomic unique-key reservation on decision_event_id|snapshot_version", "completed_retry": "deterministic no-op after exact semantic-hash match", "conflicting_retry": "reject and persist conflict; no overwrite", "partial_retry": "validate/rebuild only uncommitted research temporary state from still-available canonical producer evidence", "upstream_recompute_required": False, "duplicate_authoritative_rows": 0},
        "atomic_commit": {"objects": ["predictor evidence rows", "immutable snapshot", "completeness manifest"], "sequence": ["reserve unique event key", "write event-local temporary records", "validate schema/identity/timing/provenance/semantic hashes", "atomic promote event-local records", "mark snapshot committed", "atomic promote completeness manifest", "mark research event complete"], "temporary_state_non_authoritative": True, "partial_promotion": "no authoritative promotion before validation", "recovery": "orphan temporary state is quarantined/reused only by exact event identity; never treated as authority"},
        "crash_restart_matrix": {"producers_complete_snapshot_not_started": "re-enter hook and persist from canonical in-memory evidence", "snapshot_tmp_not_committed": "discard or validate/reuse exact event-local tmp; no authority", "snapshot_committed_manifest_incomplete": "resume manifest validation/commit without rewriting snapshot", "snapshot_manifest_committed_before_construction": "retry construction only under existing production orchestration semantics; research rows remain unchanged", "duplicate_after_completed_event": "exact accepted no-op", "silent_loss": False, "duplicate_observations": 0},
        "concurrency": {"guard": "atomic unique-key reservation on decision_event_id|snapshot_version", "same_event_concurrent_invocation": "one owner commits; other invocation reads committed semantic hash and returns deterministic no-op", "conflicting_payload": "reject as authority conflict", "process_timing_dependency": False},
        "append_only": {"historical_event_mutation": "PROHIBITED", "prior_prospective_event_mutation": "PROHIBITED", "same_event_duplicate_append": "PROHIBITED", "correction": "explicit supersession/version lineage only", "event_stream": "append-only"},
        "collection_start": {"marker": "PROSPECTIVE_PREDICTOR_AUTHORITY_COLLECTION_STARTED", "marker_location": "artifacts/prospective_research/predictor_authority/activation/collection_start_v100.json", "activation_contract_version": "prospective_predictor_authority_activation_v100", "activation_timestamp": "written only by accepted activation gate", "first_eligible_event": "first real decision event after marker with all required core blocks COMPLETE_AUTHORITATIVE", "schema_version": "prospective_predictor_authority_v100", "producer_versions": "captured from all six producer contracts at activation", "frozen_block_contract_sha256": FROZEN_SHA, "workflow_authority_reference": str(FROZEN.resolve()), "pre_activation_events_imported": 0, "canary_events_retroactively_promoted": 0},
        "first_valid_event": {"marker": "FIRST_PROSPECTIVE_PREDICTOR_AUTHORITY_COMPLETE_DECISION_EVENT", "selection": "first real post-activation decision_event_id satisfying required-core completeness", "fixtures_qualify": False, "prior_canary_qualifies": False, "preassigned": False},
        "target_maturity": {"predictor_state": "PREDICTOR_COMPLETE_TARGET_PENDING", "mature_state": "PREDICTOR_COMPLETE_TARGET_MATURED", "recording": "separate linked target-observation record keyed by decision_event_id|symbol|target_id|horizon_days", "predictor_snapshot_mutation": False, "authority": "frozen Layer-A market-state target contracts", "producer_calculates_future_target": False, "scanner": "bounded read-only maturity reconciliation during normal current-run operation", "horizons": HORIZONS, "scheduler_started_here": False, "old_historical_folds_reused": False},
        "failure_isolation": [
            {"failure": "storage unavailable", "research_effect": "fail closed, persist/log status if possible, pause research writes", "production_effect": "continue existing production path"},
            {"failure": "serializer failure", "research_effect": "reject temporary record and log exact error", "production_effect": "continue existing production path"},
            {"failure": "provenance failure", "research_effect": "incomplete/fail-closed manifest", "production_effect": "unchanged"},
            {"failure": "required research producer failure", "research_effect": "required block incomplete", "production_effect": "unchanged"},
            {"failure": "optional research producer failure", "research_effect": "invalid or absent only according to frozen disposition", "production_effect": "unchanged"},
            {"failure": "manifest validation failure", "research_effect": "no promotion; status/error recorded", "production_effect": "unchanged"},
        ],
        "health_status": {"read_only": True, "source": "activation status/checkpoint manifest", "fields": ["activation_state", "collection_start", "latest_attempted_decision_event", "latest_committed_snapshot", "complete_snapshot_count", "incomplete_snapshot_count", "required_core_failure_count", "optional_absence_count", "provenance_failure_count", "duplicate_event_rejection_count", "storage_bytes", "last_error", "target_pending_count", "target_matured_count"]},
        "resource_bounds": {"free_disk_floor_gib": 75, "hard_floor_gib": 70, "reserve_gib": 5, "per_event_bytes_budget": 524288, "aggregate_bytes_alert": 10737418240, "aggregate_bytes_hard_cap": 21474836480, "estimated_events_per_day": 193, "estimated_max_block_records_per_day": 1158, "file_partition_count_bound": 4096, "manifest_growth": "append-only partitioned status index with bounded per-event record", "retention": "authoritative evidence retained; no automatic deletion", "floor_violation": "pause/fail closed research persistence while production continues"},
        "storage_layout": {"canonical_root": "artifacts/prospective_research/predictor_authority", "partitioning": ["decision_date", "decision_event_id"], "snapshot_location": "snapshots/decision_date=YYYY-MM-DD/decision_event_id=<id>/snapshot.json", "manifest_location": "completeness/decision_date=YYYY-MM-DD/decision_event_id=<id>/manifest.json", "target_maturity_location": "targets/decision_date=YYYY-MM-DD/decision_event_id=<id>/target_id=<id>/horizon_days=<n>.json", "status_location": "status/activation_state.json and status/progress.json", "temporary_location": "tmp/decision_event_id=<id>/", "single_authority": True},
        "version_pinning": {"authority_contract": "prospective_predictor_authority_v100", "predictor_block_schema": "predictor_record_v100", "snapshot_schema": "snapshot_v100", "completeness_manifest_schema": "completeness_manifest_v100", "provenance_schema": "wave3_provenance_v100", "target_lifecycle_schema": "target_lifecycle_v100", "schema_change": "new version boundary; prior events remain readable under original version; no silent reinterpretation"},
        "producer_version_changes": {"persist_per_event": ["producer_version", "schema_version", "semantic_hash"], "compatibility": "validate before accepting event", "material_semantic_change": "close prior version boundary and start new explicitly versioned authority stream; do not mix as equivalent", "identity_or_grain_change": "new version and explicit workflow acceptance required"},
        "continuity_checks": ["unexpected block disappearance", "required field disappearance", "producer version change", "schema change", "timing authority change", "identity/grain change", "incomplete provenance", "abrupt completeness-state change"],
        "activation_canary": {"required_before_collection": True, "normal_path_event": "new bounded current/prospective event executed through SixLayerDecisionPipeline.decide", "old_persistence_canary_is_activation_proof": False, "required_proofs": ["actual runtime hook", "producer evidence", "snapshot commit", "manifest commit", "duplicate invocation control", "restart/idempotency control", "failure isolation", "production parity"], "failure_injections": ["storage write failure", "duplicate event", "incomplete required block", "invalid optional block", "corrupted temporary snapshot", "restart after partial commit", "provenance rejection"], "isolated_storage": True, "canonical_authority_corruption": False},
        "production_parity": {"with_instrumentation_vs_without": True, "State": "EXACT", "Forecast": "EXACT", "Opportunity": "EXACT", "Construction": "EXACT", "selection": "UNAFFECTED", "valuation": "UNAFFECTED", "execution": "UNAFFECTED", "risk": "UNAFFECTED", "business_logic_copied_into_harness": False},
        "future_readiness": {"evaluator": "read-only prospective readiness evaluator", "inputs": ["complete decision-event count", "target maturity", "required-core completeness", "chronological span", "symbol coverage", "missingness", "future fold feasibility"], "model_fitting": False, "performance_inspection": False, "target_definition_changes": False, "automatic_research_start": False, "future_gate": "DESIGN_POST_V2_PROSPECTIVE_PREDICTIVE_SKILL_PHASE_A_V100"},
        "runtime_states": ["NOT_STARTED", "ACTIVATION_CANARY", "ACTIVE", "PAUSED_RESOURCE", "DEGRADED_RESEARCH_OBSERVABILITY", "STOPPED"],
        "pause_resume": {"preserve": ["prior evidence", "activation marker", "last successful event", "error reason"], "missed_events": "explicitly missing; no silent gap fabrication", "resume": "new post-resume events only unless separately accepted recovery authority exists", "production_decisions": "independent"},
        "workflow_updates_defined": {"workflow_ledger": "record activation authority, persistent owner, collection status, canonical root, and version after acceptance", "workflow_contract": "record activation gate and no-production-dependency rule at activation acceptance", "current_run_workflow_manifest": "record design/frozen authority references and activation status", "derived_ledgers": "record event-local status/checkpoint ownership; long-run events do not become human workflow stages", "implemented_in_this_gate": False},
        "matrix_mapping": {"infrastructure_ready": ["PRE_CONSTRUCTION_DECISION_FREEZE", "provenance:timing_class", "required predictor persistence mechanics", "optional absence semantics", "append-only/idempotent authority mechanics"], "prospective_evidence_accumulating": ["valid decision-event count", "required-core completeness over time", "target maturity", "chronological span", "symbol support", "missingness review"], "research_dataset_ready": ["future fold feasibility", "explicit study authorization"], "requirements_closed_by_design": 0, "evidence_accumulation_requirements_remaining": True},
        "safety": {"historical_replay": 0, "historical_reconstruction": 0, "historical_backfill": 0, "historical_fabrication": 0, "timestamp_fabrication": 0, "proxy_substitution": 0, "new_unfrozen_features": 0, "model_fitting": 0, "performance_scoring": 0, "feature_selection": 0, "horizon_ranking": 0, "option_outcome_reads": 0, "layer_b_response_reads": 0, "production_semantic_mutations": 0, "economic_mutations": 0, "network_external_data": 0, "phase_b": 0, "holdout": False},
        "preserved": {"historical_predictive_study": "NOT_AUTHORIZED_DUE_TO_PREDICTOR_AUTHORITY", "historical_interpretation": "HISTORICAL_PREDICTIVE_SKILL_NOT_IDENTIFIABLE_UNDER_FROZEN_PREDICTOR_AUTHORITY", "layer_b_structure": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "layer_b_response": "COMPLETE_UNIVERSE_RESPONSE_OBSERVATION_NOT_READY", "phase_b": "SEALED", "holdout": "UNEXPOSED"},
        "next_gate": NEXT_GATE,
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN.write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    design_sha = sha(DESIGN)
    result = {"artifact_type": "signalforge_post_v2_prospective_predictor_authority_persistence_activation_design_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "design_artifact": str(DESIGN.resolve()), "design_sha256": design_sha, "frozen_sha256": FROZEN_SHA, "frozen_result_sha256": FROZEN_RESULT_SHA, "activation_owner": "SixLayerDecisionPipeline.decide", "decision_freeze_owner": "DecisionFreezeOwner.commit", "predictor_blocks": 6, "required_blocks": 2, "optional_blocks": 4, "new_producer_contracts": 4, "persistence_only_contracts": 2, "collection_started": False, "activation_canary_designed": True, "long_run_collection": "NOT_STARTED", "model_fits": 0, "performance_scoring": 0, "historical_backfill": 0, "external_data": 0, "phase_b": 0, "holdout": False, "production_semantic_mutations": 0, "economic_mutations": 0, "next_gate": NEXT_GATE, "updated_utc": now}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result_sha = sha(RESULT)
    compact = {**result, "result_sha256": result_sha}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    TERMINAL.joinpath("compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.joinpath("errors.txt").write_text("", encoding="utf-8")
    TERMINAL.joinpath("run_console.txt").write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": result_sha, "design_artifact": str(DESIGN.resolve()), "design_sha256": design_sha, "frozen_sha256": FROZEN_SHA, "activation_owner": "SixLayerDecisionPipeline.decide", "collection_started": False, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        current = json.loads(path.read_text(encoding="utf-8"))
        current["active_next_action"] = NEXT_GATE
        current["active_next_substage_id"] = NEXT_SUBSTAGE
        current["next_gate"] = NEXT_GATE
        current[KEY] = entry
        if path is PROVENANCE:
            current["generated_utc"] = now
        path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    section = (f"## Post-V2 Prospective Predictor Authority Persistence Activation Designed\n\n- Decision: `{DECISION}`; design-only, collection not started.\n- Canonical owner: `src/signalforge/decision_architecture/pipeline.py:SixLayerDecisionPipeline.decide`; freeze owner: `src/signalforge/research/v2/decision_freeze.py:DecisionFreezeOwner.commit`.\n- Frozen six-block contract reused without change: `2` required / `4` optional; activation canary must prove normal-path integration and production parity.\n- Design artifact: `{DESIGN.resolve()}`; SHA-256: `{design_sha}`.\n- Result artifact: `{RESULT.resolve()}`; SHA-256: `{result_sha}`.\n- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Prospective Predictor Authority Persistence Activation Designed" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"decision": DECISION, "design_sha256": design_sha, "result_sha256": result_sha, "next_gate": NEXT_GATE}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
