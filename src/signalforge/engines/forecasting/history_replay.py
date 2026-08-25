from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict, is_dataclass
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from signalforge.decision_architecture.contracts import DecisionContext, MarketState
from signalforge.engines.forecasting import ChronologySafeEmpiricalForecastingEngine
from signalforge.engines.forecasting.history_from_daily_state import (
    REGIME_REL,
    load_regime_series,
    regime_asof,
)


DEFAULT_DECISION_DATE = "2026-07-10"
DEFAULT_HORIZONS = (5, 10, 20, 40, 60)


def parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.max, tzinfo=timezone.utc)
    text = str(value).strip()
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def dumpable(value: Any) -> Any:
    if is_dataclass(value):
        return {k: dumpable(v) for k, v in asdict(value).items()}
    if isinstance(value, Mapping):
        return {str(k): dumpable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [dumpable(v) for v in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def load_history(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except Exception:
                continue
            if not isinstance(row, Mapping):
                continue
            try:
                row = dict(row)
                row["_feature_dt"] = parse_dt(row["feature_as_of"])
                row["_target_dt"] = parse_dt(row["target_end"])
                row["_horizon"] = int(row["horizon_days"])
                row["_symbol"] = str(row["symbol"]).strip().upper()
            except Exception:
                continue
            rows.append(row)
    return rows


def clean_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not str(k).startswith("_")}


def build_indexes(
    rows: Sequence[Mapping[str, Any]],
    as_of: datetime,
) -> dict[str, Any]:
    # Keep only completed historical target windows for replay indexing.
    # The engine independently repeats the same target_end < as_of filter.
    completed = [r for r in rows if r["_target_dt"] < as_of]

    by_horizon = defaultdict(list)
    by_symbol_horizon = defaultdict(list)
    by_regime_horizon = defaultdict(list)
    by_symbol_regime_horizon = defaultdict(list)
    symbols = set()

    for row in completed:
        h = row["_horizon"]
        s = row["_symbol"]
        regime = row.get("regime")
        symbols.add(s)
        by_horizon[h].append(row)
        by_symbol_horizon[(s, h)].append(row)
        if regime not in (None, ""):
            by_regime_horizon[(str(regime), h)].append(row)
            by_symbol_regime_horizon[(s, str(regime), h)].append(row)

    return {
        "completed": completed,
        "by_horizon": by_horizon,
        "by_symbol_horizon": by_symbol_horizon,
        "by_regime_horizon": by_regime_horizon,
        "by_symbol_regime_horizon": by_symbol_regime_horizon,
        "symbols": sorted(symbols),
    }


def exact_engine_cohort(
    indexes: Mapping[str, Any],
    symbol: str,
    regime: str | None,
    horizon: int,
    minimum_sample_count: int,
) -> tuple[list[dict[str, Any]], str]:
    sr = (
        indexes["by_symbol_regime_horizon"].get((symbol, regime, horizon), [])
        if regime
        else []
    )
    sh = indexes["by_symbol_horizon"].get((symbol, horizon), [])
    rh = (
        indexes["by_regime_horizon"].get((regime, horizon), [])
        if regime
        else []
    )
    gh = indexes["by_horizon"].get(horizon, [])

    if len(sr) >= minimum_sample_count:
        return [clean_row(r) for r in sr], "symbol_regime"
    if len(sh) >= minimum_sample_count:
        return [clean_row(r) for r in sh], "symbol"
    if len(rh) >= minimum_sample_count:
        return [clean_row(r) for r in rh], "regime"
    return [clean_row(r) for r in gh], "global"


def replay(
    history_path: Path,
    repo: Path,
    output_path: Path,
    decision_date: date,
    horizons: Sequence[int],
    minimum_sample_count: int,
) -> dict[str, Any]:
    # Use noon-after-close semantics conservatively as end of decision day UTC.
    as_of = datetime(
        decision_date.year,
        decision_date.month,
        decision_date.day,
        23, 59, 59,
        tzinfo=timezone.utc,
    )

    history = load_history(history_path)
    indexes = build_indexes(history, as_of)

    regime_path = repo / REGIME_REL
    regime_days, regime_labels, regime_stats = load_regime_series(regime_path)
    regime = regime_asof(regime_days, regime_labels, decision_date)

    engine = ChronologySafeEmpiricalForecastingEngine(
        minimum_sample_count=minimum_sample_count
    )

    cohort_counts = Counter()
    forecast_field_counts = Counter()
    sample_counts = []
    output_rows = []
    mismatch_count = 0

    for symbol in indexes["symbols"]:
        state = MarketState(
            as_of=as_of,
            symbol=symbol,
            regime=regime,
        )

        for horizon in horizons:
            candidate_rows, expected_cohort = exact_engine_cohort(
                indexes,
                symbol=symbol,
                regime=regime,
                horizon=horizon,
                minimum_sample_count=minimum_sample_count,
            )
            if not candidate_rows:
                continue

            context = DecisionContext(
                as_of=as_of,
                symbol=symbol,
                decision_id=f"forecast-replay-{decision_date.isoformat()}-{symbol}-{horizon}",
                feature_snapshot={"forecast_history_rows": candidate_rows},
                metadata={
                    "forecast_horizon_days": horizon,
                    "replay_mode": "history_replay_v1.4.5",
                },
            )

            forecast = engine.forecast(context, state)
            payload = dumpable(forecast)

            actual_cohort = forecast.auxiliary.get("conditioning_cohort")
            if actual_cohort != expected_cohort:
                mismatch_count += 1

            sample_count = int(forecast.auxiliary.get("sample_count", 0))
            sample_counts.append(sample_count)
            cohort_counts[str(actual_cohort)] += 1

            fields = (
                "expected_return",
                "probability_up",
                "expected_absolute_move",
                "realized_volatility",
                "implied_volatility_change",
                "iv_realized_spread",
                "skew_forecast",
                "term_structure_forecast",
                "downside_tail",
                "upside_tail",
                "drawdown_before_upside",
            )
            for field in fields:
                forecast_field_counts[field] += int(payload.get(field) is not None)

            output_rows.append({
                "decision_date": decision_date.isoformat(),
                "as_of": as_of.isoformat().replace("+00:00", "Z"),
                "symbol": symbol,
                "horizon_days": horizon,
                "state_regime": regime,
                "preindexed_expected_cohort": expected_cohort,
                "engine_selected_cohort": actual_cohort,
                "sample_count": sample_count,
                "minimum_sample_met": bool(
                    forecast.auxiliary.get("minimum_sample_met", False)
                ),
                "forecast": payload,
            })

    with output_path.open("w", encoding="utf-8") as fh:
        for row in output_rows:
            fh.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")

    total = len(output_rows)
    def frac(name: str) -> float:
        return forecast_field_counts[name] / total if total else 0.0

    completed = indexes["completed"]
    chronology_violation_count = sum(1 for r in completed if not r["_target_dt"] < as_of)

    return {
        "decision_date": decision_date.isoformat(),
        "as_of": as_of.isoformat().replace("+00:00", "Z"),
        "history_input_row_count": len(history),
        "eligible_completed_history_row_count": len(completed),
        "chronology_violation_count_after_index_filter": chronology_violation_count,
        "symbol_count": len({r["symbol"] for r in output_rows}),
        "forecast_count": total,
        "horizon_count": len({r["horizon_days"] for r in output_rows}),
        "state_regime": regime,
        "regime_stats": regime_stats,
        "minimum_sample_count": minimum_sample_count,
        "cohort_counts": dict(cohort_counts),
        "cohort_preindex_engine_mismatch_count": mismatch_count,
        "minimum_forecast_sample_count": min(sample_counts) if sample_counts else 0,
        "median_forecast_sample_count": (
            sorted(sample_counts)[len(sample_counts)//2] if sample_counts else 0
        ),
        "maximum_forecast_sample_count": max(sample_counts) if sample_counts else 0,
        "forecast_field_coverage": {
            name: frac(name)
            for name in forecast_field_counts
        },
        "is_ready": bool(total) and mismatch_count == 0 and chronology_violation_count == 0,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--output-root", required=True)
    ap.add_argument("--history", required=True)
    ap.add_argument("--decision-date", default=DEFAULT_DECISION_DATE)
    ap.add_argument("--horizons", default="5,10,20,40,60")
    ap.add_argument("--minimum-sample-count", type=int, default=30)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    out = Path(args.output_root).resolve()
    out.mkdir(parents=True, exist_ok=True)
    history = Path(args.history).resolve()
    if not history.exists():
        raise RuntimeError(f"Forecast history missing: {history}")

    decision_date = date.fromisoformat(args.decision_date)
    horizons = tuple(sorted({int(x.strip()) for x in args.horizons.split(",") if x.strip()}))
    if not horizons:
        raise RuntimeError("At least one horizon is required.")

    output = out / "signalforge_forecast_engine_replay_v145.jsonl"
    stats = replay(
        history_path=history,
        repo=repo,
        output_path=output,
        decision_date=decision_date,
        horizons=horizons,
        minimum_sample_count=args.minimum_sample_count,
    )

    summary = {
        "artifact_type": "signalforge_forecast_engine_history_replay",
        "version": "1.4.5",
        "history_source": str(history),
        "output_path": str(output),
        "stats": stats,
        "strategy_selection_used": False,
        "future_outcomes_in_training": False,
        "current_workflow_changed": False,
        "next_gate": (
            "FORECAST_ENGINE_CALIBRATION_EVALUATION"
            if stats["is_ready"]
            else "FORECAST_ENGINE_REPLAY_REPAIR"
        ),
    }
    summary_path = out / "forecast_engine_history_replay_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print()
    print("--- Forecasting replay input compact ---")
    print(f"decision date:                    {stats['decision_date']}")
    print(f"as_of:                            {stats['as_of']}")
    print(f"history rows:                     {stats['history_input_row_count']:,}")
    print(f"eligible completed history rows:  {stats['eligible_completed_history_row_count']:,}")
    print(f"state regime:                     {stats['state_regime']}")
    print(f"minimum sample count:             {stats['minimum_sample_count']}")
    print()

    cov = stats["forecast_field_coverage"]
    print("--- Forecasting replay compact ---")
    print(f"is_ready:                         {stats['is_ready']}")
    print(f"forecast count:                   {stats['forecast_count']:,}")
    print(f"symbols:                          {stats['symbol_count']:,}")
    print(f"horizons:                         {stats['horizon_count']}")
    print(f"cohort counts:                    {stats['cohort_counts']}")
    print(f"preindex/engine cohort mismatches: {stats['cohort_preindex_engine_mismatch_count']}")
    print(f"chronology violations:            {stats['chronology_violation_count_after_index_filter']}")
    print(f"sample count min/median/max:       {stats['minimum_forecast_sample_count']}/{stats['median_forecast_sample_count']}/{stats['maximum_forecast_sample_count']}")
    for field in (
        "expected_return",
        "probability_up",
        "expected_absolute_move",
        "realized_volatility",
        "implied_volatility_change",
        "iv_realized_spread",
        "skew_forecast",
        "term_structure_forecast",
        "downside_tail",
        "upside_tail",
        "drawdown_before_upside",
    ):
        print(f"{field + ' coverage':36} {cov.get(field, 0.0):.6f}")
    print("strategy selection used:          False")
    print("future outcomes in training:      False")
    print("current workflow changed:         False")
    print(f"next gate:                        {summary['next_gate']}")
    print()
    print(f"Replay:  {output}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()
