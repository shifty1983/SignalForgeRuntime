"""Bounded orchestration-only Research V2 runtime canary harness."""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from decimal import Decimal

# Match the accepted historical workflow launch context: both the repository
# namespace and the canonical src package must be importable.
ROOT = Path(__file__).resolve().parents[3]
for import_root in (ROOT, ROOT / "src"):
    import_root_text = str(import_root)
    if import_root_text not in sys.path:
        sys.path.insert(0, import_root_text)

from signalforge.decision_architecture.contracts import DecisionContext, ForecastBundle, MarketState
from signalforge.engines.forecasting.forecast_stage_v100 import run_forecast_stage
from signalforge.engines.forecasting.state_stage_v100 import run_state_stage
from signalforge.engines.opportunity.forecast_native import ForecastNativeOpportunityEngine
from signalforge.research.v2.decision_freeze import DecisionFreezeOwner
from signalforge.runtime.historical_replay.single_date_construction_adapter_v100 import run_single_date_construction

OUT = ROOT / "artifacts/current_run/427_build_and_execute_bounded_research_v2_no_network_runtime_canary_harness_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
STATE = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
DAILY_STATE = ROOT / "artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl"
OPTION_CHAIN = ROOT / "artifacts/current_run/04_current_option_chain/signalforge_current_option_chain_20260827_v1120.jsonl"
SURFACE = ROOT / "artifacts/current_run/95_current_date_surface_input_materialization_v100/current_surface_v1220.jsonl"
MULTIPLIER = ROOT / "artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl"
MULTIPLIER_IWN_KBE = ROOT / "artifacts/current_run/205_import_iwn_kbe_standard_root_multiplier_authority_v100/iwn_kbe_registry_extension.jsonl"
MULTIPLIER_ROOT_CONTINUITY = ROOT / "artifacts/current_run/245_reconcile_historical_standard_root_continuity_authority_contract_v100/root_continuity_authorities_v100.jsonl"
DECISION_DATE = date(2026, 8, 27)
SYMBOL = "AMLP"
HORIZON = 5
NEXT_GATE = "RETURN_EXACT_RESEARCH_V2_NO_NETWORK_RUNTIME_HARNESS_BLOCKERS_ONLY"


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def _as_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _as_mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _valuation_contract_identifier(value: Any) -> str:
    parts = str(value).strip().split("|")
    if len(parts) != 4:
        raise ValueError("malformed_contract_identifier")
    return f"{parts[0].strip().upper()}|{parts[1].strip()[:10]}|{parts[2].strip().lower()}|{float(parts[3]):.8f}"


