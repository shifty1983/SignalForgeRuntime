from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from signalforge.decision_architecture.contracts import DecisionContext, MarketState
from signalforge.engines.forecasting.calibrated_multi_target import CalibratedMultiTargetForecastingEngine
from signalforge.engines.forecasting.history_from_daily_state import REGIME_REL, load_regime_series, regime_asof

MODEL_MAP = Path("artifacts/target_specific_forecast_refinement_v147_20260822T104703Z/target_specific_forecast_model_map_v147.json")


def replay(*, history_path: Path, repo: Path, output_path: Path, decision_date: date, horizons: Sequence[int], minimum_sample_count: int = 20) -> dict[str, Any]:
    del minimum_sample_count
    as_of = datetime(decision_date.year, decision_date.month, decision_date.day, 23, 59, 59, tzinfo=timezone.utc)
    history = Path(history_path).resolve()
    model_map = (Path(repo) / MODEL_MAP).resolve()
    regime_days, regime_labels, _ = load_regime_series(Path(repo) / REGIME_REL)
    regime = regime_asof(regime_days, regime_labels, decision_date)
    engine = CalibratedMultiTargetForecastingEngine.from_frozen_files(history, model_map)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    chronology_failures = 0
    with output_path.open("w", encoding="utf-8", newline="\n") as fh:
        for symbol in engine.history_store.symbols:
            for horizon in tuple(sorted(set(int(x) for x in horizons))):
                context = DecisionContext(as_of=as_of, symbol=symbol, decision_id=f"calibrated-v148-{decision_date}-{symbol}-{horizon}", metadata={"forecast_horizon_days": horizon})
                try:
                    fc = engine.forecast(context, MarketState(as_of=as_of, symbol=symbol, regime=regime))
                except Exception as exc:
                    if "Chronology violation" in str(exc):
                        chronology_failures += 1
                    continue
                payload = {"decision_date": decision_date.isoformat(), "symbol": symbol, "horizon_days": horizon, "regime": regime, "forecast": {k: getattr(fc, k) for k in ("expected_return", "probability_up", "expected_absolute_move", "realized_volatility", "implied_volatility_change", "iv_realized_spread", "skew_forecast", "term_structure_forecast", "downside_tail", "upside_tail", "drawdown_before_upside")}, "auxiliary": fc.auxiliary, "provenance": fc.provenance}
                fh.write(json.dumps(payload, separators=(",", ":"), sort_keys=True, default=str) + "\n")
                rows.append(payload)
    symbols = {r["symbol"] for r in rows}
    horizon_counts = Counter(int(r["horizon_days"]) for r in rows)
    active = sorted(h for h, n in horizon_counts.items() if n == len(symbols) and n > 0)
    return {"decision_date": decision_date.isoformat(), "forecast_count": len(rows), "symbol_count": len(symbols), "horizon_count": len(active), "active_horizons": active, "horizon_row_counts": {str(h): horizon_counts[h] for h in sorted(horizon_counts)}, "chronology_violation_count": chronology_failures, "is_ready": bool(rows) and len(symbols) == 193 and chronology_failures == 0, "output_path": str(output_path.resolve())}
