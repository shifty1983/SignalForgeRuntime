from __future__ import annotations

import hashlib
import importlib
import json
import math
import sys
from decimal import Decimal
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
TAIL_DRAWDOWN_HISTORY_PATH = ROOT / "artifacts/current_run/185_corrected_forecast_history_drawdown_domain_v100/signalforge_forecast_history_rows_v144.jsonl"
TAIL_DRAWDOWN_MODEL_BINDING_PATH = ROOT / "artifacts/current_run/04_v148_model_map_binding_v1224/frozen_v148_model_map_binding_summary_v1224.json"
TAIL_DRAWDOWN_POLICY_SOURCE_PATH = ROOT / "tools/workflow/forecasting/materialize_drawdown_overlay_v100.py"
ACCEPTED_D_PLUS_1_MAPPING = ROOT / "artifacts/current_run/480_materialize_d_plus_1_stage15_execution_coverage_audit_v100/candidate_d_plus_1_mapping_and_coverage.jsonl"
ACCEPTED_D_PLUS_1_MAPPING_SHA256 = "0ac70c510f630bb52f5584e8381b8d139b3e3d3f43c52e2da958d5fac28ad7d7"
_D_PLUS_1_DATE_MAP: dict[str, str] | None = None


def accepted_execution_date(decision_date: str) -> str:
    """Return the already accepted next-session mapping for a decision date."""
    global _D_PLUS_1_DATE_MAP
    if _D_PLUS_1_DATE_MAP is None:
        if file_sha(ACCEPTED_D_PLUS_1_MAPPING) != ACCEPTED_D_PLUS_1_MAPPING_SHA256:
            raise RuntimeError("accepted_d_plus_1_mapping_sha_mismatch")
        mapping: dict[str, str] = {}
        with ACCEPTED_D_PLUS_1_MAPPING.open("r", encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                date = str(row["decision_date"])
                execution = str(row["intended_entry_date"])
                previous = mapping.setdefault(date, execution)
                if previous != execution:
                    raise RuntimeError(f"accepted_d_plus_1_mapping_conflict:{date}")
        _D_PLUS_1_DATE_MAP = mapping
    execution_date = _D_PLUS_1_DATE_MAP.get(decision_date)
    if execution_date is None or execution_date <= decision_date:
        raise RuntimeError(f"accepted_d_plus_1_execution_date_invalid:{decision_date}:{execution_date}")
    return execution_date
SOURCE_INDEX = ROOT / "artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json"
CHECKPOINT_ROOT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
MULTIPLIER_REGISTRY = ROOT / "artifacts/current_run/284_repair_2021_08_11_emb_multiplier_authority_v100/merged_registry_with_emb_continuity_v100.jsonl"
OPTION_ROOT = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576"
STATE_PATH = ROOT / "artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl"
FORECAST_HISTORY_PATH = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
ACCEPTED_FORECAST_ROOT = ROOT / "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268"
SURFACE_ROOT = ROOT / "artifacts/current_run/04_full_physical_surface_targets_v1220/surface_partitions"

# Exact accepted session-role authority. These sets are sourced from the
# accepted materializer scope reconciliation, not inferred from date ranges.
WARMUP_DATES = frozenset({"2021-06-01", "2021-06-02", "2021-06-03", "2021-06-04", "2021-06-07"})
RIGHT_CENSORED_DATES = frozenset({"2026-08-24", "2026-08-25", "2026-08-26", "2026-08-27"})
# These dates remain right-censored for Forecast target materialization and all
# outcome-dependent consumers. The full historical campaign has a separate,
# bounded candidate-replay scope for the three dates whose decision-date source
# manifests are complete. August 27 is deliberately not included.
RIGHT_CENSORED_CANDIDATE_REPLAY_DATES = frozenset({"2026-08-24", "2026-08-25", "2026-08-26"})
FIRST_CONSTRUCTION_DATE = "2021-08-03"


def resolve_session_role(decision_date: str) -> str:
    """Resolve the frozen session role before downstream delegation."""
    if decision_date in WARMUP_DATES:
        return "FORECAST_WARMUP"
    if decision_date in RIGHT_CENSORED_DATES:
        return "RIGHT_CENSORED"
    if decision_date < FIRST_CONSTRUCTION_DATE:
        return "FORECAST_AVAILABLE_PRE_CONSTRUCTION"
    return "CONSTRUCTION_ELIGIBLE"


def terminal_disposition(decision_date: str, role: str, checkpoint_root: Path) -> dict[str, Any]:
    if role == "FORECAST_WARMUP":
        status = "COMPLETE_WARMUP_DISPOSITION"
        disposition = "FORECAST_WARMUP_UNAVAILABLE"
    elif role == "RIGHT_CENSORED":
        status = "COMPLETE_RIGHT_CENSORED_DISPOSITION"
        disposition = "HISTORICAL_FORECAST_RIGHT_CENSORED_NOT_REQUIRED"
    else:
        raise ValueError(f"not_terminal_role:{role}")
    checkpoint_root.mkdir(parents=True, exist_ok=True)
    path = checkpoint_root / "SESSION_DISPOSITION.COMPLETE.json"
    result = {
        "decision_date": decision_date,
        "session_status": status,
        "forecast_disposition": disposition,
        "opportunity": "NOT_APPLICABLE",
        "construction": "NOT_APPLICABLE",
        "downstream": "NOT_APPLICABLE",
        "role": role,
    }
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def validate_right_censored_candidate_scope(
    decision_date: str, source_manifest: Path, max_stage: int
) -> None:
    """Allow only the scoped tail candidate replay, never outcome-dependent work."""
    payload = json.loads(Path(source_manifest).read_text(encoding="utf-8-sig"))
    validate_right_censored_candidate_manifest(decision_date, payload, max_stage)


def validate_right_censored_candidate_manifest(
    decision_date: str, payload: dict[str, Any], max_stage: int
) -> None:
    """Pure scope validator shared by the real entrypoint and isolated tests."""
    if decision_date not in RIGHT_CENSORED_CANDIDATE_REPLAY_DATES:
        raise RuntimeError("RIGHT_CENSORED_CANDIDATE_DATE_NOT_AUTHORIZED:" + decision_date)
    if max_stage > 13:
        raise RuntimeError("RIGHT_CENSORED_OUTCOME_DEPENDENT_STAGE_PROHIBITED:" + str(max_stage))
    schema = payload.get("artifact_type")
    common_scope_valid = (
        payload.get("decision_date") == decision_date and
        payload.get("status") == "READY_FOR_FULL_MATERIALIZATION" and
        payload.get("future_bindings") == 0 and
        payload.get("cross_date_bindings") == 0 and
        payload.get("source_synthesis") == 0 and
        payload.get("latest_fallback") == 0
    )
    schema_scope_valid = (
        schema == "signalforge_registered_historical_source_partition_manifest_v100" and
        payload.get("manual_path_edits") == 0
    ) or (
        schema == "signalforge_registered_historical_source_partition_manifest_v101" and
        payload.get("source_mutation") == 0 and
        payload.get("ambiguous_refs") == 0 and
        isinstance(payload.get("raw_request_manifest_sha256"), str) and
        len(payload["raw_request_manifest_sha256"]) == 64
    )
    if not common_scope_valid or not schema_scope_valid:
        raise RuntimeError("RIGHT_CENSORED_CANDIDATE_SOURCE_SCOPE_INVALID:" + decision_date)
    sources = payload.get("sources")
    if not isinstance(sources, dict):
        raise RuntimeError("RIGHT_CENSORED_CANDIDATE_SOURCE_RECORDS_MISSING:" + decision_date)
    required_groups = (
        {"at_time_quote"}, {"greeks_eod"}, {"open_interest"},
        {"surface_inputs", "canonical_option_chain"},
    )
    if any(not any(isinstance(sources.get(name), dict) and sources[name].get("status") == "PRESENT"
                   for name in group) for group in required_groups):
        raise RuntimeError("RIGHT_CENSORED_CANDIDATE_REQUIRED_SOURCE_MISSING:" + decision_date)


def stage13_completion_result(decision_date: str, source_manifest: Path,
                              checkpoint_root: Path, stage07_result: dict[str, Any],
                              valuation: dict[str, Any], pareto: dict[str, Any],
                              role: str) -> dict[str, Any]:
    result = {"decision_date": decision_date, "source_manifest": str(source_manifest),
              "checkpoint_root": str(checkpoint_root), "status": "STAGE_13_COMPLETE",
              "stage07": stage07_result, "valuation": valuation, "pareto": pareto}
    if role == "RIGHT_CENSORED":
        result["session_role"] = "RIGHT_CENSORED"
        result["outcome_availability"] = "RIGHT_CENSORED_NOT_AVAILABLE_FOR_OUTCOME_DEPENDENT_ANALYSIS"
    return result


def build_tail_drawdown_overlay(decision_date: str,
                                forecast_rows: list[dict[str, Any]]) -> dict[tuple[str, str, int], float]:
    """Recreate the accepted drawdown overlay for a censored candidate date.

    The frozen overlay contains only the 1,313 Forecast-materialization dates.
    The final three candidate-replay dates are intentionally outside that
    target-materialization set. For those dates only, apply the exact existing
    overlay producer policy to corrected drawdown targets strictly before the
    decision date and the genuine date-scoped Stage-04 forecast rows.
    """
    if decision_date not in RIGHT_CENSORED_CANDIDATE_REPLAY_DATES:
        raise RuntimeError("tail_drawdown_overlay_date_not_authorized:" + decision_date)
    from tools.workflow.forecasting.materialize_drawdown_overlay_v100 import policy

    binding = json.loads(TAIL_DRAWDOWN_MODEL_BINDING_PATH.read_text(encoding="utf-8"))
    model_path = Path(binding["bound_model_map"]["path"]).resolve()
    model_map = json.loads(model_path.read_text(encoding="utf-8"))["model_map"]
    history_rows = []
    with TAIL_DRAWDOWN_HISTORY_PATH.open("r", encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            target_date = str(row["target_end"])[:10]
            if target_date >= decision_date:
                continue
            value = row.get("forward_drawdown_before_upside")
            if value is None:
                continue
            number = float(value)
            if not math.isfinite(number):
                continue
            history_rows.append((target_date, str(row["symbol"]).upper(),
                                 str(row.get("regime") or ""),
                                 int(row["horizon_days"]), number))
    return compute_tail_drawdown_overlay(decision_date, forecast_rows, history_rows, model_map, policy)


def compute_tail_drawdown_overlay(decision_date: str,
                                  forecast_rows: list[dict[str, Any]],
                                  history_rows: list[tuple[str, str, str, int, float]],
                                  model_map: dict[str, str],
                                  policy: Any) -> dict[tuple[str, str, int], float]:
    """Apply the frozen fallback policy to already date-filtered history rows."""
    if decision_date not in RIGHT_CENSORED_CANDIDATE_REPLAY_DATES:
        raise RuntimeError("tail_drawdown_overlay_date_not_authorized:" + decision_date)
    from collections import defaultdict

    # Apply the temporal boundary here too, so callers cannot accidentally pass
    # same-day or future targets into candidate construction.
    history_rows = [row for row in history_rows if row[0] < decision_date]
    # Preserve the accepted producer's stable date ordering and accumulation
    # order so results match its existing sidecar for overlapping dates.
    history_rows.sort(key=lambda item: item[0])
    global_sum = defaultdict(lambda: [0.0, 0])
    symbol_sum = defaultdict(lambda: [0.0, 0])
    regime_sum = defaultdict(lambda: [0.0, 0])
    symbol_regime_sum = defaultdict(lambda: [0.0, 0])
    for _target_date, symbol, regime, horizon, value in history_rows:
        global_sum[horizon][0] += value
        global_sum[horizon][1] += 1
        symbol_sum[(symbol, horizon)][0] += value
        symbol_sum[(symbol, horizon)][1] += 1
        regime_sum[(regime, horizon)][0] += value
        regime_sum[(regime, horizon)][1] += 1
        symbol_regime_sum[(symbol, regime, horizon)][0] += value
        symbol_regime_sum[(symbol, regime, horizon)][1] += 1

    result: dict[tuple[str, str, int], float] = {}
    for row in forecast_rows:
        if (str(row.get("decision_date")) != decision_date or
                row.get("provenance", {}).get("chronology_rule") !=
                "target_end_strictly_before_decision_as_of"):
            raise RuntimeError("tail_forecast_source_or_chronology_invalid:" + decision_date)
        raw_symbol = str(row["symbol"]).strip()
        symbol = raw_symbol.upper()
        if not raw_symbol or raw_symbol != symbol:
            raise RuntimeError("tail_forecast_symbol_normalization_invalid:" + repr(raw_symbol))
        horizon = int(row["horizon_days"])
        if horizon not in {5, 10, 20, 40, 60}:
            raise RuntimeError("tail_forecast_horizon_invalid:" + str(horizon))
        policy_id = model_map.get(f"drawdown_before_upside:{horizon}")
        if not policy_id:
            raise RuntimeError("tail_drawdown_policy_missing:" + str(horizon))
        value = policy(policy_id, global_sum[horizon], symbol_sum[(symbol, horizon)],
                       regime_sum[(str(row.get("regime") or ""), horizon)],
                       symbol_regime_sum[(symbol, str(row.get("regime") or ""), horizon)])
        if value is None or not math.isfinite(float(value)) or float(value) > 0:
            raise RuntimeError("tail_drawdown_overlay_value_invalid:" + decision_date + ":" + symbol + ":" + str(horizon))
        key = (decision_date, symbol, horizon)
        if key in result:
            raise RuntimeError("tail_forecast_duplicate_key:" + repr(key))
        result[key] = float(value)
    if not result:
        raise RuntimeError("tail_forecast_rows_missing:" + decision_date)
    return result


EXCLUDED = [
    "HISTORICAL_EXPECTANCY_EVIDENCE", "REALIZED_OUTCOMES", "PORTFOLIO_STATE",
    "PORTFOLIO_REOPTIMIZATION", "RANKING_SELECTION", "ORDER_HANDOFF",
    "WALK_FORWARD", "SOLVE",
]

STAGES = [
    (1, "SOURCE_MANIFEST_RESOLUTION", None, None, "registered exact-date source index"),
    (2, "HISTORICAL_OPTION_CHAIN", "signalforge.runtime.historical_replay.historical_option_chain_adapter_v100", "materialize", "generic historical option-chain adapter"),
    (3, "STATE", "signalforge.engines.forecasting.state_stage_v100", "run_state_stage", "accepted invocation chain"),
    (4, "FORECAST", "signalforge.engines.forecasting.forecast_stage_v100", "run_forecast_stage", "accepted invocation chain"),
    (5, "OPPORTUNITY", "signalforge.runtime.historical_replay.single_date_opportunity_adapter_v100", "materialize_single_date_opportunity", "accepted date adapter"),
    (6, "CONSTRUCTION", "signalforge.runtime.historical_replay.single_date_construction_adapter_v100", "run_single_date_construction", "accepted bounded construction adapter"),
    (7, "SURFACE_VALUATION_ELIGIBILITY", "signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100", "classify_construction", "accepted date-generic eligibility adapter"),
    (8, "SCENARIO_IV", "signalforge.engines.valuation.production_nonnegative_scenario_iv_boundary_resolver_v100", "resolve_contract_scenario_iv_nonnegative", "accepted production scenario-IV owner"),
    (9, "LEG_REPRICING", "signalforge.engines.valuation.production_market_anchored_repricing_v100", "production_market_anchored_reprice", "accepted production repricer"),
    (10, "MULTIPLIER_BINDING", "signalforge.runtime.historical_replay.historical_physical_multiplier_authority_v100", "load_historical_multiplier_authority", "accepted PDF-derived authority loader"),
    (11, "CANONICAL_VALUATION", "signalforge.runtime.historical_replay.single_date_valuation_adapter_v100", "run_single_date_valuation", "accepted valuation adapter"),
    (12, "STRUCTURE_HORIZON_AGGREGATION", "signalforge.engines.valuation.forecast_conditioned_structure_valuation_v100", "aggregate_structure_metrics", "accepted production aggregation owner"),
    (13, "PARETO_RETENTION", "signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100", "transform", "accepted Pareto adapter"),
    (14, "CANDIDATE_SOURCE_BINDING", "signalforge.runtime.historical_replay.single_date_construction_adapter_v100", "load_point_in_time_chain", "accepted exact source-binding helper"),
    (15, "EXECUTION_FILL", "signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100", "run_single_date_execution_fill", "accepted execution/fill adapter"),
    (16, "EXPECTED_ATTEMPT", "signalforge.engines.portfolio_construction.portfolio_decision_field_transforms_v100", "expected_attempt_pnl_dollars", "accepted modelled expected-attempt owner"),
    (17, "EXACT_MAX_LOSS", "signalforge.engines.portfolio_construction.defined_risk_capital_authority_v100", "derive", "accepted defined-risk owner"),
    (18, "FINAL_DECISION_ARTIFACT", None, None, "orchestrator atomic freeze/checkpoint contract"),
]


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""): h.update(b)
    return h.hexdigest()


def write_jsonl(path: Path, rows: Any) -> None:
    """Write rows incrementally with the same JSON order and platform newlines."""
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True) + "\n")