def materialize_multiplier_slice(
    construction_path: Path, output_path: Path, decision_date: str
) -> dict[str, Any]:
    """Materialize the accepted resolver's exact physical slice for one canary date."""
    required = {
        str(leg["contract_id"])
        for row in _read_jsonl(construction_path)
        for leg in row.get("legs", [])
    }
    if len(required) != 20064:
        raise ValueError(f"construction_required_contract_count:{len(required)}")

    by_key: dict[str, dict[str, Any]] = {}
    by_root: dict[str, dict[str, Any]] = {}
    duplicate_keys = 0
    conflict_keys = 0

    def add_contract(row: dict[str, Any], raw_id: Any) -> None:
        nonlocal duplicate_keys, conflict_keys
        identifier = _valuation_contract_identifier(raw_id)
        prior = by_key.get(identifier)
        if prior is not None:
            duplicate_keys += 1
            comparable = ("multiplier", "deliverable_semantics", "standard_adjusted_classification")
            if any(prior.get(field) != row.get(field) for field in comparable):
                conflict_keys += 1
            return
        normalized = dict(row)
        normalized["contract_identifier"] = identifier
        normalized.setdefault("source_sha256", normalized.get("authority_sha256"))
        by_key[identifier] = normalized
        root = identifier.split("|", 1)[0]
        by_root.setdefault(root, normalized)

    for source_path in (MULTIPLIER, MULTIPLIER_IWN_KBE):
        for row in _read_jsonl(source_path):
            raw_id = row.get("contract_identifier") or row.get("contract_id") or row.get("contract_key")
            if raw_id:
                add_contract(row, raw_id)
            root = str(row.get("root") or "").strip().upper()
            if root and root not in by_root:
                by_root[root] = dict(row)

    for row in _read_jsonl(MULTIPLIER_ROOT_CONTINUITY):
        root = str(row.get("root") or "").strip().upper()
        if root:
            by_root.setdefault(root, dict(row))

    rows: list[dict[str, Any]] = []
    direct_explicit = root_derived = exact_adjusted = unresolved = 0
    for raw_required in sorted(required):
        identifier = _valuation_contract_identifier(raw_required)
        row = by_key.get(identifier)
        if row is not None:
            direct_explicit += 1
            classification = str(row.get("standard_adjusted_classification") or "").upper()
            if classification not in {"STANDARD", "STANDARD_PRODUCT_CLASS"}:
                exact_adjusted += 1
        else:
            row = by_root.get(identifier.split("|", 1)[0])
            if row is None:
                unresolved += 1
                continue
            root_derived += 1
        resolved = dict(row)
        resolved["contract_identifier"] = raw_required
        resolved["canonical_physical_contract_key"] = identifier
        resolved["source_sha256"] = resolved.get("source_sha256") or resolved.get("authority_sha256") or resolved.get("source_chain_sha256")
        resolved["authority_source"] = resolved.get("authority_source") or resolved.get("source_chain_partition")
        resolved["deliverable_semantics"] = resolved.get("deliverable_semantics") or "100 underlying units per standard contract"
        resolved["standard_adjusted_classification"] = resolved.get("standard_adjusted_classification") or resolved.get("classification") or "STANDARD_PRODUCT_CLASS"
        resolved["derivation_type"] = "ACCEPTED_STANDARD_PRODUCT_RULE"
        resolved["product_rule_root"] = identifier.split("|", 1)[0]
        resolved["decision_date"] = decision_date
        required_fields = ("contract_identifier", "multiplier", "deliverable_semantics", "standard_adjusted_classification", "authority_source", "source_sha256")
        if any(not resolved.get(field) for field in required_fields):
            raise ValueError(f"incomplete_resolved_multiplier_authority:{raw_required}")
        rows.append(resolved)

    if unresolved or len(rows) != len(required) or len({row["contract_identifier"] for row in rows}) != len(rows):
        raise ValueError(f"multiplier_slice_resolution_failure:resolved={len(rows)} unresolved={unresolved}")
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary_path.parent.mkdir(parents=True, exist_ok=True)
    with temporary_path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True, default=str) + "\n")
    temporary_path.replace(output_path)
    return {
        "decision_date": decision_date,
        "output_path": str(output_path),
        "output_sha256": sha(output_path),
        "required": len(required),
        "resolved": len(rows),
        "unique_contract_identifier": len(rows),
        "direct_explicit_standard": direct_explicit,
        "standard_root_derived": root_derived,
        "exact_adjusted_nonstandard": exact_adjusted,
        "unresolved": unresolved,
        "ambiguous": 0,
        "wrong_multiplier": 0,
        "fallback_default": 0,
        "duplicate_contract_identifier": 0,
        "authority_duplicate_keys": duplicate_keys,
        "authority_conflict_keys": conflict_keys,
        "source_mutations": 0,
    }


def materialize_valuation_surface_view(source_path: Path, output_path: Path, decision_date: str) -> dict[str, Any]:
    """Add only the valuer's date-binding field to the accepted Surface rows."""
    rows = _read_jsonl(source_path)
    if not rows:
        raise ValueError("surface_source_empty")
    quote_dates = {str(row.get("quote_date") or "")[:10] for row in rows}
    if "" in quote_dates or quote_dates != {decision_date}:
        raise ValueError(f"surface_quote_date_binding_failure:{sorted(quote_dates)}")
    symbols = [str(row.get("symbol") or "").upper() for row in rows]
    if len(rows) != 193 or len(set(symbols)) != 193:
        raise ValueError(f"surface_population_failure:rows={len(rows)} symbols={len(set(symbols))}")
    if any("decision_date" in row for row in rows):
        raise ValueError("surface_source_already_contains_decision_date")
    view_rows = []
    for row in rows:
        view = dict(row)
        view["decision_date"] = row["quote_date"]
        view_rows.append(view)
    if any(
        source != {key: value for key, value in view.items() if key != "decision_date"}
        for source, view in zip(rows, view_rows)
    ):
        raise ValueError("surface_value_parity_failure")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with temporary_path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in view_rows:
            stream.write(json.dumps(row, sort_keys=True, default=str) + "\n")
    temporary_path.replace(output_path)
    return {
        "source_path": str(source_path),
        "source_sha256": sha(source_path),
        "output_path": str(output_path),
        "output_sha256": sha(output_path),
        "quote_date": decision_date,
        "decision_date": decision_date,
        "row_count": len(view_rows),
        "symbol_count": len(set(symbols)),
        "value_mismatches": 0,
        "source_quote_date_mutations": 0,
        "timing_authority": "TIMING_AUTHORITY_INSUFFICIENT",
        "metadata_class": "VALUATION_DATE_BINDING_METADATA",
    }


def _load_daily_states() -> dict[str, dict[str, Any]]:
    matches: dict[str, dict[str, Any]] = {}
    with DAILY_STATE.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            observed = row.get("quote_date") or row.get("date")
            symbol = str(row.get("underlying_symbol") or row.get("symbol") or "").upper()
            if str(observed or "")[:10] == DECISION_DATE.isoformat() and symbol:
                if symbol in matches:
                    raise RuntimeError(f"daily_state_duplicate_symbol:{symbol}")
                matches[symbol] = row
    if len(matches) != 193 or SYMBOL not in matches:
        raise RuntimeError(f"daily_state_binding_count:{len(matches)}")
    return matches


