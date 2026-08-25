from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict, is_dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from signalforge.decision_architecture.contracts import DecisionContext, MarketState
from signalforge.engines.forecasting import ChronologySafeEmpiricalForecastingEngine


TARGET_MAP = {
    "expected_return": "forward_return",
    "expected_absolute_move": "forward_absolute_move",
    "realized_volatility": "forward_realized_volatility",
    "implied_volatility_change": "forward_implied_volatility_change",
    "iv_realized_spread": "forward_iv_realized_spread",
    "skew_forecast": "forward_skew",
    "term_structure_forecast": "forward_term_structure",
    "drawdown_before_upside": "forward_drawdown_before_upside",
}


def parse_dt(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def finite(value: Any) -> float | None:
    if value is None:
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def load_history(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            try:
                raw = json.loads(line)
            except Exception:
                continue
            if not isinstance(raw, Mapping):
                continue
            try:
                row = dict(raw)
                row["_feature_dt"] = parse_dt(row["feature_as_of"])
                row["_target_dt"] = parse_dt(row["target_end"])
                row["_feature_date"] = row["_feature_dt"].date()
                row["_horizon"] = int(row["horizon_days"])
                row["_symbol"] = str(row["symbol"]).strip().upper()
                row["_regime"] = (
                    str(row.get("regime"))
                    if row.get("regime") not in (None, "")
                    else None
                )
            except Exception:
                continue
            rows.append(row)
    return rows


def clean_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not str(k).startswith("_")}


def build_sorted_indexes(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    containers = {
        "global": defaultdict(list),
        "symbol": defaultdict(list),
        "regime": defaultdict(list),
        "symbol_regime": defaultdict(list),
    }
    eval_by_date = defaultdict(list)

    for row in rows:
        h = row["_horizon"]
        s = row["_symbol"]
        r = row["_regime"]
        containers["global"][h].append(row)
        containers["symbol"][(s, h)].append(row)
        if r is not None:
            containers["regime"][(r, h)].append(row)
            containers["symbol_regime"][(s, r, h)].append(row)
        eval_by_date[row["_feature_date"]].append(row)

    target_keys = {}
    for kind, mapping in containers.items():
        for key, values in mapping.items():
            values.sort(key=lambda x: x["_target_dt"])
            target_keys[(kind, key)] = [x["_target_dt"] for x in values]

    return {
        **containers,
        "target_keys": target_keys,
        "eval_by_date": eval_by_date,
    }


def completed_slice(
    indexes: Mapping[str, Any],
    kind: str,
    key: Any,
    as_of: datetime,
) -> list[Mapping[str, Any]]:
    values = indexes[kind].get(key, [])
    if not values:
        return []
    targets = indexes["target_keys"][(kind, key)]
    stop = bisect.bisect_left(targets, as_of)
    return values[:stop]


def choose_engine_rows(
    indexes: Mapping[str, Any],
    symbol: str,
    regime: str | None,
    horizon: int,
    as_of: datetime,
    minimum_sample_count: int,
) -> tuple[list[Mapping[str, Any]], str]:
    sr = (
        completed_slice(indexes, "symbol_regime", (symbol, regime, horizon), as_of)
        if regime else []
    )
    sh = completed_slice(indexes, "symbol", (symbol, horizon), as_of)
    rh = (
        completed_slice(indexes, "regime", (regime, horizon), as_of)
        if regime else []
    )
    gh = completed_slice(indexes, "global", horizon, as_of)

    if len(sr) >= minimum_sample_count:
        return sr, "symbol_regime"
    if len(sh) >= minimum_sample_count:
        return sh, "symbol"
    if len(rh) >= minimum_sample_count:
        return rh, "regime"
    return gh, "global"


def mean_field(rows: Sequence[Mapping[str, Any]], field: str) -> float | None:
    values = [finite(r.get(field)) for r in rows]
    values = [v for v in values if v is not None]
    return statistics.fmean(values) if values else None


def probability_up(rows: Sequence[Mapping[str, Any]]) -> float | None:
    values = [finite(r.get("forward_return")) for r in rows]
    values = [v for v in values if v is not None]
    return (
        sum(v > 0 for v in values) / len(values)
        if values else None
    )


def quantile(values: Sequence[float], q: float) -> float | None:
    vals = sorted(v for v in values if math.isfinite(v))
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    frac = pos - lo
    return vals[lo] * (1 - frac) + vals[hi] * frac


def baseline_forecast(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    returns = [finite(r.get("forward_return")) for r in rows]
    returns = [v for v in returns if v is not None]
    result = {
        forecast_field: mean_field(rows, target_field)
        for forecast_field, target_field in TARGET_MAP.items()
    }
    result["probability_up"] = probability_up(rows)
    result["downside_tail"] = quantile(returns, 0.05)
    result["upside_tail"] = quantile(returns, 0.95)
    result["sample_count"] = len(rows)
    return result


class MetricAccumulator:
    def __init__(self):
        self.n = 0
        self.abs_error = 0.0
        self.sq_error = 0.0
        self.pred = []
        self.actual = []

    def add(self, pred: Any, actual: Any):
        p = finite(pred)
        a = finite(actual)
        if p is None or a is None:
            return
        e = p - a
        self.n += 1
        self.abs_error += abs(e)
        self.sq_error += e * e
        self.pred.append(p)
        self.actual.append(a)

    def summary(self):
        if not self.n:
            return {"n": 0, "mae": None, "rmse": None, "correlation": None}
        corr = None
        if self.n >= 2:
            mp = statistics.fmean(self.pred)
            ma = statistics.fmean(self.actual)
            num = sum((p-mp)*(a-ma) for p,a in zip(self.pred,self.actual))
            dp = sum((p-mp)**2 for p in self.pred)
            da = sum((a-ma)**2 for a in self.actual)
            if dp > 0 and da > 0:
                corr = num / math.sqrt(dp*da)
        return {
            "n": self.n,
            "mae": self.abs_error / self.n,
            "rmse": math.sqrt(self.sq_error / self.n),
            "correlation": corr,
        }


class ProbabilityAccumulator:
    def __init__(self):
        self.n = 0
        self.brier = 0.0
        self.logloss = 0.0
        self.correct = 0
        self.bins = defaultdict(lambda: [0, 0.0, 0.0])

    def add(self, probability: Any, actual_return: Any):
        p = finite(probability)
        r = finite(actual_return)
        if p is None or r is None:
            return
        p = min(max(p, 1e-9), 1 - 1e-9)
        y = 1.0 if r > 0 else 0.0
        self.n += 1
        self.brier += (p-y)**2
        self.logloss += -(y*math.log(p) + (1-y)*math.log(1-p))
        self.correct += int((p >= 0.5) == (y == 1.0))
        b = min(9, int(p * 10))
        slot = self.bins[b]
        slot[0] += 1
        slot[1] += p
        slot[2] += y

    def summary(self):
        calibration = []
        for b in sorted(self.bins):
            n, ps, ys = self.bins[b]
            calibration.append({
                "bin": f"{b/10:.1f}-{(b+1)/10:.1f}",
                "n": n,
                "mean_probability": ps/n,
                "realized_positive_fraction": ys/n,
            })
        return {
            "n": self.n,
            "brier": self.brier/self.n if self.n else None,
            "log_loss": self.logloss/self.n if self.n else None,
            "direction_accuracy": self.correct/self.n if self.n else None,
            "calibration_bins": calibration,
        }


class TailAccumulator:
    def __init__(self):
        self.n = self.inside = self.below = self.above = 0

    def add(self, lower: Any, upper: Any, actual: Any):
        lo = finite(lower)
        hi = finite(upper)
        a = finite(actual)
        if lo is None or hi is None or a is None:
            return
        self.n += 1
        self.inside += int(lo <= a <= hi)
        self.below += int(a < lo)
        self.above += int(a > hi)

    def summary(self):
        return {
            "n": self.n,
            "p05_p95_inside_fraction": self.inside/self.n if self.n else None,
            "below_p05_fraction": self.below/self.n if self.n else None,
            "above_p95_fraction": self.above/self.n if self.n else None,
        }


def serialize_forecast(obj: Any) -> Mapping[str, Any]:
    if is_dataclass(obj):
        return asdict(obj)
    return dict(obj)


def select_eval_dates(
    dates: Sequence[date],
    start_date: date,
    end_date: date,
    step: int,
) -> list[date]:
    eligible = [d for d in sorted(dates) if start_date <= d <= end_date]
    return eligible[::step] if step > 1 else eligible


def evaluate(
    history: Sequence[Mapping[str, Any]],
    indexes: Mapping[str, Any],
    output_rows_path: Path,
    start_date: date,
    end_date: date,
    date_step: int,
    minimum_sample_count: int,
) -> dict[str, Any]:
    eval_dates = select_eval_dates(
        indexes["eval_by_date"].keys(), start_date, end_date, date_step
    )
    engine = ChronologySafeEmpiricalForecastingEngine(
        minimum_sample_count=minimum_sample_count
    )

    models = ("engine", "symbol_baseline", "global_baseline")
    numeric = {
        model: {field: MetricAccumulator() for field in TARGET_MAP}
        for model in models
    }
    probability = {model: ProbabilityAccumulator() for model in models}
    tails = {model: TailAccumulator() for model in models}

    cohort_counts = Counter()
    minimum_met = 0
    predictions = 0
    engine_cohort_mismatch = 0
    chronology_violations = 0
    sample_counts = []
    by_horizon = defaultdict(lambda: {
        model: {
            "return": MetricAccumulator(),
            "prob": ProbabilityAccumulator(),
        } for model in models
    })

    with output_rows_path.open("w", encoding="utf-8") as out:
        for eval_date in eval_dates:
            as_of = datetime(
                eval_date.year, eval_date.month, eval_date.day,
                23, 59, 59, tzinfo=timezone.utc
            )
            # Global baselines are identical for every symbol at a given
            # decision date/horizon. Cache them once instead of rescanning
            # the full history for every prediction.
            global_baseline_cache = {}
            for realized in indexes["eval_by_date"][eval_date]:
                # Realized row itself must finish after decision time to be a true OOS target.
                if realized["_target_dt"] <= as_of:
                    continue

                symbol = realized["_symbol"]
                regime = realized["_regime"]
                horizon = realized["_horizon"]

                engine_rows, expected_cohort = choose_engine_rows(
                    indexes, symbol, regime, horizon, as_of, minimum_sample_count
                )
                if not engine_rows:
                    continue
                if any(r["_target_dt"] >= as_of for r in engine_rows):
                    chronology_violations += 1
                    continue

                context = DecisionContext(
                    as_of=as_of,
                    symbol=symbol,
                    decision_id=f"wf-{eval_date}-{symbol}-{horizon}",
                    feature_snapshot={
                        "forecast_history_rows": [clean_row(r) for r in engine_rows]
                    },
                    metadata={"forecast_horizon_days": horizon},
                )
                state = MarketState(as_of=as_of, symbol=symbol, regime=regime)
                engine_fc = serialize_forecast(engine.forecast(context, state))
                actual_cohort = str(
                    engine_fc.get("auxiliary", {}).get("conditioning_cohort")
                )
                if actual_cohort != expected_cohort:
                    engine_cohort_mismatch += 1

                symbol_rows = completed_slice(
                    indexes, "symbol", (symbol, horizon), as_of
                )
                if len(symbol_rows) < minimum_sample_count:
                    symbol_rows = completed_slice(indexes, "global", horizon, as_of)
                if horizon not in global_baseline_cache:
                    global_rows = completed_slice(indexes, "global", horizon, as_of)
                    global_baseline_cache[horizon] = baseline_forecast(global_rows)

                model_fc = {
                    "engine": engine_fc,
                    "symbol_baseline": baseline_forecast(symbol_rows),
                    "global_baseline": global_baseline_cache[horizon],
                }

                actual_return = realized.get("forward_return")
                for model in models:
                    fc = model_fc[model]
                    for forecast_field, target_field in TARGET_MAP.items():
                        numeric[model][forecast_field].add(
                            fc.get(forecast_field), realized.get(target_field)
                        )
                    probability[model].add(
                        fc.get("probability_up"), actual_return
                    )
                    tails[model].add(
                        fc.get("downside_tail"),
                        fc.get("upside_tail"),
                        actual_return,
                    )
                    by_horizon[horizon][model]["return"].add(
                        fc.get("expected_return"), actual_return
                    )
                    by_horizon[horizon][model]["prob"].add(
                        fc.get("probability_up"), actual_return
                    )

                aux = engine_fc.get("auxiliary", {})
                sc = int(aux.get("sample_count", 0))
                sample_counts.append(sc)
                cohort_counts[actual_cohort] += 1
                minimum_met += int(bool(aux.get("minimum_sample_met", False)))
                predictions += 1

                row_out = {
                    "decision_date": eval_date.isoformat(),
                    "symbol": symbol,
                    "horizon_days": horizon,
                    "regime": regime,
                    "engine_cohort": actual_cohort,
                    "engine_sample_count": sc,
                    "engine_forecast": {
                        k: engine_fc.get(k)
                        for k in (
                            "expected_return", "probability_up",
                            "expected_absolute_move", "realized_volatility",
                            "implied_volatility_change", "iv_realized_spread",
                            "skew_forecast", "term_structure_forecast",
                            "downside_tail", "upside_tail",
                            "drawdown_before_upside",
                        )
                    },
                    "symbol_baseline": {
                        k: model_fc["symbol_baseline"].get(k)
                        for k in (
                            "expected_return", "probability_up",
                            "downside_tail", "upside_tail",
                        )
                    },
                    "global_baseline": {
                        k: model_fc["global_baseline"].get(k)
                        for k in (
                            "expected_return", "probability_up",
                            "downside_tail", "upside_tail",
                        )
                    },
                    "realized": {
                        target: realized.get(target)
                        for target in set(TARGET_MAP.values())
                    },
                }
                out.write(json.dumps(row_out, separators=(",", ":"), sort_keys=True) + "\n")

    metric_summary = {
        model: {
            "numeric": {
                field: acc.summary()
                for field, acc in numeric[model].items()
            },
            "probability_up": probability[model].summary(),
            "return_tails": tails[model].summary(),
        }
        for model in models
    }

    horizon_summary = {}
    for horizon, data in sorted(by_horizon.items()):
        horizon_summary[str(horizon)] = {
            model: {
                "expected_return": data[model]["return"].summary(),
                "probability_up": data[model]["prob"].summary(),
            }
            for model in models
        }

    # Promotion evidence: engine must beat both baselines on return RMSE and Brier.
    engine_rmse = metric_summary["engine"]["numeric"]["expected_return"]["rmse"]
    symbol_rmse = metric_summary["symbol_baseline"]["numeric"]["expected_return"]["rmse"]
    global_rmse = metric_summary["global_baseline"]["numeric"]["expected_return"]["rmse"]
    engine_brier = metric_summary["engine"]["probability_up"]["brier"]
    symbol_brier = metric_summary["symbol_baseline"]["probability_up"]["brier"]
    global_brier = metric_summary["global_baseline"]["probability_up"]["brier"]

    def lower_better(a, b):
        return a is not None and b is not None and a < b

    beats_symbol_return = lower_better(engine_rmse, symbol_rmse)
    beats_global_return = lower_better(engine_rmse, global_rmse)
    beats_symbol_prob = lower_better(engine_brier, symbol_brier)
    beats_global_prob = lower_better(engine_brier, global_brier)

    return {
        "evaluation_start": start_date.isoformat(),
        "evaluation_end": end_date.isoformat(),
        "date_step": date_step,
        "evaluation_date_count": len(eval_dates),
        "prediction_count": predictions,
        "cohort_counts": dict(cohort_counts),
        "minimum_sample_met_fraction": minimum_met/predictions if predictions else 0.0,
        "sample_count_min": min(sample_counts) if sample_counts else 0,
        "sample_count_median": (
            statistics.median(sample_counts) if sample_counts else 0
        ),
        "sample_count_max": max(sample_counts) if sample_counts else 0,
        "engine_cohort_mismatch_count": engine_cohort_mismatch,
        "chronology_violation_count": chronology_violations,
        "metrics": metric_summary,
        "by_horizon": horizon_summary,
        "promotion_evidence": {
            "engine_beats_symbol_baseline_return_rmse": beats_symbol_return,
            "engine_beats_global_baseline_return_rmse": beats_global_return,
            "engine_beats_symbol_baseline_brier": beats_symbol_prob,
            "engine_beats_global_baseline_brier": beats_global_prob,
            "all_four_primary_lift_tests_pass": all((
                beats_symbol_return, beats_global_return,
                beats_symbol_prob, beats_global_prob,
            )),
        },
        "is_ready": (
            predictions > 0
            and engine_cohort_mismatch == 0
            and chronology_violations == 0
        ),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", required=True)
    ap.add_argument("--output-root", required=True)
    ap.add_argument("--start-date", default="2023-01-01")
    ap.add_argument("--end-date", default="2026-04-30")
    ap.add_argument("--date-step", type=int, default=20)
    ap.add_argument("--minimum-sample-count", type=int, default=30)
    args = ap.parse_args()

    history_path = Path(args.history).resolve()
    out = Path(args.output_root).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not history_path.exists():
        raise RuntimeError(f"Forecast history missing: {history_path}")
    if args.date_step <= 0:
        raise RuntimeError("date-step must be positive")

    history = load_history(history_path)
    indexes = build_sorted_indexes(history)

    rows_path = out / "signalforge_forecast_walkforward_calibration_rows_v146.jsonl"
    stats = evaluate(
        history=history,
        indexes=indexes,
        output_rows_path=rows_path,
        start_date=date.fromisoformat(args.start_date),
        end_date=date.fromisoformat(args.end_date),
        date_step=args.date_step,
        minimum_sample_count=args.minimum_sample_count,
    )

    lift = stats["promotion_evidence"]
    if stats["is_ready"] and lift["all_four_primary_lift_tests_pass"]:
        decision = "BASELINE_FORECAST_ENGINE_HAS_OUT_OF_SAMPLE_LIFT"
        next_gate = "FORECAST_ENGINE_CURRENT_WORKFLOW_SHADOW_BINDING"
    elif stats["is_ready"]:
        decision = "BASELINE_FORECAST_ENGINE_CALIBRATED_BUT_NOT_PROMOTABLE"
        next_gate = "FORECAST_MODEL_REFINEMENT"
    else:
        decision = "CALIBRATION_EVALUATION_NOT_READY"
        next_gate = "FORECAST_CALIBRATION_REPAIR"

    summary = {
        "artifact_type": "signalforge_forecast_walkforward_calibration",
        "version": "1.4.6",
        "history_source": str(history_path),
        "stats": stats,
        "decision": decision,
        "current_workflow_changed": False,
        "strategy_selection_used": False,
        "next_gate": next_gate,
        "rows_path": str(rows_path),
    }
    summary_path = out / "forecast_walkforward_calibration_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    metrics = stats["metrics"]
    print()
    print("--- Forecast walk-forward calibration input ---")
    print(f"history rows:                     {len(history):,}")
    print(f"evaluation window:                {stats['evaluation_start']} -> {stats['evaluation_end']}")
    print(f"evaluation date step:             {stats['date_step']}")
    print(f"evaluation dates:                 {stats['evaluation_date_count']:,}")
    print(f"predictions evaluated:            {stats['prediction_count']:,}")
    print(f"cohort counts:                    {stats['cohort_counts']}")
    print(f"sample count min/median/max:       {stats['sample_count_min']}/{stats['sample_count_median']}/{stats['sample_count_max']}")
    print()

    print("--- primary calibration comparison ---")
    for model in ("engine", "symbol_baseline", "global_baseline"):
        rm = metrics[model]["numeric"]["expected_return"]
        pr = metrics[model]["probability_up"]
        tails = metrics[model]["return_tails"]
        print(
            f"{model:18} return_MAE={rm['mae']:.8f} "
            f"return_RMSE={rm['rmse']:.8f} "
            f"return_corr={(rm['correlation'] if rm['correlation'] is not None else float('nan')):.6f} "
            f"Brier={pr['brier']:.8f} "
            f"accuracy={pr['direction_accuracy']:.6f} "
            f"p05_p95_inside={tails['p05_p95_inside_fraction']:.6f}"
        )
    print()

    print("--- Forecast calibration compact ---")
    print(f"is_ready:                             {stats['is_ready']}")
    print(f"chronology violations:                {stats['chronology_violation_count']}")
    print(f"engine cohort mismatches:              {stats['engine_cohort_mismatch_count']}")
    print(f"minimum-sample-met fraction:           {stats['minimum_sample_met_fraction']:.6f}")
    print(f"beats symbol baseline return RMSE:      {lift['engine_beats_symbol_baseline_return_rmse']}")
    print(f"beats global baseline return RMSE:      {lift['engine_beats_global_baseline_return_rmse']}")
    print(f"beats symbol baseline Brier:            {lift['engine_beats_symbol_baseline_brier']}")
    print(f"beats global baseline Brier:            {lift['engine_beats_global_baseline_brier']}")
    print(f"all four primary lift tests pass:       {lift['all_four_primary_lift_tests_pass']}")
    print(f"decision:                               {decision}")
    print("current workflow changed:               False")
    print("strategy selection used:                False")
    print(f"next gate:                              {next_gate}")
    print()

    print("--- engine target metric compact ---")
    for field, item in metrics["engine"]["numeric"].items():
        corr = item["correlation"]
        print(
            f"{field:32} n={item['n']:>7,} "
            f"MAE={(item['mae'] if item['mae'] is not None else float('nan')):.8f} "
            f"RMSE={(item['rmse'] if item['rmse'] is not None else float('nan')):.8f} "
            f"corr={(corr if corr is not None else float('nan')):.6f}"
        )
    print()
    print(f"Rows:    {rows_path}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()
