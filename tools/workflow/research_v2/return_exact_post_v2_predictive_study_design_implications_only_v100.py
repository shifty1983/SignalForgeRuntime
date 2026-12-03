"""Return frozen predictive-study design implications after predictor authority reconciliation."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/463_design_post_v2_market_state_predictive_skill_phase_a_v100/post_v2_market_state_predictive_skill_phase_a_design_v100.json"
PREDECESSOR = ROOT / "artifacts/current_run/466_return_exact_post_v2_market_state_predictive_skill_full_phase_a_blockers_only_v100/result_v100.json"
TIMING = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/467_return_exact_post_v2_predictive_study_design_implications_only_v100"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_PREDICTIVE_STUDY_DESIGN_IMPLICATIONS_RECONCILED"
OLD_GATE = "RETURN_EXACT_POST_V2_PREDICTIVE_STUDY_DESIGN_IMPLICATIONS_ONLY"
OLD_SUBSTAGE = "return_exact_post_v2_predictive_study_design_implications_only"
NEXT_GATE = "DESIGN_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_V100"
NEXT_SUBSTAGE = "design_post_v2_prospective_predictor_authority_persistence"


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
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    predecessor = json.loads(PREDECESSOR.read_text(encoding="utf-8"))
    timing = json.loads(TIMING.read_text(encoding="utf-8"))

    if sha(DESIGN) != "b86525745df570e12590684bd300e6f634ab93f31a15b7dd0532b34d298fec4e":
        raise RuntimeError("predictive-skill design SHA mismatch")
    if predecessor.get("decision") != "POST_V2_PRODUCTION_SCALE_PREDICTOR_AUTHORITY_HISTORICALLY_UNAVAILABLE":
        raise RuntimeError("implications predecessor mismatch")
    if predecessor.get("next_gate") != OLD_GATE:
        raise RuntimeError("dispatcher did not resolve the requested implications gate")

    core = set(design["predictor_universe"]["core_predecision_set"])
    optional = set(design["predictor_universe"]["optional_predeclared_blocks"])
    inventory = design["predictor_universe"]["inventory"]
    if len(inventory) != 6 or core | optional != {x["canonical_field"] for x in inventory} or core & optional:
        raise RuntimeError("frozen core/optional predictor partition mismatch")

    states = {item["block_id"]: item["classification"] for item in predecessor["predictor_blocks"]}
    prospective = {
        "context_category:State": {"can_become_authoritative": True, "current_instrumentation": "REAL_ACCEPTED_TIMING_CANARY_ROW", "needed": "prospective exact event and availability persistence at MarketStateObservation grain"},
        "context_category:Forecast-derived context": {"can_become_authoritative": True, "current_instrumentation": "REAL_ACCEPTED_TIMING_CANARY_ROW", "needed": "propagate existing authoritative Forecast as_of and persist availability plus predictor identity at research grain"},
        "context_category:market history": {"can_become_authoritative": True, "current_instrumentation": "CONTRACT_FIXTURE_ONLY", "needed": "producer-specific prospective event/availability persistence and Wave-3 provenance"},
        "context_category:volatility context": {"can_become_authoritative": True, "current_instrumentation": "CONTRACT_FIXTURE_ONLY", "needed": "producer-specific prospective event/availability persistence and Wave-3 provenance"},
        "context_category:cross-sectional context": {"can_become_authoritative": True, "current_instrumentation": "CONTRACT_FIXTURE_ONLY", "needed": "prospective producer, exact decision identity, availability/timing persistence, and Wave-3 provenance"},
        "context_category:calendar context": {"can_become_authoritative": True, "current_instrumentation": "CONTRACT_FIXTURE_ONLY", "needed": "prospective producer, exact decision identity, availability/timing persistence, and Wave-3 provenance"},
    }
    blocks = []
    for item in inventory:
        block_id = item["canonical_field"]
        is_core = block_id in core
        is_optional = block_id in optional
        if block_id == "context_category:State":
            materially_enables = False
            evidence = ["predictor_universe.core_predecision_set contains this block", "predictor_universe.optional_predeclared_blocks does not contain this block", "persistence_status=CANARY_ONLY_NOT_PRODUCTION_SCALE", "timing_class=PRE_DECISION_PREDICTOR_ELIGIBLE", "historical timing authority is date-only and historical timestamp fabrication is forbidden"]
        elif block_id == "context_category:Forecast-derived context":
            materially_enables = True
            evidence = ["predictor_universe.core_predecision_set contains this block", "predictor_universe.optional_predeclared_blocks does not contain this block", "persistence_status=CANARY_ONLY_NOT_PRODUCTION_SCALE", "timing_class=PRE_DECISION_PREDICTOR_ELIGIBLE", "accepted Forecast as_of exists and may be propagated exactly"]
        else:
            materially_enables = False
            evidence = ["predictor_universe.optional_predeclared_blocks contains this block", "predictor_universe.core_predecision_set does not contain this block", "persistence_status=CANARY_ONLY_NOT_PRODUCTION_SCALE", "design production_scale_limitation requires fail-closed full execution until field-level persistence is proven"]
        blocks.append({"block_id": block_id, "frozen_study_role": "REQUIRED_CORE" if is_core else "OPTIONAL_PREDECLARED", "required_for_historical_phase_a": is_core, "omission_permitted_by_frozen_design": is_optional, "exact_design_evidence": evidence, "current_authority_state": states[block_id], "repair_would_materially_enable_frozen_historical_study": materially_enables, "prospective_implication": prospective[block_id]})

    result = {
        "artifact_type": "signalforge_post_v2_predictive_study_design_implications_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_sha256": sha(DESIGN),
        "predecessor_sha256": sha(PREDECESSOR),
        "critical_decision": "FROZEN_DESIGN_PERMITS_ABSENT_OPTIONAL_BLOCKS",
        "predictor_blocks": blocks,
        "state_implication": "HISTORICAL_STATE_TIMING_NOT_REPAIRABLE_WITHOUT_FABRICATION",
        "forecast_context_implication": {"classification": "HISTORICAL_FORECAST_CONTEXT_PERSISTENCE_REPAIRABLE", "source": "accepted Forecast history with authoritative feature_as_of; frozen predictor field identity and research-grain persistence are not yet bound", "timing": "feature_as_of exists; availability persistence/role binding required", "provenance": "source provenance exists; exact predictor field lineage at frozen grain is not persisted"},
        "repair_sufficiency": "REPAIR_TWO_BLOCKS_INSUFFICIENT_BECAUSE_REQUIRED_BLOCKS_REMAIN_UNAVAILABLE",
        "historical_study_authorization": "FROZEN_HISTORICAL_PREDICTIVE_STUDY_NOT_AUTHORIZED",
        "interpretation": "HISTORICAL_PREDICTIVE_SKILL_NOT_IDENTIFIABLE_UNDER_FROZEN_PREDICTOR_AUTHORITY",
        "prospective_implications": {"already_instrumented": ["context_category:State", "context_category:Forecast-derived context"], "requires_new_prospective_persistence_or_producer": ["context_category:market history", "context_category:volatility context", "context_category:cross-sectional context", "context_category:calendar context"], "evidence_required_before_future_study": ["production-scale field rows", "exact decision_event_id lineage", "event_timestamp and availability_timestamp", "valid PRE_DECISION timing class and causal order", "field-role eligibility", "Wave-3 provenance envelope", "full population coverage and deterministic binding", "predeclared study design for any prospective fold construction"], "targets_remain_valid": True, "do_not_reuse_historical_six_fold_boundaries_automatically": True},
        "preserved_design": {"targets": design["target_set"]["targets"], "horizons": design["target_set"]["horizons"], "folds": design["temporal_validation"]["fold_count"], "metrics_unchanged": True, "baselines_unchanged": True, "support_rules_unchanged": True},
        "timing_evidence": {"real_rows": timing["evidence_families"]["real_rows"], "fixture_only_rows": timing["evidence_families"]["contract_fixture_rows"], "historical_timestamp_fabrication": 0},
        "safety": {"model_fits": 0, "predictions": 0, "performance_metrics": 0, "option_reads": 0, "layer_b_response_reads": 0, "phase_b_reads": 0, "holdout_exposed": False, "production_mutations": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "field_substitution": 0, "external_data": 0},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {"decision": DECISION, "is_ready": True, "blocker_count": 0, "critical_decision": result["critical_decision"], "state_implication": result["state_implication"], "forecast_context_implication": result["forecast_context_implication"], "repair_sufficiency": result["repair_sufficiency"], "historical_study_authorization": result["historical_study_authorization"], "interpretation": result["interpretation"], "preserved_design": result["preserved_design"], "safety": result["safety"], "next_gate": NEXT_GATE}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    now = result["updated_utc"]
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "critical_decision": result["critical_decision"], "state_implication": result["state_implication"], "repair_sufficiency": result["repair_sufficiency"], "historical_study_authorization": result["historical_study_authorization"], "model_fits": 0, "option_reads": 0, "phase_b": 0, "holdout": False, "production_mutations": 0, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_once(text, "active_next_action", OLD_GATE, NEXT_GATE)
        text = replace_once(text, "active_next_substage_id", OLD_SUBSTAGE, NEXT_SUBSTAGE)
        text = replace_once(text, "next_gate", OLD_GATE, NEXT_GATE)
        if path is PROVENANCE:
            text, count = re.subn(r'("generated_utc"\s*:\s*)"[^"]+"', rf'\1"{now}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, "research_v2_predictive_study_design_implications_v100", entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")
    section = ("## Post-V2 Predictive Study Design Implications Reconciled\n\n" f"- Decision: `{DECISION}`\n" f"- Result artifact: `{RESULT.resolve()}`; SHA-256: `{sha(RESULT)}`.\n" "- Frozen design explicitly separates required core State/Forecast-derived context from optional predeclared market-history, volatility, cross-sectional, and calendar blocks.\n" "- Historical State timing is not repairable without fabrication; Forecast context persistence is repairable, but the frozen historical study remains unauthorized.\n" "- Targets, horizons, folds, metrics, baselines, and support rules remain unchanged; model fits, option/Layer-B reads, Phase B, holdout, and mutations are `0 / 0 / 0 / false / 0`.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Predictive Study Design Implications Reconciled" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