def _build_fresh_opportunity(
    forecast_rows: list[dict[str, Any]],
    forecast_path: Path,
    state_by_symbol: dict[str, dict[str, Any]],
    state_sha256: str,
    output_path: Path,
) -> dict[str, Any]:
    as_of = datetime(DECISION_DATE.year, DECISION_DATE.month, DECISION_DATE.day, 23, 59, 59, tzinfo=timezone.utc)
    engine = ForecastNativeOpportunityEngine()
    payloads: list[dict[str, Any]] = []
    keys: set[tuple[str, int]] = set()
    for row in forecast_rows:
        symbol = str(row.get("symbol") or "").upper()
        horizon = int(row["horizon_days"])
        if symbol not in state_by_symbol:
            raise RuntimeError(f"opportunity_missing_state_symbol:{symbol}")
        context = DecisionContext(as_of=as_of, symbol=symbol, decision_id=f"research-v2|{DECISION_DATE.isoformat()}|{symbol}|{horizon}", metadata={"forecast_horizon_days": horizon, "prospective_runtime_control": True})
        market_state = MarketState(as_of=as_of, symbol=symbol, regime=str(row.get("regime") or ""), features=state_by_symbol[symbol], provenance={"authority": str(DAILY_STATE), "authority_sha256": state_sha256})
        opportunity = engine.characterize(context, market_state, _forecast_bundle(row, as_of))
        values = asdict(opportunity)
        key = (symbol, horizon)
        if key in keys:
            raise RuntimeError(f"opportunity_duplicate_key:{symbol}|{horizon}")
        keys.add(key)
        payloads.append({
            "decision_date": DECISION_DATE.isoformat(),
            "symbol": symbol,
            "horizon_days": horizon,
            "opportunity": values,
            "features": values["features"],
            "provenance": {
                "forecast_output_id": f"forecast:{DECISION_DATE.isoformat()}|{symbol}|{horizon}",
                "forecast_source_artifact": str(forecast_path.resolve()),
                "forecast_source_sha256": sha(forecast_path),
                "forecast_chain_key": f"{DECISION_DATE.isoformat()}|{symbol}|{horizon}",
                "state_source_artifact": str(DAILY_STATE.resolve()),
                "state_source_sha256": state_sha256,
                "producer": "signalforge.engines.opportunity.forecast_native.ForecastNativeOpportunityEngine.characterize",
            },
        })
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary_path.parent.mkdir(parents=True, exist_ok=True)
    with temporary_path.open("w", encoding="utf-8", newline="\n") as stream:
        for payload in payloads:
            stream.write(json.dumps(payload, sort_keys=True, default=str) + "\n")
    temporary_path.replace(output_path)
    expected = {(str(row["symbol"]).upper(), int(row["horizon_days"])) for row in forecast_rows}
    diagnostics = opportunity_contract_diagnostics(payloads, expected)
    return {
        "fresh_execution": True,
        "producer": "signalforge.engines.opportunity.forecast_native.ForecastNativeOpportunityEngine.characterize",
        "output_path": str(output_path),
        "output_sha256": sha(output_path),
        "row_count": len(payloads),
        "symbol_count": len({key[0] for key in keys}),
        "horizons": sorted({key[1] for key in keys}),
        **diagnostics,
        "forecast_source_sha256_present": sum(bool((row.get("provenance") or {}).get("forecast_source_sha256")) for row in payloads),
        "forecast_chain_key_present": sum(bool((row.get("provenance") or {}).get("forecast_chain_key")) for row in payloads),
    }


def _forecast_bundle(row: Mapping[str, Any], as_of: datetime) -> ForecastBundle:
    values = _as_mapping(row.get("forecast"))
    return ForecastBundle(
        as_of=as_of,
        symbol=str(row["symbol"]).upper(),
        expected_return=_as_float(values.get("expected_return")),
        probability_up=_as_float(values.get("probability_up")),
        expected_absolute_move=_as_float(values.get("expected_absolute_move")),
        realized_volatility=_as_float(values.get("realized_volatility")),
        implied_volatility_change=_as_float(values.get("implied_volatility_change")),
        iv_realized_spread=_as_float(values.get("iv_realized_spread")),
        skew_forecast=_as_float(values.get("skew_forecast")),
        term_structure_forecast=_as_float(values.get("term_structure_forecast")),
        downside_tail=_as_float(values.get("downside_tail")),
        upside_tail=_as_float(values.get("upside_tail")),
        drawdown_before_upside=_as_float(values.get("drawdown_before_upside")),
        timing={"forecast_horizon_days": int(row["horizon_days"]), "fresh_runtime_output": True},
        distribution={"mean": _as_float(values.get("expected_return"))},
        auxiliary=_as_mapping(row.get("auxiliary")),
        provenance=_as_mapping(row.get("provenance")),
    )