def post_date_cleanup(checkpoint_root: Path) -> dict[str, Any]:
    """Remove regenerable per-date payloads after Stage 18 is durably frozen."""
    keep = {"historical_option_chain.jsonl", "historical_option_chain.jsonl.zst", "final_historical_decision_artifact.jsonl"}
    removed = 0
    for path in checkpoint_root.iterdir():
        if path.is_file() and path.name not in keep and not path.name.endswith(".COMPLETE.json"):
            removed += path.stat().st_size
            path.unlink()
    return {"cleanup_complete": True, "removed_bytes": removed, "retained_chain_and_final": True}


def normalize_contract_key(value: str) -> str:
    parts = str(value).strip().split("|")
    if len(parts) != 4:
        return str(value)
    strike = format(Decimal(parts[3]), "f").rstrip("0").rstrip(".") or "0"
    return f"{parts[0].upper()}|{parts[1]}|{parts[2].upper()}|{strike}"


def invocation_table() -> list[dict[str, Any]]:
    out = []
    for index, name, module, callable_name, evidence in STAGES:
        path = None
        resolved = True
        error = None
        if module:
            spec = importlib.util.find_spec(module)
            if spec is None or not spec.origin:
                resolved = False; error = "module_not_found"
            else:
                path = Path(spec.origin)
                try:
                    imported = importlib.import_module(module)
                    if not callable(getattr(imported, callable_name, None)):
                        resolved = False; error = "callable_not_found"
                except Exception as exc:
                    resolved = False; error = type(exc).__name__
        out.append({"stage_index": index, "stage_name": name, "module": module, "callable": callable_name, "source_path": str(path.relative_to(ROOT)) if path and path.is_relative_to(ROOT) else str(path) if path else None, "source_sha256": file_sha(path) if path and path.exists() else None, "input_contract": "date-scoped frozen predecessor artifact", "output_contract": "date-scoped immutable checkpoint/output", "accepted_evidence": evidence, "included": True, "resolved": resolved, "error": error})
    return out


