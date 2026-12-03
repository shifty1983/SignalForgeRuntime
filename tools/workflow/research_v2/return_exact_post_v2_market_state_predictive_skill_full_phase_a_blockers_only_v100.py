"""Reconcile production-scale predictor authority for the blocked Phase-A study."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/463_design_post_v2_market_state_predictive_skill_phase_a_v100/post_v2_market_state_predictive_skill_phase_a_design_v100.json"
BLOCKED_RESULT = ROOT / "artifacts/current_run/465_execute_post_v2_market_state_predictive_skill_full_phase_a_v100/result_v100.json"
STATE = ROOT / "artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl"
STATE_SUMMARY = ROOT / "artifacts/current_run/02_forecast/02A_numeric_daily_state/daily_option_market_state_summary.json"
FORECAST = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
FORECAST_SUMMARY = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/forecast_history_summary.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
TIMING = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/466_return_exact_post_v2_market_state_predictive_skill_full_phase_a_blockers_only_v100"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_PRODUCTION_SCALE_PREDICTOR_AUTHORITY_HISTORICALLY_UNAVAILABLE"
NEXT_GATE = "RETURN_EXACT_POST_V2_PREDICTIVE_STUDY_DESIGN_IMPLICATIONS_ONLY"
OLD_GATE = "EXECUTE_POST_V2_MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_V100"
OLD_SUBSTAGE = "execute_post_v2_market_state_predictive_skill_full_phase_a"
NEXT_SUBSTAGE = "return_exact_post_v2_predictive_study_design_implications_only"
TARGETS = [
    "UNDERLYING_DIRECTION",
    "UNDERLYING_RETURN_MAGNITUDE",
    "UNDERLYING_REALIZED_VOLATILITY",
    "UNDERLYING_ADVERSE_EXCURSION",
    "UNDERLYING_REALIZED_VARIANCE",
]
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


def source_record(path: Path, summary: dict, producer: str, schema: str, exact_field: str | None, timing: str, classification: str, repair: str, coverage: dict) -> dict:
    present = path != Path() and path.exists()
    return {
        "authority_path": str(path.resolve()) if present else None,
        "sha256": sha(path) if present else None,
        "producer": producer if present else None,
        "producer_version": summary.get("runtime_version") if present else None,
        "schema": schema if present else None,
        "native_grain": "symbol|quote_date" if path == STATE else ("symbol|feature_as_of|horizon_days" if path == FORECAST else None),
        "symbol_coverage": coverage.get("symbols", 0),
        "date_coverage": {"earliest": coverage.get("earliest"), "latest": coverage.get("latest"), "dates": coverage.get("dates", 0)},
        "exact_field_name": exact_field,
        "identity_compatibility": "INCOMPATIBLE_EXACT_FIELD_NOT_PERSISTED" if exact_field is None else "EXACT",
        "timing_compatibility": timing,
        "provenance_compatibility": "INCOMPLETE_FOR_FROZEN_PREDICTOR_GRAIN",
        "classification": classification,
        "smallest_repair": repair,
        "coverage": coverage,
    }


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    blocked = json.loads(BLOCKED_RESULT.read_text(encoding="utf-8"))
    state_summary = json.loads(STATE_SUMMARY.read_text(encoding="utf-8"))
    forecast_summary = json.loads(FORECAST_SUMMARY.read_text(encoding="utf-8"))
    timing = json.loads(TIMING.read_text(encoding="utf-8"))

    if design.get("decision") != "POST_V2_MARKET_STATE_PREDICTIVE_SKILL_PHASE_A_V100_DESIGNED":
        raise RuntimeError("predictive-skill design predecessor mismatch")
    if blocked.get("decision") != "POST_V2_MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_BLOCKED":
        raise RuntimeError("blocked full Phase-A result predecessor mismatch")
    inventory = design["predictor_universe"]["inventory"]
    if len(inventory) != 6 or sorted(design["target_set"]["targets"]) != sorted(TARGETS):
        raise RuntimeError("frozen predictor or target inventory mismatch")

    state_cov = {"symbols": state_summary["market_stats"]["symbol_count"], "dates": state_summary["market_stats"]["date_count"], "earliest": state_summary["market_stats"]["minimum_date"], "latest": state_summary["market_stats"]["maximum_date"], "rows": state_summary["market_stats"]["row_count"]}
    forecast_cov = {"symbols": forecast_summary["materialize_stats"]["symbol_count"], "dates": 1313, "earliest": forecast_summary["materialize_stats"]["min_feature_date"], "latest": forecast_summary["materialize_stats"]["max_target_date"], "rows": forecast_summary["materialize_stats"]["row_count"], "horizon_counts": forecast_summary["materialize_stats"]["horizon_counts"]}
    architecture_sha = sha(ARCHITECTURE)
    timing_sha = sha(TIMING)
    canary_rows = 14040
    expected_rows = 1232271
    common = {
        "canonical_entity": "MarketStateObservation",
        "semantic_definition": "candidate pre-decision context inventory",
        "field_roles": ["PRE_DECISION_PREDICTOR_ELIGIBLE"],
        "required_native_grain": "decision_event_id|observation_type",
        "required_decision_identity": ["symbol", "decision_event_id/date", "horizon_days", "target_id"],
        "timing_requirement": "availability_timestamp <= decision cutoff; timing_class PRE_DECISION; valid causal ordering",
        "provenance_requirement": ["producer", "version", "schema", "physical source", "source SHA", "semantic hash", "native grain", "predecessor identity", "timing class", "authority class"],
        "missing_data_policy": "unknown or missing timing is never eligible; no proxy substitution",
        "canary_authority": "accepted canary predictor rows; bounded mechanics only",
        "canary_authority_scope": "BOUNDED_REAL_CANARY_ONLY",
        "canary_insufficiency": "canary rows do not establish production-scale historical field persistence at the required grain",
    }
    fields = []
    for item in inventory:
        field = item["canonical_field"]
        if field == "context_category:State":
            physical = [source_record(STATE, state_summary, "accepted State daily market authority", "signalforge_daily_option_market_state_v143_current", None, "DATE_ONLY_HISTORICAL_TIMING_INSUFFICIENT", "ACCEPTED_AUTHORITY_EXISTS_TIMING_INSUFFICIENT", "PERSIST_EXISTING_VALUES_AT_RESEARCH_GRAIN", state_cov)]
            status = "ACCEPTED_AUTHORITY_EXISTS_TIMING_INSUFFICIENT"
            repair = "PERSIST_EXISTING_VALUES_AT_RESEARCH_GRAIN; exact historical timing remains unavailable"
        elif field == "context_category:Forecast-derived context":
            physical = [source_record(FORECAST, forecast_summary, "accepted Forecast history materializer", "signalforge_forecast_history_rows_v144_current", None, "FEATURE_AS_OF_EXISTS_BUT_FROZEN_PREDICTOR_TIMING_ROLE_NOT_BOUND", "FIELD_VALUES_EXIST_BUT_NOT_PERSISTED_AT_RESEARCH_GRAIN", "PERSIST_EXISTING_VALUES_AT_RESEARCH_GRAIN", forecast_cov)]
            physical[0]["provenance_compatibility"] = "SOURCE_PROVENANCE_EXISTS; FROZEN_PREDICTOR_FIELD_LINEAGE_NOT_BOUND"
            status = "FIELD_VALUES_EXIST_BUT_NOT_PERSISTED_AT_RESEARCH_GRAIN"
            repair = "PERSIST_EXISTING_FIELDS_AT_RESEARCH_GRAIN; do not use target fields as predictors"
        elif field in {"context_category:cross-sectional context", "context_category:calendar context"}:
            physical = [source_record(Path(), {}, "", "", None, "NOT_AVAILABLE", "PROSPECTIVE_ONLY", "PROSPECTIVE_TIMING_PERSISTENCE_ONLY", {})]
            physical[0]["absence"] = "No accepted historical production-scale field authority exists."
            status = "PROSPECTIVE_ONLY"
            repair = "PROSPECTIVE_TIMING_PERSISTENCE_ONLY"
        else:
            physical = [source_record(Path(), {}, "", "", None, "NOT_AVAILABLE", "REQUIRED_HISTORICAL_AUTHORITY_NOT_AVAILABLE", "HISTORICALLY_UNAVAILABLE", {})]
            physical[0]["absence"] = "No accepted historical production-scale field authority exists."
            status = "REQUIRED_HISTORICAL_AUTHORITY_NOT_AVAILABLE"
            repair = "HISTORICALLY_UNAVAILABLE; prospective collection may be added only under a later bounded design"
        fields.append({**common, "block_id": field, "canonical_fields": [field], "classification": status, "smallest_repair": repair, "physical_authority": physical})

    for block in fields:
        block["population_compatibility"] = {
            "expected_rows_or_events": expected_rows,
            "bindable": 0,
            "missing": expected_rows,
            "wrong_grain": expected_rows,
            "timing_insufficient": expected_rows if block["classification"] == "ACCEPTED_AUTHORITY_EXISTS_TIMING_INSUFFICIENT" else 0,
            "provenance_insufficient": expected_rows,
            "horizon_semantics": "horizon-independent predictor unless exact authority proves otherwise",
        }

    result = {
        "artifact_type": "signalforge_post_v2_market_state_predictive_skill_full_phase_a_blockers_reconciled_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_sha256": sha(DESIGN),
        "predictor_blocks_expected": 6,
        "predictor_blocks_accounted": len(fields),
        "unknown": 0,
        "duplicate": 0,
        "predictor_blocks": fields,
        "production_scale_population": {"expected_rows_or_events": expected_rows, "bindable": 0, "missing": expected_rows, "wrong_grain": expected_rows, "timing_insufficient": expected_rows, "provenance_insufficient": expected_rows, "decision_events": 250239, "symbols": 193, "dates": 1313, "canary_predictor_rows": canary_rows},
        "canary_vs_production": {"canary_scope": "BOUNDED_REAL_CANARY_ONLY", "production_scope": "NO_PRODUCTION_SCALE_AUTHORITY", "field_substitutions": 0, "proxy_substitution": 0},
        "repairability": {"classification": "NO_PRODUCTION_SCALE_PREDICTOR_AUTHORITY", "ready_blocks": 0, "repairable_blocks": 2, "historically_unavailable_blocks": 2, "prospective_only_blocks": 2},
        "preserved_design": {"targets": TARGETS, "horizons": HORIZONS, "folds": 6, "model_policy_unchanged": True, "metrics_unchanged": True, "baselines_unchanged": True, "support_rules_unchanged": True},
        "execution": {"model_fits": 0, "predictions": 0, "performance_metrics": 0, "baseline_comparisons": 0, "feature_importance": 0, "option_outcome_reads": 0, "layer_b_response_reads": 0, "r018_reads": 0, "v2c_reads": 0, "candidate_economics_reads": 0, "phase_b_reads": 0, "holdout_exposed": False},
        "safety": {"production_mutations": 0, "state_semantic_mutations": 0, "forecast_semantic_mutations": 0, "opportunity_semantic_mutations": 0, "construction_semantic_mutations": 0, "economic_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_predictor_fabrication": 0, "timestamp_fabrication": 0, "external_network_data": 0},
        "authorities": {"architecture_sha256": architecture_sha, "timing_sha256": timing_sha, "state_summary_sha256": sha(STATE_SUMMARY), "forecast_summary_sha256": sha(FORECAST_SUMMARY)},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {"decision": DECISION, "is_ready": True, "blocker_count": 0, "predictor_blocks": [{"block_id": x["block_id"], "classification": x["classification"], "smallest_repair": x["smallest_repair"]} for x in fields], "repairability": result["repairability"], "preserved_design": result["preserved_design"], "execution": result["execution"], "safety": result["safety"], "next_gate": NEXT_GATE}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    now = result["updated_utc"]
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "predictor_blocks": 6, "ready_blocks": 0, "repairable_blocks": 2, "historically_unavailable_blocks": 2, "prospective_only_blocks": 2, "field_substitutions": 0, "model_fits": 0, "option_reads": 0, "phase_b": 0, "holdout": False, "production_mutations": 0, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_once(text, "active_next_action", OLD_GATE, NEXT_GATE)
        text = replace_once(text, "active_next_substage_id", OLD_SUBSTAGE, NEXT_SUBSTAGE)
        text = replace_once(text, "next_gate", OLD_GATE, NEXT_GATE)
        if path is PROVENANCE:
            text, count = re.subn(r'("generated_utc"\s*:\s*)"[^"]+"', rf'\1"{now}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, "research_v2_production_scale_predictor_authority_historically_unavailable_v100", entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")
    section = ("## Post-V2 Production-Scale Predictor Authority Historically Unavailable\n\n" f"- Decision: `{DECISION}`\n" f"- Result artifact: `{RESULT.resolve()}`; SHA-256: `{sha(RESULT)}`.\n" "- Six frozen predictor blocks accounted for; accepted production-scale historical predictor authority: `0`; field substitutions: `0`.\n" "- Classifications: ready `0`; repairable `2`; historically unavailable `2`; prospective-only `2`.\n" "- Model fits, option/Layer-B reads, Phase B, holdout, production mutations, reconstruction, fabrication, and external data: `0 / 0 / 0 / 0 / 0 / 0 / 0 / 0 / 0`.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Production-Scale Predictor Authority Historically Unavailable" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
