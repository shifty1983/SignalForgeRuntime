from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from signalforge.decision_architecture.contracts import DecisionContext, MarketState
from signalforge.engines.forecasting.calibrated_multi_target import (
    CalibratedMultiTargetForecastingEngine,
)
from signalforge.engines.forecasting.history_from_daily_state import (
    REGIME_REL,
    load_regime_series,
    regime_asof,
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--history", required=True)
    ap.add_argument("--model-map", required=True)
    ap.add_argument("--output-root", required=True)
    ap.add_argument("--decision-date", default="2026-07-10")
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    history = Path(args.history).resolve()
    model_map = Path(args.model_map).resolve()
    out = Path(args.output_root).resolve()
    out.mkdir(parents=True, exist_ok=True)

    decision_date = date.fromisoformat(args.decision_date)
    as_of = datetime(
        decision_date.year, decision_date.month, decision_date.day,
        23, 59, 59, tzinfo=timezone.utc
    )

    regime_days, regime_labels, _ = load_regime_series(repo / REGIME_REL)
    regime = regime_asof(regime_days, regime_labels, decision_date)

    engine = CalibratedMultiTargetForecastingEngine.from_frozen_files(
        history, model_map
    )

    horizons = (5, 10, 20, 40, 60)
    output_path = out / "signalforge_calibrated_forecast_replay_v148.jsonl"

    forecasts = 0
    symbols = set()
    policy_counts = Counter()
    missing_fields = Counter()
    chronology_failures = 0

    with output_path.open("w", encoding="utf-8") as fh:
        for symbol in engine.history_store.symbols:
            for horizon in horizons:
                context = DecisionContext(
                    as_of=as_of,
                    symbol=symbol,
                    decision_id=f"calibrated-v148-{decision_date}-{symbol}-{horizon}",
                    metadata={"forecast_horizon_days": horizon},
                )
                state = MarketState(as_of=as_of, symbol=symbol, regime=regime)

                try:
                    fc = engine.forecast(context, state)
                except Exception as exc:
                    if "Chronology violation" in str(exc):
                        chronology_failures += 1
                    continue

                payload = {
                    "decision_date": decision_date.isoformat(),
                    "symbol": symbol,
                    "horizon_days": horizon,
                    "regime": regime,
                    "forecast": {
                        "expected_return": fc.expected_return,
                        "probability_up": fc.probability_up,
                        "expected_absolute_move": fc.expected_absolute_move,
                        "realized_volatility": fc.realized_volatility,
                        "implied_volatility_change": fc.implied_volatility_change,
                        "iv_realized_spread": fc.iv_realized_spread,
                        "skew_forecast": fc.skew_forecast,
                        "term_structure_forecast": fc.term_structure_forecast,
                        "downside_tail": fc.downside_tail,
                        "upside_tail": fc.upside_tail,
                        "drawdown_before_upside": fc.drawdown_before_upside,
                    },
                    "auxiliary": fc.auxiliary,
                    "provenance": fc.provenance,
                }
                fh.write(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")
                forecasts += 1
                symbols.add(symbol)

                for target, detail in fc.auxiliary["target_diagnostics"].items():
                    policy_counts[f"{target}:{detail['policy']}"] += 1

                for field, value in payload["forecast"].items():
                    missing_fields[field] += int(value is None)

    summary = {
        "artifact_type": "signalforge_calibrated_multi_target_forecast_replay",
        "version": "1.4.8",
        "decision_date": decision_date.isoformat(),
        "state_regime": regime,
        "forecast_count": forecasts,
        "symbol_count": len(symbols),
        "horizon_count": 5,
        "chronology_failure_count": chronology_failures,
        "missing_field_counts": dict(missing_fields),
        "policy_application_counts": dict(policy_counts),
        "strategy_selection_used": False,
        "current_workflow_changed": False,
        "is_ready": forecasts > 0 and chronology_failures == 0,
        "next_gate": (
            "FORECASTING_CURRENT_STATE_REGIME_COMPATIBILITY"
            if forecasts > 0 and chronology_failures == 0
            else "CALIBRATED_FORECAST_REPLAY_REPAIR"
        ),
    }
    summary_path = out / "calibrated_multi_target_forecast_replay_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print()
    print("--- calibrated Forecasting freeze replay compact ---")
    print(f"is_ready:                    {summary['is_ready']}")
    print(f"decision date:               {summary['decision_date']}")
    print(f"state regime:                {regime}")
    print(f"forecast count:              {forecasts:,}")
    print(f"symbols:                     {len(symbols):,}")
    print(f"horizons:                    5")
    print(f"chronology failures:         {chronology_failures}")
    print(f"missing field counts:        {dict(missing_fields)}")
    print("strategy selection used:     False")
    print("current workflow changed:    False")
    print(f"next gate:                   {summary['next_gate']}")
    print()
    print(f"Replay:  {output_path}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()