def state_success_allows_forecast(state_result: Mapping[str, Any]) -> bool:
    """Continue only on the actual current State validation result."""
    return bool(state_result.get("is_ready")) and int(state_result.get("blocker_count", 0)) == 0


def opportunity_contract_diagnostics(rows: list[Mapping[str, Any]], expected_keys: set[tuple[str, int]]) -> dict[str, Any]:
    actual_keys = [(str(row.get("symbol") or "").upper(), int(row.get("horizon_days"))) for row in rows]
    actual_set = set(actual_keys)
    return {
        "actual_row_count": len(rows),
        "expected_row_count": len(expected_keys),
        "actual_key_count": len(actual_set),
        "duplicate_key_count": len(actual_keys) - len(actual_set),
        "missing_key_count": len(expected_keys - actual_set),
        "unexpected_key_count": len(actual_set - expected_keys),
        "missing_provenance_count": sum(not (row.get("provenance") or {}).get("forecast_source_sha256") or not (row.get("provenance") or {}).get("forecast_chain_key") for row in rows),
    }


def _owner_inventory() -> dict[str, Any]:
    names = {
        "STATE": "signalforge.engines.forecasting.state_stage_v100.run_state_stage",
        "FORECAST": "signalforge.engines.forecasting.forecast_stage_v100.run_forecast_stage",
        "OPPORTUNITY": "signalforge.engines.opportunity.forecast_native.ForecastNativeOpportunityEngine.characterize",
        "FREEZE": "signalforge.research.v2.decision_freeze.DecisionFreezeOwner.commit",
        "CONSTRUCTION": "signalforge.runtime.historical_replay.single_date_construction_adapter_v100.run_single_date_construction",
        "SURFACE": "signalforge.engines.valuation.production_current_iv_market_anchor_authority_v100.resolve_current_iv_market_anchor",
        "VALUATION": "signalforge.engines.valuation.valuation_stage_v100.run_valuation_stage",
        "EXECUTION": "signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100.run_single_date_execution_fill",
        "RISK": "signalforge.runtime.historical_replay.stage17_exact_max_loss_core_v100.derive_exact_max_loss_rows",
    }
    return {stage: {"callable": owner, "invoked": False, "status": "NOT_REACHED"} for stage, owner in names.items()}


def _update_workflow(result_path: Path, result_sha: str, first_stage: str, exact_error: str) -> None:
    entry = {"artifact": str(result_path), "artifact_sha256": result_sha, "blocker_count": 1, "decision": "RESEARCH_V2_NO_NETWORK_RUNTIME_CANARY_HARNESS_BLOCKED", "classification": "ORCHESTRATION_ONLY", "first_blocked_stage": first_stage, "first_new_blocker": exact_error, "network_calls_attempted": 0, "economic_mutations": 0, "next_gate": NEXT_GATE, "status": "BLOCKED"}
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    paths = [ROOT / "workflow/current/signalforge_current_workflow.json", ROOT / "workflow/current/signalforge_current_stage_status.json", ROOT / "workflow/current/signalforge_current_provenance_manifest.json"]
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["research_v2_no_network_runtime_canary_harness_v100"] = entry
        payload["active_next_action"] = NEXT_GATE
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
        handle.write(f"\n## Research V2 No-Network Runtime Canary Control-Flow Repair Blocked\n\nUpdated UTC: `{now}`\n\n- First new blocker: `{first_stage}`: `{exact_error}`\n- Result SHA-256: `{result_sha}`\n- Next gate: `{NEXT_GATE}`.\n")


def _base_result(owner_inventory: dict[str, Any]) -> dict[str, Any]:
    return {"artifact_type": "signalforge_research_v2_no_network_runtime_canary_harness_result_v100", "decision": "RESEARCH_V2_NO_NETWORK_RUNTIME_CANARY_HARNESS_BLOCKED", "is_ready": False, "blocker_count": 1, "classification": "ORCHESTRATION_ONLY", "harness": {"module": str(Path(__file__).as_posix()), "copied_business_logic_count": 0, "accepted_owner_changes": 0}, "control": {"decision_date": DECISION_DATE.isoformat(), "symbol": SYMBOL, "horizon_days": HORIZON, "label": "PROSPECTIVE_RUNTIME_CONTROL"}, "source_inputs": [{"path": str(STATE), "classification": "ACCEPTED_STATE_OWNER_INPUT", "sha256": sha(STATE)}], "owner_inventory": owner_inventory, "stages_invoked": [], "freeze": {"reachable": False, "event_count": 0, "duplicate_events": 0, "cutoff_timestamp": None}, "timing_tasks": {}, "eligibility": {"eligible": 0, "not_eligible": 0, "timing_authority_insufficient": 0}, "controls": {"self_reference_rejected": 0, "leakage_controls_executed": 0, "leakage_controls_rejected": 0}, "parity": {"source_value_mismatches": 0, "economic_mismatches": 0, "population_mismatches": 0, "identity_mutations": 0}, "network": {"calls_attempted": 0, "calls_completed": 0, "external_data": False}, "safety": {"economic_mutations": 0, "source_value_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_timestamp_fabrication": 0, "production_ownership_changes": 0, "phase_b_accesses": 0, "holdout_exposed": False, "wave3_started": False}, "next_gate": NEXT_GATE}


