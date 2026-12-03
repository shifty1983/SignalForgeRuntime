from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from signalforge.decision_architecture.contracts import (
    DecisionContext,
    ForecastBundle,
    MarketState,
)
from signalforge.engines.opportunity.forecast_native import (
    ENGINE_ID,
    ENGINE_VERSION,
    ForecastNativeOpportunityEngine,
)


ADAPTER_ID = "signalforge_explicit_single_date_historical_opportunity_adapter_v100"
ADAPTER_VERSION = "1.0.0"
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)
EXPECTED_SYMBOL_COUNT = 193
EXPECTED_ROW_COUNT = EXPECTED_SYMBOL_COUNT * len(EXPECTED_HORIZONS)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"non_object_jsonl_row:{path}:{line_number}")
            rows.append(value)
    return rows


def _as_mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _as_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _as_of(decision_date: str) -> datetime:
    day = date.fromisoformat(decision_date)
    return datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=timezone.utc)


def load_single_date_state(
    path: Path, decision_date: str
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    selected: dict[str, dict[str, Any]] = {}
    duplicate_symbols: list[str] = []
    scanned_count = 0
    with path.open("r", encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            scanned_count += 1
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"non_object_state_row:{path}:{line_number}")
            # Historical daily-state authority names the observation boundary
            # quote_date; production MarketState semantics use that same
            # end-of-day observation as as_of for this adapter boundary.
            observed_date = row.get("as_of_date") or row.get("quote_date") or row.get("date")
            if str(observed_date or "")[:10] != decision_date:
                continue
            # Daily option state names the underlying as underlying_symbol;
            # Opportunity's MarketState boundary names it symbol.
            symbol = str(row.get("symbol") or row.get("underlying_symbol") or "").strip().upper()
            if not symbol:
                raise ValueError(f"state_symbol_missing:{path}:{line_number}")
            if symbol in selected:
                duplicate_symbols.append(symbol)
            selected[symbol] = row
    return selected, {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "scanned_row_count": scanned_count,
        "matched_row_count": len(selected),
        "symbol_count": len(selected),
        "duplicate_symbol_count": len(duplicate_symbols),
    }


def load_single_date_forecasts(
    path: Path, decision_date: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = _read_jsonl(path)
    keys: set[tuple[str, int]] = set()
    duplicate_count = 0
    wrong_date_count = 0
    symbols: set[str] = set()
    horizons: set[int] = set()
    horizon_symbols: dict[int, set[str]] = {}
    for row in rows:
        if str(row.get("decision_date") or "")[:10] != decision_date:
            wrong_date_count += 1
        symbol = str(row.get("symbol") or "").strip().upper()
        horizon = int(row["horizon_days"])
        key = (symbol, horizon)
        duplicate_count += int(key in keys)
        keys.add(key)
        symbols.add(symbol)
        horizons.add(horizon)
        horizon_symbols.setdefault(horizon, set()).add(symbol)
        if not isinstance(row.get("forecast"), Mapping):
            raise ValueError(f"forecast_payload_missing:{symbol}:{horizon}")
    return rows, {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "row_count": len(rows),
        "symbol_count": len(symbols),
        "horizon_count": len(horizons),
        "horizons": sorted(horizons),
        "duplicate_symbol_horizon_count": duplicate_count,
        "wrong_decision_date_row_count": wrong_date_count,
        "active_horizons": sorted(horizons),
        "active_horizon_count": len(horizons),
        "per_horizon_symbol_counts": {str(h): len(v) for h, v in sorted(horizon_symbols.items())},
        "expected_row_count": EXPECTED_SYMBOL_COUNT * len(horizons),
        "exact_193x_active_horizon_grain": bool(horizons) and len(symbols) == EXPECTED_SYMBOL_COUNT and len(rows) == EXPECTED_SYMBOL_COUNT * len(horizons) and all(len(v) == EXPECTED_SYMBOL_COUNT for v in horizon_symbols.values()) and all(h in EXPECTED_HORIZONS for h in horizons) and duplicate_count == 0 and wrong_date_count == 0,
        "exact_193x5_grain": len(rows) == EXPECTED_ROW_COUNT and len(keys) == EXPECTED_ROW_COUNT and len(symbols) == EXPECTED_SYMBOL_COUNT and horizons == set(EXPECTED_HORIZONS) and duplicate_count == 0 and wrong_date_count == 0,
    }


def _forecast_bundle(row: Mapping[str, Any], as_of: datetime) -> ForecastBundle:
    values = _as_mapping(row.get("forecast"))
    horizon = int(row["horizon_days"])
    return ForecastBundle(
        as_of=as_of,
        symbol=str(row["symbol"]).strip().upper(),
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
        timing={"forecast_basis": "calibrated_target_specific_empirical", "horizon_days": horizon},
        distribution={
            "mean": _as_float(values.get("expected_return")),
            "p05": _as_float(values.get("downside_tail")),
            "p95": _as_float(values.get("upside_tail")),
        },
        auxiliary=_as_mapping(row.get("auxiliary")),
        provenance=_as_mapping(row.get("provenance")),
    )


def materialize_single_date_opportunity(
    *,
    decision_date: str,
    forecast_path: Path,
    state_path: Path,
    output_path: Path,
) -> dict[str, Any]:
    forecasts, forecast_stats = load_single_date_forecasts(forecast_path, decision_date)
    state_by_symbol, state_stats = load_single_date_state(state_path, decision_date)
    blockers: list[str] = []
    if not forecast_stats["exact_193x_active_horizon_grain"]:
        blockers.append("forecast_not_exact_193x_active_horizon_grain")
    if state_stats["symbol_count"] != EXPECTED_SYMBOL_COUNT:
        blockers.append("state_symbol_count_not_193")
    if state_stats["duplicate_symbol_count"]:
        blockers.append("duplicate_state_symbols")
    forecast_symbols = {str(row["symbol"]).strip().upper() for row in forecasts}
    missing_state_symbols = sorted(forecast_symbols - set(state_by_symbol))
    if missing_state_symbols:
        blockers.append("forecast_symbols_missing_state")
    if blockers:
        raise RuntimeError(";".join(blockers))

    as_of = _as_of(decision_date)
    engine = ForecastNativeOpportunityEngine()
    payloads: list[dict[str, Any]] = []
    keys: set[tuple[str, int]] = set()
    formula_failure_count = 0
    for row in forecasts:
        symbol = str(row["symbol"]).strip().upper()
        horizon = int(row["horizon_days"])
        state_row = state_by_symbol[symbol]
        context = DecisionContext(
            as_of=as_of,
            symbol=symbol,
            decision_id=f"historical-opportunity-v1519-{decision_date}-{symbol}-{horizon}",
            metadata={"forecast_horizon_days": horizon, "historical_replay": True},
        )
        state = MarketState(
            as_of=as_of,
            symbol=symbol,
            regime=str(row.get("regime") or state_row.get("regime_state") or "") or None,
            features=state_row,
            provenance={
                "authority": "current_01D_unified_state_feature_history",
                "source": str(state_path.resolve()),
                "source_sha256": state_stats["sha256"],
                "decision_date": decision_date,
            },
        )
        opportunity = engine.characterize(context, state, _forecast_bundle(row, as_of))
        values = asdict(opportunity)
        opportunity_values = {
            name: values[name]
            for name in (
                "score", "directionality", "magnitude", "convexity_preference",
                "volatility_edge", "timing_urgency", "tail_asymmetry",
            )
        }
        forecast_values = _as_mapping(row["forecast"])
        if opportunity_values["directionality"] != 2.0 * float(forecast_values["probability_up"]) - 1.0:
            formula_failure_count += 1
        if opportunity_values["magnitude"] != float(forecast_values["expected_absolute_move"]):
            formula_failure_count += 1
        if opportunity_values["volatility_edge"] != -float(forecast_values["iv_realized_spread"]):
            formula_failure_count += 1
        keys.add((symbol, horizon))
        payloads.append({
            "decision_date": decision_date,
            "symbol": symbol,
            "horizon_days": horizon,
            "regime": state.regime,
            "opportunity": opportunity_values,
            "features": values["features"],
            "provenance": {
                **values["provenance"],
                "historical_adapter_id": ADAPTER_ID,
                "forecast_source": str(forecast_path.resolve()),
                "forecast_source_sha256": forecast_stats["sha256"],
                "forecast_chain_key": f"{decision_date}|{symbol}|{horizon}",
            },
        })

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with temporary_path.open("w", encoding="utf-8", newline="\n") as stream:
        for payload in payloads:
            stream.write(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str) + "\n")
    temporary_path.replace(output_path)

    unset_fields = ("score", "convexity_preference", "timing_urgency", "tail_asymmetry")
    unset_counts = {
        field: sum(payload["opportunity"][field] is None for payload in payloads)
        for field in unset_fields
    }
    return {
        "is_ready": True,
        "decision": "SINGLE_DATE_HISTORICAL_OPPORTUNITY_CANARY_ACCEPTED",
        "blockers": [],
        "blocker_count": 0,
        "adapter_id": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "adapter_path": str(Path(__file__).resolve()),
        "adapter_sha256": sha256_file(Path(__file__)),
        "decision_date": decision_date,
        "production_opportunity_owner": (
            "signalforge.engines.opportunity.forecast_native."
            "ForecastNativeOpportunityEngine.characterize"
        ),
        "production_engine_id": ENGINE_ID,
        "production_engine_version": ENGINE_VERSION,
        "forecast_input": forecast_stats,
        "state_input": state_stats,
        "output": {
            "path": str(output_path.resolve()),
            "sha256": sha256_file(output_path),
            "row_count": len(payloads),
            "symbol_count": len({p["symbol"] for p in payloads}),
            "horizon_count": len({p["horizon_days"] for p in payloads}),
            "horizons": sorted({p["horizon_days"] for p in payloads}),
            "duplicate_symbol_horizon_count": len(payloads) - len(keys),
            "exact_193x5_grain": len(payloads) == len(keys) == EXPECTED_ROW_COUNT,
            "active_horizons": forecast_stats["active_horizons"],
            "active_horizon_count": forecast_stats["active_horizon_count"],
            "exact_193x_active_horizon_grain": forecast_stats["exact_193x_active_horizon_grain"],
        },
        "formula_failure_count": formula_failure_count,
        "unset_field_counts": unset_counts,
        "strategy_family_eligibility_live_filter_used": False,
        "historical_expectancy_live_filter_used": False,
        "forecast_to_opportunity_physical_provenance": True,
        "generic_opportunity_wrapper_executed": False,
        "historical_portfolio_allocation_executed": False,
        "historical_order_emission_executed": False,
        "next_gate": "RUN_SINGLE_DATE_HISTORICAL_CONSTRUCTION_CANARY",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Explicit bounded historical Opportunity adapter")
    parser.add_argument("--decision-date", required=True)
    parser.add_argument("--forecast", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--result", required=True, type=Path)
    args = parser.parse_args()
    result = materialize_single_date_opportunity(
        decision_date=args.decision_date,
        forecast_path=args.forecast,
        state_path=args.state,
        output_path=args.output,
    )
    args.result.parent.mkdir(parents=True, exist_ok=True)
    args.result.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
