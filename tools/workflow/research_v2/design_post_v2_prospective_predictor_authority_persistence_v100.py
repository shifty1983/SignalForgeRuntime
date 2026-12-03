"""Design additive prospective predictor-authority persistence."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FROZEN_DESIGN = ROOT / "artifacts/current_run/463_design_post_v2_market_state_predictive_skill_phase_a_v100/post_v2_market_state_predictive_skill_phase_a_design_v100.json"
IMPLICATIONS = ROOT / "artifacts/current_run/467_return_exact_post_v2_predictive_study_design_implications_only_v100/result_v100.json"
TIMING = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
OUT = ROOT / "artifacts/current_run/468_design_post_v2_prospective_predictor_authority_persistence_v100"
DESIGN = OUT / "post_v2_prospective_predictor_authority_persistence_design_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_V100_DESIGNED"
OLD_GATE = "DESIGN_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_V100"
OLD_SUBSTAGE = "design_post_v2_prospective_predictor_authority_persistence"
NEXT_GATE = "EXECUTE_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_CANARY_V100"
NEXT_SUBSTAGE = "execute_post_v2_prospective_predictor_authority_persistence_canary"
FROZEN_DESIGN_SHA = "b86525745df570e12590684bd300e6f634ab93f31a15b7dd0532b34d298fec4e"
TARGETS = ["UNDERLYING_DIRECTION", "UNDERLYING_RETURN_MAGNITUDE", "UNDERLYING_REALIZED_VOLATILITY", "UNDERLYING_ADVERSE_EXCURSION", "UNDERLYING_REALIZED_VARIANCE"]
HORIZONS = [5, 10, 20, 40, 60]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, field: str, old: str, new: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"{re.escape(old)}"'
    updated, count = re.subn(pattern, rf'\1"{new}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"missing workflow field {field}={old}")
    return updated


def append_object(text: str, key: str, entry: dict) -> str:
    if f'"{key}"' in text:
        raise RuntimeError(f"workflow entry already exists: {key}")
    pos = text.rfind("}")
    prefix = text[:pos].rstrip()
    if not prefix.endswith(","):
        prefix += ","
    return prefix + "\n  " + json.dumps(key) + ": " + json.dumps(entry, indent=2).replace("\n", "\n  ") + "\n" + text[pos:]


def main() -> int:
    frozen = json.loads(FROZEN_DESIGN.read_text(encoding="utf-8"))
    implications = json.loads(IMPLICATIONS.read_text(encoding="utf-8"))
    timing = json.loads(TIMING.read_text(encoding="utf-8"))
    architecture = json.loads(ARCHITECTURE.read_text(encoding="utf-8"))
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    if sha(FROZEN_DESIGN) != FROZEN_DESIGN_SHA:
        raise RuntimeError("frozen predictive design SHA mismatch")
    if implications.get("decision") != "POST_V2_PREDICTIVE_STUDY_DESIGN_IMPLICATIONS_RECONCILED":
        raise RuntimeError("design-implications predecessor mismatch")
    if implications.get("critical_decision") != "FROZEN_DESIGN_PERMITS_ABSENT_OPTIONAL_BLOCKS":
        raise RuntimeError("frozen optionality conclusion mismatch")
    if len(frozen["predictor_universe"]["inventory"]) != 6 or frozen["target_set"]["targets"] != TARGETS:
        raise RuntimeError("frozen six-block or target contract mismatch")

    blocks = [
        {"block_id": "context_category:State", "role": "REQUIRED_CORE", "historical_authority_class": "ACCEPTED_AUTHORITY_EXISTS_TIMING_INSUFFICIENT", "native_values": "canonical State producer output; frozen predictor subfield names must be emitted by the producer-owned contract", "native_grain": "State producer observation grain", "research_grain": "decision_event_id|symbol|predictor_block|predictor_field", "producer": "src/signalforge/engines/forecasting/state_stage_v100.py:run_state_stage", "producer_event": "State producer authoritative observation/completion event", "availability_event": "State producer availability event before PRE_CONSTRUCTION_DECISION_FREEZE", "timing_class": "PRE_DECISION", "identity": "decision_event_id + market_state_observation_id/evidence_id", "persistence_seam": "State producer emission before Forecast consumption", "new_producer_needed": False, "prospective_requirement": "Persist exact event and availability timestamps, field role, timing class, identity, and provenance without changing State values."},
        {"block_id": "context_category:Forecast-derived context", "role": "REQUIRED_CORE", "historical_authority_class": "FIELD_VALUES_EXIST_BUT_NOT_PERSISTED_AT_RESEARCH_GRAIN", "native_values": "canonical Forecast output and existing authoritative as_of; no research-layer recomputation", "native_grain": "symbol|feature_as_of|horizon_days for existing history; future producer output grain", "research_grain": "decision_event_id|symbol|predictor_block|predictor_field|horizon_semantics where applicable", "producer": "src/signalforge/engines/forecasting/forecast_stage_v100.py:run_forecast_stage", "producer_event": "existing authoritative Forecast as_of propagated exactly", "availability_event": "Forecast accepted-output availability before PRE_CONSTRUCTION_DECISION_FREEZE", "timing_class": "PRE_DECISION", "identity": "decision_event_id + forecast evidence identity + symbol; horizon only when field semantics require it", "persistence_seam": "Forecast output envelope before Opportunity consumption", "new_producer_needed": False, "prospective_requirement": "Propagate as_of and persist exact canonical fields, availability, lineage, and provenance at research grain."},
        {"block_id": "context_category:market history", "role": "OPTIONAL_PREDECLARED", "historical_authority_class": "REQUIRED_HISTORICAL_AUTHORITY_NOT_AVAILABLE", "native_values": "exact canonical market-history fields to be declared by the accepted producer contract; no inferred fields", "native_grain": "producer-native market observation grain", "research_grain": "decision_event_id|symbol|predictor_block|predictor_field", "producer": "new producer contract required; no accepted producer currently bound", "producer_event": "authoritative market observation event", "availability_event": "producer availability event before DecisionFreeze", "timing_class": "PRE_DECISION", "identity": "decision_event_id + market_state_observation_id/evidence_id", "persistence_seam": "new producer emission before pre-construction freeze", "new_producer_needed": True, "prospective_requirement": "Persist only explicitly accepted canonical fields with exact source semantics and missing-data disposition."},
        {"block_id": "context_category:volatility context", "role": "OPTIONAL_PREDECLARED", "historical_authority_class": "REQUIRED_HISTORICAL_AUTHORITY_NOT_AVAILABLE", "native_values": "exact canonical volatility-context fields to be declared by the accepted producer contract; no target/IV/post-decision substitution", "native_grain": "producer-native volatility observation grain", "research_grain": "decision_event_id|symbol|predictor_block|predictor_field", "producer": "new producer contract required; no accepted producer currently bound", "producer_event": "authoritative volatility observation/computation event", "availability_event": "producer availability event before DecisionFreeze", "timing_class": "PRE_DECISION", "identity": "decision_event_id + market_state_observation_id/evidence_id", "persistence_seam": "new volatility producer emission before pre-construction freeze", "new_producer_needed": True, "prospective_requirement": "Persist genuinely pre-decision values only; future realized volatility, variance, option IV, and Surface response are excluded."},
        {"block_id": "context_category:cross-sectional context", "role": "OPTIONAL_PREDECLARED", "historical_authority_class": "PROSPECTIVE_ONLY", "native_values": "exact frozen cross-sectional fields; same-time universe membership must be producer-authoritative", "native_grain": "same-time cross-sectional universe observation grain", "research_grain": "decision_event_id|symbol|predictor_block|predictor_field|universe_membership_identity", "producer": "new cross-sectional producer/persistence seam required", "producer_event": "same-time universe computation event", "availability_event": "cross-sectional output availability before DecisionFreeze", "timing_class": "PRE_DECISION", "identity": "decision_event_id + symbol + cross-sectional evidence identity", "persistence_seam": "cross-sectional producer output before pre-construction freeze", "new_producer_needed": True, "prospective_requirement": "Persist membership authority and universe definition with no future-universe leakage."},
        {"block_id": "context_category:calendar context", "role": "OPTIONAL_PREDECLARED", "historical_authority_class": "PROSPECTIVE_ONLY", "native_values": "exact frozen calendar-context fields only; weekday/month/expiration/holiday are not assumed", "native_grain": "calendar producer decision-event grain", "research_grain": "decision_event_id|symbol|predictor_block|predictor_field", "producer": "new calendar producer/persistence seam required", "producer_event": "calendar evaluation event for the decision event", "availability_event": "calendar output availability before DecisionFreeze", "timing_class": "PRE_DECISION", "identity": "decision_event_id + calendar evidence identity", "persistence_seam": "calendar context emission before pre-construction freeze", "new_producer_needed": True, "prospective_requirement": "Persist only fields explicitly frozen and produced prospectively; no historical mathematical derivation."},
    ]
    for block in blocks:
        block["provenance"] = ["producer", "producer_version", "schema_version", "physical_source_reference", "physical_sha where applicable", "semantic_hash", "evidence identity", "predecessor identity", "decision_event_id", "native_grain", "research_grain", "event timestamp source", "availability timestamp source", "timing_class", "field_role", "authority_class"]
        block["field_role"] = "PRE_DECISION_PREDICTOR_ELIGIBLE"

    research_schema = {
        "snapshot": {"identity": "decision_event_id", "immutability": "append-only; correction only by explicit supersession/versioning", "boundary": "PRE_CONSTRUCTION_DECISION_FREEZE", "fields": ["decision_event_id", "decision_cutoff_timestamp", "snapshot_id", "snapshot_version", "snapshot_status", "created_at"]},
        "predictor_record": {"identity": "decision_event_id|symbol|predictor_block|predictor_field", "fields": ["decision_event_id", "symbol", "evidence_id", "producer_identity", "predictor_block", "predictor_field", "value", "value_type", "event_timestamp", "availability_timestamp", "timing_class", "field_role", "native_grain", "research_grain", "predecessor_identity", "producer_version", "schema_version", "physical_source_reference", "physical_sha", "semantic_hash", "authority_class", "source_value_hash", "supersedes_record_id"], "horizon_rule": "include horizon only when the canonical predictor field is horizon-specific; never infer horizon"},
        "completeness_manifest": {"identity": "decision_event_id|snapshot_version", "block_states": ["COMPLETE_AUTHORITATIVE", "COMPLETE_OPTIONAL_ABSENT", "REQUIRED_FIELD_MISSING", "TIMING_INSUFFICIENT", "PROVENANCE_INCOMPLETE", "PRODUCER_NOT_AVAILABLE", "INVALID_IDENTITY"], "research_usable_state": "all required blocks complete or explicitly valid; optional blocks may be COMPLETE_OPTIONAL_ABSENT", "fail_closed": True},
        "target_maturity": ["PREDICTOR_COMPLETE_TARGET_PENDING", "PREDICTOR_COMPLETE_TARGET_MATURED"],
    }
    design = {
        "artifact_type": "signalforge_post_v2_prospective_predictor_authority_persistence_design_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "authoritative_predecessors": {"frozen_predictive_design": {"path": str(FROZEN_DESIGN.resolve()), "sha256": sha(FROZEN_DESIGN)}, "implications": {"path": str(IMPLICATIONS.resolve()), "sha256": sha(IMPLICATIONS)}, "timing_authority": {"path": str(TIMING.resolve()), "sha256": sha(TIMING)}, "architecture": {"path": str(ARCHITECTURE.resolve()), "sha256": sha(ARCHITECTURE)}, "data_gap_matrix": {"path": str(MATRIX.resolve()), "sha256": sha(MATRIX)}},
        "predictor_blocks": blocks,
        "required_blocks": ["context_category:State", "context_category:Forecast-derived context"],
        "optional_predeclared_blocks": ["context_category:market history", "context_category:volatility context", "context_category:cross-sectional context", "context_category:calendar context"],
        "decision_freeze": {"cut": "PRE_CONSTRUCTION_DECISION_FREEZE", "eligibility": "availability_timestamp <= decision_cutoff_timestamp AND causal ordering valid AND field role permits predictor use AND decision lineage exact", "equal_timestamp_rule": "explicit causal authority required", "unknown_timing": "ineligible"},
        "research_schema": research_schema,
        "snapshot_semantics": {"one_immutable_snapshot_per_decision_event": True, "post_decision_enrichment_prohibited": True, "source_value_parity_required": True, "value_mismatches": 0, "identity_mismatches": 0, "grain_mismatches": 0},
        "evidence_accumulation": {"first_valid_event": "FIRST_PROSPECTIVE_PREDICTOR_AUTHORITY_COMPLETE_DECISION_EVENT", "start_condition": "first event produced after this persistence mechanism is accepted and active", "historical_start_date": None, "old_six_fold_boundaries_reused": False, "future_fold_contract": "new prespecified temporal evaluation contract required after support accumulates"},
        "future_study_readiness": {"requires": ["valid decision-event count", "required predictor completeness", "target maturity by horizon", "chronological span", "symbol support", "future fold feasibility", "missingness review"], "duration_only_rule": False, "horizon_60": "target maturity later than horizon 5; incomplete windows excluded"},
        "future_dataset_builder": {"status": "DESIGN_ONLY", "join_keys": ["decision_event_id", "symbol", "target_id", "horizon_days"], "predictor_input": "immutable pre-decision predictor snapshot", "target_input": "matured frozen market-state target", "candidate_key": False, "fuzzy_join": False},
        "canary_design": {"scope": "bounded current/prospective no-network", "real_producer_rows": ["State", "Forecast"], "contract_fixture_only": ["market history", "volatility context", "cross-sectional context", "calendar context"], "positive_controls": ["valid required block", "valid optional absence", "exact producer value round trip", "availability before freeze", "exact decision identity", "complete provenance", "immutable snapshot", "target pending", "target matured after horizon"], "negative_controls": ["missing required block", "required mislabeled optional", "post-freeze predictor", "fabricated timestamp", "wrong decision_event_id", "wrong symbol", "duplicate field", "wrong producer", "wrong grain", "source mismatch", "missing provenance", "future target predictor", "invented optionality", "fixture persisted as research", "snapshot rewrite after outcome", "historical row inserted"], "model_fits": 0, "metrics": 0},
        "stream_and_scale": {"format": "append-only JSONL or equivalent structured row store", "expected_records_per_event": "1 snapshot + up to 6 block completeness records plus predictor field records", "observed_decision_event_rate_basis": "193 symbols across 1,317 daily State dates; approximately 193 decision events per active day", "approximate_max_block_records_per_day": 1158, "indexing": ["decision_event_id", "snapshot_id", "symbol", "predictor_block", "predictor_field", "availability_timestamp", "snapshot_status"], "storage_class": "file-backed durable research authority; provenance retained"},
        "failure_semantics": {"research_persistence_fail_closed": True, "production_decision_logic_unchanged": True, "required_authority_unavailable": "mark snapshot incomplete and continue production only according to existing contract where safe", "silent_production_change": False},
        "matrix_mapping": {"requirement_keys_addressed": ["context_category:State", "context_category:Forecast-derived context", "context_category:market history", "context_category:volatility context", "context_category:cross-sectional context", "context_category:calendar context", "PRE_CONSTRUCTION_DECISION_FREEZE", "provenance:timing_class"], "new_producer_requirements": ["market history", "volatility context", "cross-sectional context", "calendar context"], "persistence_only_requirements": ["State", "Forecast-derived context"], "timing_requirements": ["event_timestamp", "availability_timestamp", "timing_class", "causal order", "decision cutoff"]},
        "preserved": {"targets": TARGETS, "horizons": HORIZONS, "historical_folds": 6, "layer_b_structure": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "layer_b_response": "NOT_READY", "historical_state_repair": "NOT_REPAIRABLE_WITHOUT_FABRICATION", "historical_forecast_repair": "DEFER_HISTORICAL_FORECAST_REPAIR", "feature_engineering": 0},
        "safety": {"historical_replay": 0, "historical_reconstruction": 0, "historical_fabrication": 0, "timestamp_fabrication": 0, "proxy_substitution": 0, "new_feature_engineering": 0, "model_fitting": 0, "performance_scoring": 0, "option_outcome_reads": 0, "layer_b_response_reads": 0, "production_semantic_mutations": 0, "economic_mutations": 0, "external_data": 0, "phase_b": 0, "holdout": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN.write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_prospective_predictor_authority_persistence_design_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "design_artifact": str(DESIGN.resolve()), "design_sha256": sha(DESIGN), "predictor_blocks": 6, "required_blocks": 2, "optional_blocks": 4, "new_producer_requirements": 4, "persistence_only_requirements": 2, "model_fits": 0, "option_reads": 0, "layer_b_response_reads": 0, "phase_b": 0, "holdout": False, "production_mutations": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "next_gate": NEXT_GATE, "updated_utc": design["updated_utc"]}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "design_artifact", "design_sha256", "predictor_blocks", "required_blocks", "optional_blocks", "new_producer_requirements", "persistence_only_requirements", "model_fits", "option_reads", "layer_b_response_reads", "phase_b", "holdout", "production_mutations", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(design, indent=2) + "\n", encoding="utf-8")

    now = design["updated_utc"]
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "design_artifact": str(DESIGN.resolve()), "design_sha256": sha(DESIGN), "predictor_blocks": 6, "required_blocks": 2, "optional_blocks": 4, "new_producer_requirements": 4, "persistence_only_requirements": 2, "model_fits": 0, "option_reads": 0, "phase_b": 0, "holdout": False, "production_mutations": 0, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_once(text, "active_next_action", OLD_GATE, NEXT_GATE)
        text = replace_once(text, "active_next_substage_id", OLD_SUBSTAGE, NEXT_SUBSTAGE)
        text = replace_once(text, "next_gate", OLD_GATE, NEXT_GATE)
        if path is PROVENANCE:
            text, count = re.subn(r'("generated_utc"\s*:\s*)"[^"]+"', rf'\1"{now}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, "research_v2_prospective_predictor_authority_persistence_v100", entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")
    section = ("## Post-V2 Prospective Predictor Authority Persistence Designed\n\n" f"- Decision: `{DECISION}`\n" f"- Design artifact: `{DESIGN.resolve()}`; SHA-256: `{sha(DESIGN)}`.\n" "- Six frozen predictor blocks preserved: required core `2`, optional predeclared `4`; no new predictors or historical repair.\n" "- Additive immutable pre-decision snapshot, per-event completeness manifest, producer-owned persistence seams, and target pending/matured states designed.\n" "- Model fitting, option/Layer-B reads, Phase B, holdout, production mutations, historical replay/reconstruction/fabrication, and external data: `0 / 0 / 0 / false / 0 / 0 / 0 / 0 / 0`.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Prospective Predictor Authority Persistence Designed" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