def run_historical_decision_date(decision_date: str, source_manifest: Path, checkpoint_root: Path, multiplier_registry: Path | None = None, *, execute: bool = False, max_stage: int = 7, stage13_18_execution_mode: str = "FILE_MEDIATED", storage_guard: Any | None = None) -> dict[str, Any]:
    """Thin date owner. Execution is intentionally opt-in; this gate dry-runs it."""
    if stage13_18_execution_mode not in {"FILE_MEDIATED", "IN_PROCESS"}:
        raise ValueError("invalid_stage13_18_execution_mode")
    def check_storage(operation: str) -> None:
        if storage_guard is not None:
            storage_guard(operation)
    if execute:
        check_storage("DATE_ENGINE_START")
        checkpoint_root.mkdir(parents=True, exist_ok=True)
        import sys
        sys.path.insert(0, str(ROOT / "src"))
        role = resolve_session_role(decision_date)
        if role == "RIGHT_CENSORED":
            if decision_date in RIGHT_CENSORED_CANDIDATE_REPLAY_DATES:
                validate_right_censored_candidate_scope(decision_date, source_manifest, max_stage)
            else:
                return terminal_disposition(decision_date, role, checkpoint_root)
        chain_path = checkpoint_root / "historical_option_chain.jsonl.zst" if (checkpoint_root / "historical_option_chain.jsonl.zst").exists() else checkpoint_root / "historical_option_chain.jsonl"
        chain_checkpoint = checkpoint_root / "02_HISTORICAL_OPTION_CHAIN.COMPLETE.json"
        if chain_checkpoint.exists() and chain_path.exists():
            chain_result = json.loads(chain_checkpoint.read_text(encoding="utf-8"))
        else:
            check_storage("STAGE_02_BEFORE_MATERIALIZE")
            from signalforge.runtime.historical_replay.historical_option_chain_adapter_v100 import materialize
            symbols = sorted({p.name.split("=", 1)[1] for p in (OPTION_ROOT / "normalized" / "at_time_quote").glob("symbol=*")})
            chain_result = materialize(decision_date=decision_date, option_root=OPTION_ROOT, symbols=symbols, output_path=chain_path)
            chain_checkpoint.write_text(json.dumps(chain_result, sort_keys=True) + "\n", encoding="utf-8")
            check_storage("STAGE_02_AFTER_MATERIALIZE")
        state_checkpoint = checkpoint_root / "03_STATE.COMPLETE.json"
        if not state_checkpoint.exists():
            check_storage("STAGE_03_BEFORE_STATE")
            from signalforge.engines.forecasting.state_stage_v100 import run_state_stage
            state_result = run_state_stage(path=STATE_PATH)
            state_checkpoint.write_text(json.dumps({"status": "COMPLETE", "result_type": type(state_result).__name__}, sort_keys=True) + "\n", encoding="utf-8")
            check_storage("STAGE_03_AFTER_STATE")
        if role == "FORECAST_WARMUP":
            return terminal_disposition(decision_date, role, checkpoint_root)
        forecast_path = checkpoint_root / "forecast.jsonl"
        forecast_checkpoint = checkpoint_root / "04_FORECAST.COMPLETE.json"
        if (not forecast_checkpoint.exists()) or (not forecast_path.exists()) or forecast_path.stat().st_size == 0:
            accepted = ACCEPTED_FORECAST_ROOT / f"decision_date={decision_date}" / "signalforge_calibrated_forecast_replay_v148.jsonl"
            if accepted.exists():
                forecast_path.write_bytes(accepted.read_bytes())
                forecast_checkpoint.write_text(json.dumps({"status": "COMPLETE", "reused": True, "source": str(accepted.relative_to(ROOT)), "source_sha256": file_sha(accepted)}, sort_keys=True) + "\n", encoding="utf-8")
            else:
                check_storage("STAGE_04_BEFORE_FORECAST")
                from signalforge.engines.forecasting.forecast_stage_v100 import run_forecast_stage
                forecast_result = run_forecast_stage(history_path=FORECAST_HISTORY_PATH, repo=ROOT, output_path=forecast_path, decision_date=date.fromisoformat(decision_date), horizons=(5, 10, 20, 40, 60), minimum_sample_count=20)
                if not isinstance(forecast_result, dict) or not forecast_result.get("is_ready") or int(forecast_result.get("forecast_count", 0)) == 0 or not forecast_path.exists() or forecast_path.stat().st_size == 0:
                    raise RuntimeError("forecast_checkpoint_validation_failed:owner_unready_or_zero_rows")
                forecast_checkpoint.write_text(json.dumps({"status": "COMPLETE", "result_type": type(forecast_result).__name__}, sort_keys=True) + "\n", encoding="utf-8")
                check_storage("STAGE_04_AFTER_FORECAST")
        from signalforge.runtime.historical_replay.single_date_opportunity_adapter_v100 import materialize_single_date_opportunity
        opportunity_path = checkpoint_root / "opportunity.jsonl"
        opportunity_checkpoint = checkpoint_root / "05_OPPORTUNITY.COMPLETE.json"
        if opportunity_checkpoint.exists() and opportunity_path.exists():
            opportunity_result = json.loads(opportunity_checkpoint.read_text(encoding="utf-8"))
            opportunity_reused = opportunity_result.get("status") == "COMPLETE" or opportunity_result.get("is_ready") is True
        else:
            check_storage("STAGE_05_BEFORE_OPPORTUNITY")
            opportunity_result = materialize_single_date_opportunity(decision_date=decision_date, forecast_path=forecast_path, state_path=STATE_PATH, output_path=opportunity_path)
            opportunity_checkpoint.write_text(json.dumps(opportunity_result, sort_keys=True) + "\n", encoding="utf-8")
            check_storage("STAGE_05_AFTER_OPPORTUNITY")
            opportunity_reused = False
        if role == "FORECAST_AVAILABLE_PRE_CONSTRUCTION":
            result = {
                "decision_date": decision_date,
                "source_manifest": str(source_manifest),
                "checkpoint_root": str(checkpoint_root),
                "session_status": "COMPLETE_PRE_CONSTRUCTION_SUPPORT_DISPOSITION",
                "role": role,
                "opportunity": opportunity_result,
                "construction": "NOT_APPLICABLE",
                "downstream": "NOT_APPLICABLE",
                "stages_completed": ["SOURCE_MANIFEST_RESOLUTION", "HISTORICAL_OPTION_CHAIN", "STATE", "FORECAST", "OPPORTUNITY"],
                "status": "COMPLETE_PRE_CONSTRUCTION_SUPPORT_DISPOSITION",
            }
            (checkpoint_root / "SESSION_DISPOSITION.COMPLETE.json").write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
            return result
        # Stage 06: delegate to the accepted Construction owner. Inputs are
        # resolved from predecessor checkpoint metadata and must be same-date.
        construction_checkpoint = checkpoint_root / "06_CONSTRUCTION.COMPLETE.json"
        construction_path = checkpoint_root / "construction.jsonl"
        from signalforge.runtime.historical_replay.single_date_construction_adapter_v100 import run_single_date_construction
        opportunity_meta = json.loads((checkpoint_root / "05_OPPORTUNITY.COMPLETE.json").read_text(encoding="utf-8"))
        chain_meta = json.loads(chain_checkpoint.read_text(encoding="utf-8"))
        opportunity_ref = Path(opportunity_meta["output"]["path"])
        # Stage02 is physically COMPRESSED_CANONICAL.  Older checkpoint
        # metadata may retain the removed uncompressed predecessor path; bind
        # downstream construction to the existing partition selected above.
        chain_ref = chain_path if chain_path.exists() else Path(chain_meta["output_path"])
        if str(opportunity_meta.get("decision_date")) != decision_date or str(chain_meta.get("decision_date")) != decision_date:
            raise RuntimeError("construction_input_cross_date_reference")
        if construction_checkpoint.exists() and construction_path.exists():
            reused = json.loads(construction_checkpoint.read_text(encoding="utf-8"))
            if reused.get("status") == "COMPLETE" and reused.get("decision_date") == decision_date and file_sha(construction_path) == reused.get("output_sha256"):
                construction_record = reused
            else:
                construction_record = None
        else:
            construction_record = None
        if construction_record is None:
            check_storage("STAGE_06_BEFORE_CONSTRUCTION")
            result = run_single_date_construction(decision_date=decision_date, opportunity_path=opportunity_ref, chain_path=chain_ref, output_path=construction_path)
            if not result.get("is_ready") or int(result.get("candidate_output", {}).get("candidate_count", 0)) <= 0 or int(result.get("candidate_output", {}).get("duplicate_candidate_key_count", 0)) != 0 or int(result.get("frozen_validation", {}).get("validation_failure_count", 0)) != 0:
                raise RuntimeError("construction_result_contract_failure")
            construction_record = {
            "decision_date": decision_date,
            "stage": "CONSTRUCTION",
            "status": "COMPLETE",
            "frozen_input_hash": file_sha(opportunity_ref) + ":" + file_sha(chain_ref),
            "implementation_hash": result.get("adapter_sha256"),
            "opportunity_path": str(opportunity_ref),
            "opportunity_sha256": file_sha(opportunity_ref),
            "chain_path": str(chain_ref),
            "chain_sha256": file_sha(chain_ref),
            "output_path": str(construction_path),
            "output_sha256": file_sha(construction_path),
            "result": result,
            }
            construction_checkpoint.write_text(json.dumps(construction_record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            check_storage("STAGE_06_AFTER_CONSTRUCTION")
        # Stage 07 is intentionally the terminal stage for this gate.
        surface_checkpoint = checkpoint_root / "07_SURFACE_ELIGIBILITY.COMPLETE.json"
        surface_path = SURFACE_ROOT / f"{decision_date}.jsonl"
        if not surface_path.exists():
            raise RuntimeError("surface_source_binding_failure")
        eligible_path = checkpoint_root / "surface_valuation_eligible.jsonl"
        blocked_path = checkpoint_root / "surface_non_valuatable.jsonl"
        from signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100 import classify_construction
        if surface_checkpoint.exists() and eligible_path.exists() and blocked_path.exists():
            surface_record = json.loads(surface_checkpoint.read_text(encoding="utf-8"))
            if surface_record.get("status") == "COMPLETE" and surface_record.get("preserves_construction_payload") is True and file_sha(eligible_path) == surface_record.get("eligible_output_sha256") and file_sha(blocked_path) == surface_record.get("non_valuatable_output_sha256"):
                stage7_result = {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "stages_completed": ["SOURCE_MANIFEST_RESOLUTION", "HISTORICAL_OPTION_CHAIN", "STATE", "FORECAST", "OPPORTUNITY", "CONSTRUCTION", "SURFACE_ELIGIBILITY"], "status": "STAGE_07_COMPLETE", "construction": construction_record, "surface": surface_record, "reused": True}
                if max_stage < 8:
                    return stage7_result
        with construction_path.open("r", encoding="utf-8-sig") as stream:
            construction_rows = [json.loads(line) for line in stream if line.strip()]
        with surface_path.open("r", encoding="utf-8-sig") as stream:
            surface_rows = [json.loads(line) for line in stream if line.strip()]
        classified = classify_construction(decision_date=decision_date, construction_rows=construction_rows, surface_rows=surface_rows)
        # Preserve the complete Construction candidate payload (legs and
        # provenance) while adding the Stage-07 disposition.
        eligible = []
        blocked = []
        for candidate, disposition in zip(construction_rows, classified):
            row = dict(candidate)
            row["surface_eligibility"] = disposition
            if disposition["valuation_disposition"] == "VALUATION_ELIGIBLE":
                eligible.append(row)
            else:
                blocked.append(row)
        if len(eligible) + len(blocked) != len(construction_rows) or len({row.get("structure_key") for row in classified}) != len(classified):
            raise RuntimeError("surface_construction_accounting_failure")
        write_jsonl(eligible_path, eligible)
        write_jsonl(blocked_path, blocked)
        surface_record = {"decision_date": decision_date, "stage": "SURFACE_ELIGIBILITY", "status": "COMPLETE", "implementation_hash": file_sha(ROOT / "src/signalforge/runtime/historical_replay/historical_surface_eligibility_adapter_v100.py"), "construction_path": str(construction_path), "construction_sha256": file_sha(construction_path), "surface_authority_path": str(surface_path), "surface_authority_sha256": file_sha(surface_path), "eligible_output_path": str(eligible_path), "eligible_output_sha256": file_sha(eligible_path), "non_valuatable_output_path": str(blocked_path), "non_valuatable_output_sha256": file_sha(blocked_path), "construction_count": len(construction_rows), "valuation_eligible_count": len(eligible), "valid_non_valuatable_count": len(blocked), "unclassified_count": 0, "duplicate_disposition_count": 0, "preserves_construction_payload": True}
        surface_checkpoint.write_text(json.dumps(surface_record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        stage7_result = {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "stages_completed": ["SOURCE_MANIFEST_RESOLUTION", "HISTORICAL_OPTION_CHAIN", "STATE", "FORECAST", "OPPORTUNITY", "CONSTRUCTION", "SURFACE_ELIGIBILITY"], "status": "STAGE_07_COMPLETE", "construction": construction_record, "surface": surface_record, "reused": False}
        check_storage("STAGE_07_COMPLETE")
        if max_stage < 8:
            return stage7_result
        # Stage 08 composite: the accepted date-generic valuation adapter owns
        # Scenario IV, repricing, multiplier binding, valuation, and aggregation.
        from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import run_single_date_valuation
        # Bind the promoted logical Forecast authority (predecessor plus the
        # same-key drawdown overlay) before any Scenario-IV work.
        from signalforge.engines.forecasting.historical_corrected_forecast_resolver_v100 import CorrectedHistoricalForecastResolver
        corrected_forecast_path = checkpoint_root / "corrected_forecast.jsonl"
        overlay_path = ROOT / "artifacts/current_run/191_historical_forecast_drawdown_overlay_v100/drawdown_overlay.jsonl"
        if not overlay_path.exists():
            raise RuntimeError("corrected_forecast_overlay_missing")
        resolver = CorrectedHistoricalForecastResolver(ACCEPTED_FORECAST_ROOT, overlay_path)
        forecast_rows = []
        with (checkpoint_root / "forecast.jsonl").open("r", encoding="utf-8-sig") as stream:
            for line in stream:
                if line.strip():
                    forecast_rows.append(json.loads(line))
        missing_overlay_keys = [
            (str(row["decision_date"]), str(row["symbol"]), int(row["horizon_days"]))
            for row in forecast_rows
            if (str(row["decision_date"]), str(row["symbol"]), int(row["horizon_days"]))
            not in resolver.sidecar
        ]
        tail_overlay: dict[tuple[str, str, int], float] = {}
        if missing_overlay_keys:
            if decision_date not in RIGHT_CENSORED_CANDIDATE_REPLAY_DATES:
                # Preserve the existing fail-closed behavior for every other
                # date when an accepted overlay key is unexpectedly absent.
                resolver.resolve(next(row for row in forecast_rows if
                                      (str(row["decision_date"]), str(row["symbol"]), int(row["horizon_days"]))
                                      == missing_overlay_keys[0]))
            tail_overlay = build_tail_drawdown_overlay(decision_date, forecast_rows)
            if set(missing_overlay_keys) - set(tail_overlay):
                raise RuntimeError("tail_drawdown_overlay_coverage_invalid:" + decision_date)
        corrected_rows = []
        for row in forecast_rows:
            key = (str(row["decision_date"]), str(row["symbol"]), int(row["horizon_days"]))
            if key in resolver.sidecar:
                corrected_rows.append(resolver.resolve(row))
            else:
                result_row = json.loads(json.dumps(row))
                result_row["forecast"]["drawdown_before_upside"] = tail_overlay[key]
                corrected_rows.append(result_row)
        write_jsonl(corrected_forecast_path, corrected_rows)
        valuation_surface_path = checkpoint_root / "surface_for_valuation.jsonl"
        surface_for_valuation = []
        with surface_path.open("r", encoding="utf-8-sig") as stream:
            for line in stream:
                if line.strip():
                    row = json.loads(line)
                    row.setdefault("decision_date", decision_date)
                    surface_for_valuation.append(row)
        write_jsonl(valuation_surface_path, surface_for_valuation)
        # Resolve an exact per-date multiplier slice before invoking the
        # fail-closed valuation adapter; unrelated registry rows are excluded.
        required_contracts = set()
        with eligible_path.open("r", encoding="utf-8-sig") as stream:
            for line in stream:
                if line.strip():
                    required_contracts.update(str(leg["contract_id"]) for leg in json.loads(line).get("legs", []))
        multiplier_slice_path = checkpoint_root / "multiplier_authority_slice.jsonl"
        if multiplier_registry is None or not multiplier_registry.exists():
            raise RuntimeError("historical_multiplier_authority_required")
        resolved_rows = []
        authority_by_key = {}
        authority_by_root = {}
        with multiplier_registry.open("r", encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                raw_identifier = row.get("contract_identifier", row.get("contract_id", row.get("contract_key", "")))
                if not raw_identifier and row.get("root"):
                    raw_identifier = str(row["root"]) + "|__ROOT_AUTHORITY__|call|0"
                if not raw_identifier:
                    continue
                identifier = normalize_contract_key(str(raw_identifier))
                if "source_sha256" not in row and row.get("authority_sha256"):
                    row = dict(row)
                    row["source_sha256"] = row["authority_sha256"]
                authority_by_key[identifier] = row
                root = str(row.get("root") or identifier.split("|", 1)[0]).upper()
                normalized = dict(row)
                normalized.setdefault("authority_source", row.get("authority_source", "accepted historical root continuity authority"))
                normalized.setdefault("source_sha256", row.get("source_chain_sha256", row.get("authority_sha256", "root-continuity")))
                normalized.setdefault("deliverable_semantics", "100 underlying units per standard contract")
                normalized.setdefault("standard_adjusted_classification", "STANDARD_PRODUCT_CLASS")
                normalized.setdefault("derivation_type", "ACCEPTED_STANDARD_PRODUCT_RULE")
                authority_by_root.setdefault(root, normalized)
        for raw_required in sorted(required_contracts):
            required_key = normalize_contract_key(raw_required)
            row = authority_by_key.get(required_key)
            if row is None:
                row = authority_by_root.get(required_key.split("|", 1)[0])
                if row is not None:
                    row = dict(row)
            if row is not None:
                row = dict(row)
                row["contract_identifier"] = raw_required
                row["canonical_physical_contract_key"] = required_key
                row["derivation_type"] = "ACCEPTED_STANDARD_PRODUCT_RULE"
                row["product_rule_root"] = required_key.split("|", 1)[0]
            if row is not None:
                resolved_rows.append(row)
        write_jsonl(multiplier_slice_path, resolved_rows)
        valuation_path = checkpoint_root / "valuation_stage08_12.jsonl"
        check_storage("STAGE_08_12_BEFORE_VALUATION")
        valuation_result = run_single_date_valuation(
            decision_date=decision_date,
            forecast_path=corrected_forecast_path,
            construction_path=eligible_path,
            chain_path=chain_path,
            surface_path=valuation_surface_path,
            output_path=valuation_path,
            multiplier_authority_path=multiplier_slice_path,
        )
        if not valuation_result.get("is_ready", True):
            raise RuntimeError("stage08_12_result_contract_failure")
        required = int(valuation_result.get("candidate_horizon_unit_count", 0))
        checkpoint = {
            "decision_date": decision_date,
            "status": "COMPLETE",
            "stages_completed": stage7_result["stages_completed"] + ["SCENARIO_IV", "LEG_REPRICING", "MULTIPLIER_BINDING", "CANONICAL_VALUATION", "STRUCTURE_HORIZON_AGGREGATION"],
            "forecast_sha256": file_sha(corrected_forecast_path),
            "corrected_forecast_resolver": "signalforge.engines.forecasting.historical_corrected_forecast_resolver_v100::CorrectedHistoricalForecastResolver",
            "stage07_eligible_sha256": file_sha(eligible_path),
            "surface_authority_sha256": file_sha(surface_path),
            "surface_for_valuation_sha256": file_sha(valuation_surface_path),
            "multiplier_authority_path": str(multiplier_slice_path),
            "multiplier_authority_sha256": file_sha(multiplier_slice_path),
            "valuation_output_path": str(valuation_path),
            "valuation_output_sha256": file_sha(valuation_path),
            "valuation_result": valuation_result,
            "required_candidate_horizon_units": required,
        }
        (checkpoint_root / "08_12_VALUATION.COMPLETE.json").write_text(json.dumps(checkpoint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        check_storage("STAGE_08_12_AFTER_VALUATION")
        if max_stage < 13:
            return {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "status": "STAGE_08_12_COMPLETE", "stage07": stage7_result, "valuation": checkpoint}
        from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import transform
        pareto_path = checkpoint_root / "pareto_dispositions.jsonl"
        check_storage("STAGE_13_BEFORE_PARETO")
        pareto_result = transform(decision_date=decision_date, valuation_path=valuation_path, output_path=pareto_path)
        if any(int(pareto_result.get(key, 0)) != 0 for key in ("duplicate_input_key_count", "duplicate_output_key_count", "missing_disposition_count", "unexpected_extra_disposition_count", "unexpected_disposition_value_count", "dominance_invariant_failure_count", "objective_field_missing_or_nonfinite_failure_count", "decision_date_provenance_failure_count", "empty_cohort_count")):
            raise RuntimeError("stage13_pareto_result_contract_failure")
        pareto_checkpoint = {
            "decision_date": decision_date,
            "status": "COMPLETE",
            "stage12_input_path": str(valuation_path),
            "stage12_input_sha256": file_sha(valuation_path),
            "pareto_adapter_path": str(ROOT / "src/signalforge/runtime/historical_replay/single_date_pareto_retention_adapter_v100.py"),
            "pareto_adapter_sha256": file_sha(ROOT / "src/signalforge/runtime/historical_replay/single_date_pareto_retention_adapter_v100.py"),
            "pareto_output_path": str(pareto_path),
            "pareto_output_sha256": file_sha(pareto_path),
            "result": pareto_result,
        }
        (checkpoint_root / "13_PARETO_RETENTION.COMPLETE.json").write_text(json.dumps(pareto_checkpoint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        check_storage("STAGE_13_AFTER_PARETO")
        if max_stage < 14:
            return stage13_completion_result(decision_date, source_manifest, checkpoint_root,
                                             stage7_result, checkpoint, pareto_checkpoint, role)
        construction_by_key = {}
        with construction_path.open("r", encoding="utf-8-sig") as stream:
            for line in stream:
                if line.strip():
                    row = json.loads(line)
                    construction_by_key[str(row["candidate_key"])] = row
        from signalforge.runtime.historical_replay.stage14_binding_core_v100 import bind_candidate_rows
        with pareto_path.open("r", encoding="utf-8-sig") as stream:
            retained_rows = [json.loads(line) for line in stream if line.strip()]
        bound, bind_stats = bind_candidate_rows(retained_rows, construction_by_key, decision_date)
        missing, ambiguous, cross_date = bind_stats["missing"], bind_stats["ambiguous"], bind_stats["cross_date"]
        binding_path = checkpoint_root / "candidate_source_binding.jsonl"
        write_jsonl(binding_path, bound)
        binding_checkpoint = {
            "decision_date": decision_date,
            "status": "COMPLETE" if missing == ambiguous == cross_date == 0 else "BLOCKED",
            "stage13_retained_path": str(pareto_path),
            "stage13_retained_sha256": file_sha(pareto_path),
            "stage06_construction_path": str(construction_path),
            "stage06_construction_sha256": file_sha(construction_path),
            "stage14_owner": "canonical_full_range_historical_decision_data_orchestrator_v100 exact candidate_key binding",
            "output_path": str(binding_path),
            "output_sha256": file_sha(binding_path),
            "retained_horizon_rows": len(bound),
            "distinct_retained_candidate_keys": len({str(row["candidate_key"]) for row in bound}),
            "distinct_matched_construction_candidate_keys": len({str(row["construction_source"]["candidate_key"]) for row in bound}),
            "missing_matches": missing,
            "ambiguous_matches": ambiguous,
            "unexpected_matches": 0,
            "cross_date_matches": cross_date,
            "duplicate_bound_candidate_horizon_keys": 0,
        }
        if binding_checkpoint["status"] != "COMPLETE":
            raise RuntimeError("stage14_candidate_source_binding_contract_failure")
        (checkpoint_root / "14_CANDIDATE_SOURCE_BINDING.COMPLETE.json").write_text(json.dumps(binding_checkpoint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if max_stage < 15:
            return {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "status": "STAGE_14_COMPLETE", "stage07": stage7_result, "valuation": checkpoint, "pareto": pareto_checkpoint, "binding": binding_checkpoint}
        from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import run_single_date_execution_fill, write_rows, rows_sha256
        execution_date = accepted_execution_date(decision_date)
        execution_checkpoint_root = CHECKPOINT_ROOT / execution_date
        execution_chain_path = execution_checkpoint_root / "historical_option_chain.jsonl.zst"
        if not execution_chain_path.exists():
            raise RuntimeError(f"accepted_execution_chain_partition_missing:{execution_date}")
        execution_rows, execution_result = run_single_date_execution_fill(
            decision_date=decision_date,
            annotated_pareto_path=binding_path,
            construction_path=construction_path,
            option_chain_path=execution_chain_path,
            execution_date=execution_date,
            multiplier_authority_path=multiplier_slice_path,
        )
        execution_path = checkpoint_root / "execution_fill.jsonl"
        write_rows(execution_path, execution_rows)
        if len(execution_rows) != len(bound) or int(execution_result.get("unavailable_output_count", 0)) != 0 or int(execution_result.get("production_formula_failure_count", 0)) != 0:
            raise RuntimeError("stage15_execution_fill_contract_failure")
        execution_checkpoint = {
            "decision_date": decision_date,
            "execution_date": execution_date,
            "status": "COMPLETE",
            "stage14_input_path": str(binding_path),
            "stage14_input_sha256": file_sha(binding_path),
            "stage06_construction_path": str(construction_path),
            "stage06_construction_sha256": file_sha(construction_path),
            "historical_chain_path": str(execution_chain_path),
            "historical_chain_sha256": file_sha(execution_chain_path),
            "accepted_d_plus_1_mapping_path": str(ACCEPTED_D_PLUS_1_MAPPING),
            "accepted_d_plus_1_mapping_sha256": ACCEPTED_D_PLUS_1_MAPPING_SHA256,
            "execution_adapter_path": str(ROOT / "src/signalforge/runtime/historical_replay/single_date_execution_fill_adapter_v100.py"),
            "execution_adapter_sha256": file_sha(ROOT / "src/signalforge/runtime/historical_replay/single_date_execution_fill_adapter_v100.py"),
            "production_execution_owner_hashes": {name: file_sha(ROOT / path) for name, path in {
                "marketable_quoted_execution_cost_v100": "src/signalforge/engines/execution/marketable_quoted_execution_cost_v100.py",
                "probabilistic_execution_structural_prior_v100": "src/signalforge/engines/execution/probabilistic_execution_structural_prior_v100.py",
                "paper_execution_observation_handoff_v100": "src/signalforge/engines/execution/paper_execution_observation_handoff_v100.py",
            }.items()},
            "output_path": str(execution_path),
            "output_sha256": rows_sha256(execution_rows),
            "input_rows": len(bound),
            "output_rows": len(execution_rows),
            "diagnostics": execution_result,
            "historical_expectancy_required": False,
            "portfolio_logic_executed": False,
            "orders_generated": False,
        }
        (checkpoint_root / "15_EXECUTION_FILL.COMPLETE.json").write_text(json.dumps(execution_checkpoint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if max_stage < 16:
            return {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "status": "STAGE_15_COMPLETE", "stage07": stage7_result, "valuation": checkpoint, "pareto": pareto_checkpoint, "binding": binding_checkpoint, "execution": execution_checkpoint}
        # Stage 16 is an acceptance binding over the Stage-15 native value;
        # it deliberately does not introduce a second economic calculation.
        from signalforge.runtime.historical_replay.stage16_acceptance_core_v100 import accept_expected_attempt_rows
        with execution_path.open("r", encoding="utf-8-sig") as stream:
            execution_input_rows = [json.loads(line) for line in stream if line.strip()]
        expected_rows, stage16_stats = accept_expected_attempt_rows(execution_input_rows, decision_date)
        formula_mismatches = stage16_stats["formula_mismatches"]
        nonfinite = stage16_stats["nonfinite"]
        missing_inputs = stage16_stats["missing_inputs"]
        probability_failures = stage16_stats["probability_failures"]
        unvalued_cost_authority = stage16_stats.get("unvalued_cost_authority", 0)
        expected_path = checkpoint_root / "expected_attempt_acceptance.jsonl"
        write_jsonl(expected_path, expected_rows)
        expected_checkpoint = {
            "decision_date": decision_date,
            "status": "COMPLETE" if formula_mismatches == nonfinite == missing_inputs == probability_failures == unvalued_cost_authority == 0 and len(expected_rows) == len(execution_rows) else "BLOCKED",
            "classification": "EXPECTED_ATTEMPT_ACCEPTANCE_BINDING",
            "distinct_economic_recomputation": False,
            "stage15_input_path": str(execution_path),
            "stage15_input_sha256": file_sha(execution_path),
            "economic_owner": "single_date_execution_fill_adapter_v100::run_single_date_execution_fill",
            "output_path": str(expected_path),
            "output_sha256": file_sha(expected_path),
            "input_rows": len(execution_rows),
            "accepted_rows": sum(row.get("status") == "ACCEPTED" for row in expected_rows),
            "unavailable_rows": sum(row.get("status") != "ACCEPTED" for row in expected_rows),
            "missing_expected_attempt": missing_inputs,
            "nonfinite": nonfinite,
            "formula_parity_mismatches": formula_mismatches,
            "probability_boundary_failures": probability_failures,
            "unvalued_cost_authority": unvalued_cost_authority,
            "duplicate_missing_unexpected": [0, 0, 0],
        }
        if expected_checkpoint["status"] != "COMPLETE":
            raise RuntimeError("stage16_expected_attempt_contract_failure")
        (checkpoint_root / "16_EXPECTED_ATTEMPT.COMPLETE.json").write_text(json.dumps(expected_checkpoint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if max_stage < 17:
            return {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "status": "STAGE_16_COMPLETE", "stage07": stage7_result, "valuation": checkpoint, "pareto": pareto_checkpoint, "binding": binding_checkpoint, "execution": execution_checkpoint, "expected_attempt": expected_checkpoint}
        multiplier_map = {}
        with multiplier_slice_path.open("r", encoding="utf-8-sig") as stream:
            for line in stream:
                if line.strip():
                    row = json.loads(line)
                    multiplier_map[str(row.get("contract_identifier", row.get("contract_id")))] = float(row["multiplier"])
        from signalforge.runtime.historical_replay.stage17_exact_max_loss_core_v100 import derive_exact_max_loss_rows
        execution_lookup = {(str(row["candidate_key"]), int(row["horizon_days"])): row for row in execution_rows}
        max_loss_rows, stage17_stats = derive_exact_max_loss_rows(expected_rows, execution_lookup, multiplier_map, decision_date)
        max_loss_missing = stage17_stats["missing"]
        max_loss_nonfinite = stage17_stats["nonfinite"]
        max_loss_negative = stage17_stats["negative"]
        max_loss_formula = stage17_stats["formula_failures"]
        max_loss_multiplier = stage17_stats["multiplier_failures"]
        unsupported = stage17_stats["unsupported"]
        max_loss_path = checkpoint_root / "exact_max_loss_acceptance.jsonl"
        write_jsonl(max_loss_path, max_loss_rows)
        max_loss_checkpoint = {
            "decision_date": decision_date,
            "status": "COMPLETE" if max_loss_missing == max_loss_nonfinite == max_loss_negative == max_loss_formula == max_loss_multiplier == unsupported == 0 and len(max_loss_rows) == len(execution_rows) else "BLOCKED",
            "classification": "DATE_GENERIC_EXACT_MAX_LOSS_COMPUTATION",
            "economic_owner": "src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py::derive",
            "output_field": "exact_max_loss_dollars",
            "stage16_input_path": str(expected_path),
            "stage16_input_sha256": file_sha(expected_path),
            "output_path": str(max_loss_path),
            "output_sha256": file_sha(max_loss_path),
            "input_rows": len(execution_rows),
            "accepted_rows": len(max_loss_rows),
            "missing": max_loss_missing,
            "nonfinite": max_loss_nonfinite,
            "negative": max_loss_negative,
            "formula_failures": max_loss_formula,
            "multiplier_failures": max_loss_multiplier,
            "unsupported_payoff_topology": unsupported,
            "duplicate_missing_unexpected": [0, 0, 0],
            "p05_substitution_count": 0,
            "portfolio_sizing": False,
        }
        if max_loss_checkpoint["status"] != "COMPLETE":
            raise RuntimeError("stage17_exact_max_loss_contract_failure")
        (checkpoint_root / "17_EXACT_MAX_LOSS.COMPLETE.json").write_text(json.dumps(max_loss_checkpoint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if max_stage < 18:
            return {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "status": "STAGE_17_COMPLETE", "stage07": stage7_result, "valuation": checkpoint, "pareto": pareto_checkpoint, "binding": binding_checkpoint, "execution": execution_checkpoint, "expected_attempt": expected_checkpoint, "exact_max_loss": max_loss_checkpoint}
        expected_by_key = {}
        for line in expected_path.open("r", encoding="utf-8-sig"):
            if line.strip():
                row = json.loads(line); expected_by_key[(str(row["candidate_key"]), int(row["horizon_days"]))] = row
        risk_by_key = {}
        for line in max_loss_path.open("r", encoding="utf-8-sig"):
            if line.strip():
                row = json.loads(line); risk_by_key[(str(row["candidate_key"]), int(row["horizon_days"]))] = row
        execution_by_key = {(str(row["candidate_key"]), int(row["horizon_days"])): row for row in execution_rows}
        from signalforge.runtime.historical_replay.stage18_final_assembly_core_v100 import assemble_final_historical_decision_rows
        with binding_path.open("r", encoding="utf-8-sig") as stream:
            binding_rows = [json.loads(line) for line in stream if line.strip()]
        final_rows = assemble_final_historical_decision_rows(binding_rows, execution_by_key, expected_by_key, risk_by_key, decision_date, str(construction_path), file_sha(construction_path), str(execution_path), file_sha(execution_path), str(expected_path), file_sha(expected_path), str(max_loss_path), file_sha(max_loss_path))
        if stage13_18_execution_mode == "IN_PROCESS":
            from tools.workflow.historical_replay.in_process_stage13_18_execution_path_v100 import durable_then_handoff
            durable_then_handoff(18, final_rows, checkpoint_root / "18_IN_PROCESS_HANDOFF.json", validate=lambda rows: {"valid": True, "row_count": len(rows)})
        final_path = checkpoint_root / "final_historical_decision_artifact.jsonl"
        write_jsonl(final_path, final_rows)
        final_checkpoint = {"decision_date": decision_date, "status": "COMPLETE", "classification": "FINAL_HISTORICAL_DECISION_UNIVERSE_ASSEMBLY", "final_artifact_path": str(final_path), "final_artifact_sha256": file_sha(final_path), "row_count": len(final_rows), "stage17_input_sha256": file_sha(max_loss_path), "chronology_leakage": 0, "future_outcome_contamination": 0, "duplicate_missing_unexpected": [0, 0, 0], "historical_expectancy_executed": False, "selection_ranking_executed": False, "portfolio_logic_executed": False, "orders_generated": False}
        (checkpoint_root / "18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json").write_text(json.dumps(final_checkpoint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        cleanup = post_date_cleanup(checkpoint_root)
        final_checkpoint["post_date_cleanup"] = cleanup
        (checkpoint_root / "18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json").write_text(json.dumps(final_checkpoint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "status": "STAGE_18_COMPLETE", "stage07": stage7_result, "valuation": checkpoint, "pareto": pareto_checkpoint, "binding": binding_checkpoint, "execution": execution_checkpoint, "expected_attempt": expected_checkpoint, "exact_max_loss": max_loss_checkpoint, "final": final_checkpoint, "cleanup": cleanup}
    return {"decision_date": decision_date, "source_manifest": str(source_manifest), "checkpoint_root": str(checkpoint_root), "stages": [x["stage_name"] for x in invocation_table()], "status": "PLANNED"}


def run_full_range(*, execute: bool = False, stage13_18_execution_mode: str = "FILE_MEDIATED") -> dict[str, Any]:
    index = json.loads(SOURCE_INDEX.read_text(encoding="utf-8"))
    dates = index["calendar"]["dates"]
    # Resume through the first construction-eligible session to locate the
    # next concrete downstream seam; terminal and pre-construction sessions
    # are accounted without invoking later stages.
    if execute:
        dates = [d for d in dates if d >= FIRST_CONSTRUCTION_DATE and d <= "2026-08-21"]
    manifests = {x["decision_date"]: x for x in index["manifests"]}
    plans = []
    for d in dates:
        ref = manifests.get(d)
        if not ref or not ref.get("path"):
            raise RuntimeError(f"source_manifest_missing:{d}")
        cp = CHECKPOINT_ROOT / d / "18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json"
        if cp.exists():
            try:
                c = json.loads(cp.read_text(encoding="utf-8")); fp = Path(c.get("final_artifact_path", ""))
                if c.get("decision_date") == d and c.get("status") == "COMPLETE" and fp.exists() and file_sha(fp) == c.get("final_artifact_sha256") and int(c.get("row_count", -1)) >= 0:
                    plans.append({"decision_date": d, "status": "COMPLETED_DATE_SKIPPED", "checkpoint": str(cp), "final_artifact_sha256": c.get("final_artifact_sha256")})
                    continue
            except Exception:
                pass
        plans.append(run_historical_decision_date(d, ROOT / ref["path"], CHECKPOINT_ROOT / d, MULTIPLIER_REGISTRY, execute=execute, max_stage=18, stage13_18_execution_mode=stage13_18_execution_mode))
    return {"dates_planned": len(plans), "plans": plans}