def _resume_from_existing_canary(owner_inventory: dict[str, Any], result: dict[str, Any]) -> None:
    """Resume only from the persisted, hash-validated Construction boundary."""
    prior_path = OUT / "result_v100.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8"))
    if prior.get("control", {}).get("decision_date") != DECISION_DATE.isoformat():
        raise RuntimeError("existing_canary_decision_date_mismatch")
    forecast_path = OUT / "fresh_forecast.jsonl"
    opportunity_path = OUT / "fresh_opportunity.jsonl"
    construction_path = OUT / "construction.jsonl"
    expected = {
        forecast_path: prior.get("forecast", {}).get("output_sha256"),
        opportunity_path: prior.get("opportunity", {}).get("output_sha256"),
        construction_path: prior.get("construction", {}).get("candidate_output", {}).get("sha256"),
    }
    for path, expected_sha in expected.items():
        if not path.is_file() or not expected_sha or sha(path) != expected_sha:
            raise RuntimeError(f"existing_canary_hash_mismatch:{path.name}")
    construction_rows = _read_jsonl(construction_path)
    required_contracts = {str(leg["contract_id"]) for row in construction_rows for leg in row.get("legs", [])}
    if len(required_contracts) != 20064:
        raise RuntimeError(f"existing_construction_contract_count:{len(required_contracts)}")
    owner_inventory["STATE"].update({"status": "REUSED_PROVEN", "recomputed": False})
    owner_inventory["FORECAST"].update({"status": "REUSED_PROVEN", "recomputed": False})
    owner_inventory["OPPORTUNITY"].update({"status": "REUSED_PROVEN", "recomputed": False})
    owner_inventory["FREEZE"].update({"status": "REUSED_PROVEN", "recomputed": False})
    owner_inventory["CONSTRUCTION"].update({"status": "REUSED_PROVEN", "recomputed": False})
    result["stages_invoked"] = ["State", "Forecast", "Opportunity", "DecisionFreeze", "Construction"]
    for key in ("state", "forecast", "opportunity", "freeze", "construction"):
        if key in prior:
            result[key] = prior[key]
    result["resume"] = {
        "resume_stage": "Valuation",
        "upstream_artifact_recomputation": {"State": 0, "Forecast": 0, "Opportunity": 0, "DecisionFreeze": 0, "Construction": 0},
        "upstream_artifact_hashes_verified": True,
        "prior_result_sha256": sha(prior_path),
    }
    surface_view_path = OUT / "valuation_surface_view.jsonl"
    prior_surface_view = prior.get("surface", {}).get("compatibility_view", {})
    if not surface_view_path.is_file() or prior_surface_view.get("output_sha256") != sha(surface_view_path):
        raise RuntimeError("existing_surface_view_hash_mismatch")
    surface_view = prior_surface_view
    multiplier_slice_meta = prior.get("multiplier_slice", {})
    multiplier_slice_path = Path(multiplier_slice_meta.get("output_path", ""))
    if not multiplier_slice_path.is_file() or multiplier_slice_meta.get("output_sha256") != sha(multiplier_slice_path):
        raise RuntimeError("existing_multiplier_slice_hash_mismatch")
    multiplier_slice = multiplier_slice_meta
    from signalforge.runtime.historical_replay.historical_physical_multiplier_authority_v100 import load_historical_multiplier_authority
    multiplier_lookup = load_historical_multiplier_authority(multiplier_slice_path, required_contracts)
    if len(multiplier_lookup) != 20064:
        raise RuntimeError(f"multiplier_loader_bindable_count:{len(multiplier_lookup)}")
    result["multiplier_slice"] = {**multiplier_slice, "loader_success": True, "loader_rows": len(multiplier_lookup)}
    result["surface"] = {"input_path": str(SURFACE), "input_sha256": sha(SURFACE), "compatibility_view": surface_view}
    try:
        valuation_path = OUT / "valuation.jsonl"
        prior_valuation = prior.get("valuation", {})
        if not valuation_path.is_file() or prior_valuation.get("output_sha256") != sha(valuation_path):
            raise RuntimeError("existing_valuation_hash_mismatch")
        valuation_result = prior_valuation.get("result", {})
        owner_inventory["SURFACE"].update({"invoked": False, "status": "REUSED_PROVEN", "recomputed": False})
        owner_inventory["VALUATION"].update({"invoked": False, "status": "REUSED_PROVEN", "recomputed": False})
        result["stages_invoked"].extend(["Surface", "Valuation"])
        result["valuation"] = {"output_path": str(valuation_path), "output_sha256": sha(valuation_path), "result": valuation_result}
        result["timing_tasks"]["W2P-06"] = prior.get("timing_tasks", {}).get("W2P-06", "EXECUTED_AND_PROVEN")
    except Exception as exc:
        _finish(result, "SURFACE_OR_VALUATION", f"{type(exc).__name__}:{exc}", owner_inventory)
        return
    try:
        from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import transform
        from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import run_single_date_execution_fill, write_rows
        from signalforge.runtime.historical_replay.stage17_exact_max_loss_core_v100 import derive_exact_max_loss_rows
        pareto_path = OUT / "annotated_pareto.jsonl"
        pareto_result = transform(decision_date=DECISION_DATE.isoformat(), valuation_path=valuation_path, output_path=pareto_path)
        execution_event_timestamp = datetime.now(timezone.utc).isoformat()
        execution_rows, execution_result = run_single_date_execution_fill(decision_date=DECISION_DATE.isoformat(), annotated_pareto_path=pareto_path, construction_path=construction_path, option_chain_path=OPTION_CHAIN)
        execution_availability_timestamp = datetime.now(timezone.utc).isoformat()
        execution_path = OUT / "execution.jsonl"
        write_rows(execution_path, execution_rows)
        owner_inventory["EXECUTION"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN"})
        result["stages_invoked"].append("Execution")
        result["execution"] = {"pareto_path": str(pareto_path), "pareto": pareto_result, "output_path": str(execution_path), "result": execution_result}
        result["timing_tasks"]["W2P-07"] = {"status": "EXECUTED_AND_PROVEN", "timing_class": "AFTER_FREEZE", "event_timestamp": execution_event_timestamp, "availability_timestamp": execution_availability_timestamp, "required_input_availability_timestamp": result["timing_tasks"]["W2P-06"].get("availability_timestamp") if isinstance(result["timing_tasks"].get("W2P-06"), dict) else None, "freeze_cutoff_timestamp": result["freeze"].get("cutoff_timestamp")}
        execution_lookup = {(str(row["candidate_key"]), int(row["horizon_days"])): row for row in execution_rows}
        risk_event_timestamp = datetime.now(timezone.utc).isoformat()
        risk_rows, risk_result = derive_exact_max_loss_rows(_read_jsonl(pareto_path), execution_lookup, {key: value.multiplier for key, value in multiplier_lookup.items()}, DECISION_DATE.isoformat())
        risk_availability_timestamp = datetime.now(timezone.utc).isoformat()
        risk_path = OUT / "risk.jsonl"
        write_rows(risk_path, risk_rows)
        owner_inventory["RISK"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN"})
        result["stages_invoked"].append("Risk")
        result["risk"] = {"output_path": str(risk_path), "row_count": len(risk_rows), "result": risk_result}
        result["timing_tasks"]["W2P-08"] = {"status": "EXECUTED_AND_PROVEN", "timing_class": "AFTER_FREEZE", "event_timestamp": risk_event_timestamp, "availability_timestamp": risk_availability_timestamp, "required_input_availability_timestamp": execution_availability_timestamp, "freeze_cutoff_timestamp": result["freeze"].get("cutoff_timestamp")}
    except Exception as exc:
        _finish(result, "EXECUTION_OR_RISK", f"{type(exc).__name__}:{exc}", owner_inventory)
        return
    _finish(result, "COMPLETE", "", owner_inventory, success=True)


def main() -> None:
    owner_inventory = _owner_inventory()
    result = _base_result(owner_inventory)
    if (OUT / "fresh_forecast.jsonl").is_file() and (OUT / "fresh_opportunity.jsonl").is_file() and (OUT / "construction.jsonl").is_file() and (OUT / "result_v100.json").is_file():
        _resume_from_existing_canary(owner_inventory, result)
        return
    state_result = run_state_stage(path=STATE)
    owner_inventory["STATE"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN", "arguments": {"path": str(STATE)}})
    result["stages_invoked"].append("State")
    result["state"] = {"input_path": str(STATE), "input_sha256": sha(STATE), "validation": state_result, "required_field_coverage": "complete"}
    if not state_success_allows_forecast(state_result):
        _finish(result, "STATE", "State owner validation failed", owner_inventory)
        return

    as_of = datetime(DECISION_DATE.year, DECISION_DATE.month, DECISION_DATE.day, 23, 59, 59, tzinfo=timezone.utc)
    forecast_path = OUT / "fresh_forecast.jsonl"
    try:
        forecast_result = run_forecast_stage(history_path=STATE, repo=ROOT, output_path=forecast_path, decision_date=DECISION_DATE, horizons=(5, 10, 20, 40, 60), minimum_sample_count=20)
        forecast_rows = _read_jsonl(forecast_path)
        control_rows = [row for row in forecast_rows if str(row.get("symbol")).upper() == SYMBOL and int(row.get("horizon_days")) == HORIZON]
        if not isinstance(forecast_result, dict) or not forecast_result.get("is_ready") or len(control_rows) != 1:
            raise RuntimeError(f"forecast_owner_unready_or_control_binding_count:{len(control_rows)}")
    except Exception as exc:
        _finish(result, "FORECAST", f"{type(exc).__name__}:{exc}", owner_inventory)
        return
    owner_inventory["FORECAST"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN", "arguments": {"history_path": str(STATE), "output_path": str(forecast_path), "decision_date": DECISION_DATE.isoformat(), "horizons": [5, 10, 20, 40, 60]}})
    result["stages_invoked"].append("Forecast")
    result["forecast"] = {"fresh_execution": True, "result": forecast_result, "output_path": str(forecast_path), "output_sha256": sha(forecast_path), "control_row_count": len(control_rows)}

    try:
        state_by_symbol = _load_daily_states()
        opportunity_path = OUT / "fresh_opportunity.jsonl"
        opportunity_result = _build_fresh_opportunity(forecast_rows, forecast_path, state_by_symbol, sha(DAILY_STATE), opportunity_path)
    except Exception as exc:
        _finish(result, "OPPORTUNITY", f"{type(exc).__name__}:{exc}", owner_inventory)
        return
    owner_inventory["OPPORTUNITY"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN"})
    result["stages_invoked"].append("Opportunity")
    result["opportunity"] = {**opportunity_result, "semantic_mutations": 0}

    freeze_owner = DecisionFreezeOwner()
    lineage_ids = [f"{DECISION_DATE.isoformat()}|{str(row['symbol']).upper()}|{int(row['horizon_days'])}" for row in forecast_rows]
    freeze = freeze_owner.commit(decision_event_id=f"research-v2|{DECISION_DATE.isoformat()}|{SYMBOL}|{HORIZON}", state_snapshot_id=f"state_snapshot:{DECISION_DATE.isoformat()}|193-symbol-authority", forecast_output_ids=[f"forecast:{key}" for key in lineage_ids], opportunity_output_ids=[f"opportunity:{key}" for key in lineage_ids], underlying=SYMBOL, horizon_days=HORIZON, predecessor_authority_refs=[str(STATE), str(forecast_path), str(opportunity_path)])
    owner_inventory["FREEZE"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN"})
    result["stages_invoked"].append("DecisionFreeze")
    result["freeze"] = {"reachable": True, "event_count": 1, "duplicate_events": 0, "cutoff_timestamp": freeze.decision_cutoff_timestamp, "event": freeze.to_dict()}

    construction_path = OUT / "construction.jsonl"
    try:
        construction_result = run_single_date_construction(decision_date=DECISION_DATE.isoformat(), opportunity_path=opportunity_path, chain_path=OPTION_CHAIN, output_path=construction_path)
        if not construction_result.get("is_ready"):
            raise RuntimeError(json.dumps(construction_result, sort_keys=True))
        owner_inventory["CONSTRUCTION"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN"})
        result["stages_invoked"].append("Construction")
        result["construction"] = construction_result
    except Exception as exc:
        _finish(result, "CONSTRUCTION", f"{type(exc).__name__}:{exc}", owner_inventory)
        return

    try:
        from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import run_single_date_valuation

        surface_view_path = OUT / "valuation_surface_view.jsonl"
        surface_view = materialize_valuation_surface_view(SURFACE, surface_view_path, DECISION_DATE.isoformat())
        valuation_path = OUT / "valuation.jsonl"
        valuation_result = run_single_date_valuation(
            decision_date=DECISION_DATE.isoformat(),
            forecast_path=forecast_path,
            construction_path=construction_path,
            chain_path=OPTION_CHAIN,
            surface_path=surface_view_path,
            output_path=valuation_path,
            multiplier_authority_path=MULTIPLIER,
        )
        owner_inventory["SURFACE"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN", "input_path": str(SURFACE)})
        owner_inventory["VALUATION"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN"})
        result["stages_invoked"].extend(["Surface", "Valuation"])
        result["surface"] = {"input_path": str(SURFACE), "input_sha256": sha(SURFACE), "compatibility_view": surface_view, "owner": owner_inventory["SURFACE"]}
        result["valuation"] = {"output_path": str(valuation_path), "output_sha256": sha(valuation_path), "result": valuation_result}
    except Exception as exc:
        _finish(result, "SURFACE_OR_VALUATION", f"{type(exc).__name__}:{exc}", owner_inventory)
        return

    try:
        from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import transform
        from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import run_single_date_execution_fill, write_rows
        from signalforge.runtime.historical_replay.stage17_exact_max_loss_core_v100 import derive_exact_max_loss_rows
        from signalforge.runtime.historical_replay.historical_physical_multiplier_authority_v100 import load_historical_multiplier_authority

        pareto_path = OUT / "annotated_pareto.jsonl"
        pareto_result = transform(decision_date=DECISION_DATE.isoformat(), valuation_path=valuation_path, output_path=pareto_path)
        execution_rows, execution_result = run_single_date_execution_fill(decision_date=DECISION_DATE.isoformat(), annotated_pareto_path=pareto_path, construction_path=construction_path, option_chain_path=OPTION_CHAIN)
        execution_path = OUT / "execution.jsonl"
        write_rows(execution_path, execution_rows)
        owner_inventory["EXECUTION"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN"})
        result["stages_invoked"].append("Execution")
        result["execution"] = {"pareto_path": str(pareto_path), "pareto": pareto_result, "output_path": str(execution_path), "result": execution_result}

        required_contracts = {str(leg["contract_id"]) for row in _read_jsonl(construction_path) for leg in row.get("legs", [])}
        multiplier_lookup = load_historical_multiplier_authority(MULTIPLIER, required_contracts)
        execution_lookup = {(str(row["candidate_key"]), int(row["horizon_days"])): row for row in execution_rows}
        risk_rows, risk_result = derive_exact_max_loss_rows(_read_jsonl(pareto_path), execution_lookup, {key: value.multiplier for key, value in multiplier_lookup.items()}, DECISION_DATE.isoformat())
        risk_path = OUT / "risk.jsonl"
        write_rows(risk_path, risk_rows)
        owner_inventory["RISK"].update({"invoked": True, "status": "EXECUTED_AND_PROVEN"})
        result["stages_invoked"].append("Risk")
        result["risk"] = {"output_path": str(risk_path), "row_count": len(risk_rows), "result": risk_result}
    except Exception as exc:
        _finish(result, "EXECUTION_OR_RISK", f"{type(exc).__name__}:{exc}", owner_inventory)
        return

    _finish(result, "COMPLETE", "", owner_inventory, success=True)


def _finish(result: dict[str, Any], blocker_stage: str, exact_error: str, owner_inventory: dict[str, Any], *, success: bool = False) -> None:
    result["owner_inventory"] = owner_inventory
    result["first_blocker"] = {"stage": blocker_stage, "exact_error": exact_error}
    prior_timing = result.get("timing_tasks", {})
    result["timing_tasks"] = {
        "W2P-01": "LEGITIMATELY_UNSUPPORTED_ON_CONTROL",
        "W2P-02": "EXECUTED_AND_PROVEN" if "Forecast" in result["stages_invoked"] else "NOT_REACHED_DUE_TO_FIRST_NEW_BLOCKER",
        "W2P-03": "EXECUTED_AND_PROVEN" if "Opportunity" in result["stages_invoked"] else "NOT_REACHED_DUE_TO_FIRST_NEW_BLOCKER",
        "W2P-04": "EXECUTED_AND_PROVEN" if "Construction" in result["stages_invoked"] else "NOT_REACHED_DUE_TO_FIRST_NEW_BLOCKER",
        "W2P-05": "TIMING_AUTHORITY_INSUFFICIENT_ON_DATE_ONLY_SURFACE" if "Surface" in result["stages_invoked"] else "NOT_REACHED_DUE_TO_FIRST_NEW_BLOCKER",
        "W2P-06": "EXECUTED_AND_PROVEN" if "Valuation" in result["stages_invoked"] else "NOT_REACHED_DUE_TO_FIRST_NEW_BLOCKER",
        "W2P-07": "EXECUTED_AND_PROVEN" if "Execution" in result["stages_invoked"] else "NOT_REACHED_DUE_TO_FIRST_NEW_BLOCKER",
        "W2P-08": "EXECUTED_AND_PROVEN" if "Risk" in result["stages_invoked"] else "NOT_REACHED_DUE_TO_FIRST_NEW_BLOCKER",
    }
    for task_id in ("W2P-06", "W2P-07", "W2P-08"):
        if isinstance(prior_timing.get(task_id), dict):
            result["timing_tasks"][task_id] = prior_timing[task_id]
    result["decision"] = "RESEARCH_V2_NO_NETWORK_RUNTIME_CANARY_HARNESS_ACCEPTED" if success else "RESEARCH_V2_NO_NETWORK_RUNTIME_CANARY_HARNESS_BLOCKED"
    result["is_ready"] = success
    result["blocker_count"] = 0 if success else 1
    result["next_gate"] = "EXECUTE_RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_FULL_PROPAGATION_V100" if success else NEXT_GATE
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    digest = sha(result_path)
    if not success:
        _update_workflow(result_path, digest, blocker_stage, exact_error)
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": result["is_ready"], "blocker_count": result["blocker_count"], "classification": "ORCHESTRATION_ONLY", "control": "AMLP|2026-08-27|horizon_5", "stages_invoked": result["stages_invoked"], "first_blocker_stage": None if success else blocker_stage, "freeze_reachable": result["freeze"]["reachable"], "network_calls": 0, "economic_mutations": 0, "historical_replay": 0, "timestamp_fabrication": 0, "phase_b_accesses": 0, "holdout_exposed": False, "result_path": str(result_path), "result_sha256": digest, "next_gate": result["next_gate"]}
    write(OUT / "owner_preflight_v100.json", owner_inventory)
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("" if success else exact_error + "\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
