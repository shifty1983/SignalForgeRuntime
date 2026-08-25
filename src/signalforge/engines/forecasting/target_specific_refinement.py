from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from signalforge.engines.forecasting.walkforward_calibration import (
    build_sorted_indexes,
    completed_slice,
    load_history,
)


CONTINUOUS_TARGETS = {
    "expected_return": "forward_return",
    "expected_absolute_move": "forward_absolute_move",
    "realized_volatility": "forward_realized_volatility",
    "implied_volatility_change": "forward_implied_volatility_change",
    "iv_realized_spread": "forward_iv_realized_spread",
    "skew_forecast": "forward_skew",
    "term_structure_forecast": "forward_term_structure",
    "drawdown_before_upside": "forward_drawdown_before_upside",
}
ALL_TARGETS = ("probability_up",) + tuple(CONTINUOUS_TARGETS)

MODEL_NAMES = (
    "global",
    "symbol_or_global",
    "regime_or_global",
    "hierarchical30",
    "shrink_symbol_k30",
    "shrink_symbol_k100",
    "shrink_symbol_k300",
    "shrink_state_k30",
    "shrink_state_k100",
    "shrink_state_k300",
)


def finite(value: Any) -> float | None:
    if value is None:
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def summarize_cohort(rows: Sequence[Mapping[str, Any]]) -> dict[str, tuple[int, float | None]]:
    sums = defaultdict(float)
    counts = Counter()

    for row in rows:
        r = finite(row.get("forward_return"))
        if r is not None:
            counts["probability_up"] += 1
            sums["probability_up"] += 1.0 if r > 0 else 0.0

        for forecast_field, target_field in CONTINUOUS_TARGETS.items():
            value = finite(row.get(target_field))
            if value is not None:
                counts[forecast_field] += 1
                sums[forecast_field] += value

    return {
        target: (
            counts[target],
            sums[target] / counts[target] if counts[target] else None,
        )
        for target in ALL_TARGETS
    }


def blend(
    child: tuple[int, float | None],
    prior: tuple[int, float | None],
    k: float,
) -> tuple[int, float | None]:
    cn, cm = child
    _, pm = prior
    if pm is None:
        return child
    if cm is None or cn <= 0:
        return (0, pm)
    w = cn / (cn + k)
    return (cn, w * cm + (1.0 - w) * pm)


def candidate_values(
    target: str,
    global_s: Mapping[str, tuple[int, float | None]],
    symbol_s: Mapping[str, tuple[int, float | None]],
    regime_s: Mapping[str, tuple[int, float | None]],
    state_s: Mapping[str, tuple[int, float | None]],
    min_samples: int = 30,
) -> dict[str, float | None]:
    g = global_s[target]
    s = symbol_s[target]
    r = regime_s[target]
    sr = state_s[target]

    _, gm = g
    sn, sm = s
    rn, rm = r
    srn, srm = sr

    symbol_policy = sm if sn >= min_samples and sm is not None else gm
    regime_policy = rm if rn >= min_samples and rm is not None else gm

    if srn >= min_samples and srm is not None:
        hierarchy = srm
    elif sn >= min_samples and sm is not None:
        hierarchy = sm
    elif rn >= min_samples and rm is not None:
        hierarchy = rm
    else:
        hierarchy = gm

    result = {
        "global": gm,
        "symbol_or_global": symbol_policy,
        "regime_or_global": regime_policy,
        "hierarchical30": hierarchy,
    }

    for k in (30.0, 100.0, 300.0):
        _, sym_blend = blend(s, g, k)
        result[f"shrink_symbol_k{int(k)}"] = sym_blend

        # Two-stage state shrinkage:
        # symbol -> global prior, then symbol+regime -> shrunk symbol prior.
        sym_prior = (sn, sym_blend)
        _, state_blend = blend(sr, sym_prior if sym_blend is not None else g, k)
        result[f"shrink_state_k{int(k)}"] = state_blend

    return result


class Score:
    def __init__(self, probability: bool):
        self.probability = probability
        self.n = 0
        self.sse = 0.0
        self.pred = []
        self.actual = []

    def add(self, pred: Any, actual: Any):
        p = finite(pred)
        a = finite(actual)
        if p is None or a is None:
            return
        if self.probability:
            p = min(max(p, 0.0), 1.0)
        err = p - a
        self.n += 1
        self.sse += err * err
        self.pred.append(p)
        self.actual.append(a)

    def value(self) -> float | None:
        return self.sse / self.n if self.n else None

    def summary(self) -> dict[str, Any]:
        if not self.n:
            return {
                "n": 0,
                "selection_metric": "brier" if self.probability else "rmse",
                "score": None,
                "rmse": None,
                "correlation": None,
            }

        mse = self.sse / self.n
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
            "selection_metric": "brier" if self.probability else "rmse",
            "score": mse if self.probability else math.sqrt(mse),
            "rmse": math.sqrt(mse),
            "correlation": corr,
        }


def actual_value(row: Mapping[str, Any], target: str) -> float | None:
    if target == "probability_up":
        r = finite(row.get("forward_return"))
        return None if r is None else (1.0 if r > 0 else 0.0)
    return finite(row.get(CONTINUOUS_TARGETS[target]))


def select_dates(
    indexes: Mapping[str, Any],
    start: date,
    end: date,
    step: int,
) -> list[date]:
    dates = [d for d in sorted(indexes["eval_by_date"]) if start <= d <= end]
    return dates[::step]


def collect_scores(
    indexes: Mapping[str, Any],
    eval_dates: Sequence[date],
    selected_models: Mapping[tuple[str, int], str] | None = None,
) -> tuple[
    dict[tuple[str, int, str], Score],
    dict[tuple[str, int], Score],
    dict[tuple[str, int], Score],
    dict[str, Any],
]:
    all_scores: dict[tuple[str, int, str], Score] = {}
    selected_scores: dict[tuple[str, int], Score] = {}
    global_scores: dict[tuple[str, int], Score] = {}
    metadata = Counter()

    for eval_date in eval_dates:
        as_of = datetime(
            eval_date.year, eval_date.month, eval_date.day,
            23, 59, 59, tzinfo=timezone.utc
        )
        cache = {}

        def cohort(kind: str, key: Any) -> Mapping[str, tuple[int, float | None]]:
            cache_key = (kind, key)
            if cache_key not in cache:
                cache[cache_key] = summarize_cohort(
                    completed_slice(indexes, kind, key, as_of)
                )
            return cache[cache_key]

        for realized in indexes["eval_by_date"][eval_date]:
            if realized["_target_dt"] <= as_of:
                continue

            symbol = realized["_symbol"]
            regime = realized["_regime"]
            horizon = realized["_horizon"]

            global_s = cohort("global", horizon)
            symbol_s = cohort("symbol", (symbol, horizon))
            regime_s = (
                cohort("regime", (regime, horizon))
                if regime is not None
                else {t: (0, None) for t in ALL_TARGETS}
            )
            state_s = (
                cohort("symbol_regime", (symbol, regime, horizon))
                if regime is not None
                else {t: (0, None) for t in ALL_TARGETS}
            )

            for target in ALL_TARGETS:
                actual = actual_value(realized, target)
                if actual is None:
                    continue

                values = candidate_values(
                    target, global_s, symbol_s, regime_s, state_s
                )

                for model, pred in values.items():
                    key = (target, horizon, model)
                    if key not in all_scores:
                        all_scores[key] = Score(target == "probability_up")
                    all_scores[key].add(pred, actual)

                gkey = (target, horizon)
                if gkey not in global_scores:
                    global_scores[gkey] = Score(target == "probability_up")
                global_scores[gkey].add(values["global"], actual)

                if selected_models is not None:
                    model = selected_models.get(gkey, "global")
                    if gkey not in selected_scores:
                        selected_scores[gkey] = Score(target == "probability_up")
                    selected_scores[gkey].add(values.get(model), actual)

                metadata["evaluated_target_rows"] += 1

        metadata["evaluation_dates"] += 1

    return all_scores, selected_scores, global_scores, dict(metadata)


def choose_model_map(
    development_scores: Mapping[tuple[str, int, str], Score],
    horizons: Sequence[int],
) -> tuple[dict[tuple[str, int], str], dict[str, Any]]:
    selected = {}
    diagnostics = {}

    for target in ALL_TARGETS:
        for horizon in horizons:
            candidates = []
            for model in MODEL_NAMES:
                score = development_scores.get((target, horizon, model))
                if score is None or score.n == 0 or score.value() is None:
                    continue
                candidates.append((score.value(), model, score.n))

            if not candidates:
                selected[(target, horizon)] = "global"
                diagnostics[f"{target}:{horizon}"] = {
                    "selected_model": "global",
                    "reason": "no_development_candidate",
                }
                continue

            candidates.sort(key=lambda x: (x[0], MODEL_NAMES.index(x[1])))
            best_score, best_model, best_n = candidates[0]
            selected[(target, horizon)] = best_model
            diagnostics[f"{target}:{horizon}"] = {
                "selected_model": best_model,
                "development_score": best_score,
                "development_n": best_n,
                "top_candidates": [
                    {"model": model, "score": value, "n": n}
                    for value, model, n in candidates[:5]
                ],
            }

    return selected, diagnostics


def flatten_model_map(model_map: Mapping[tuple[str, int], str]) -> dict[str, str]:
    return {
        f"{target}:{horizon}": model
        for (target, horizon), model in sorted(model_map.items())
    }


def aggregate_target_holdout(
    selected_scores: Mapping[tuple[str, int], Score],
    global_scores: Mapping[tuple[str, int], Score],
    horizons: Sequence[int],
) -> dict[str, Any]:
    result = {}
    for target in ALL_TARGETS:
        sel = Score(target == "probability_up")
        glob = Score(target == "probability_up")

        for horizon in horizons:
            s = selected_scores.get((target, horizon))
            g = global_scores.get((target, horizon))
            if s:
                for p, a in zip(s.pred, s.actual):
                    sel.add(p, a)
            if g:
                for p, a in zip(g.pred, g.actual):
                    glob.add(p, a)

        ss = sel.summary()
        gs = glob.summary()
        selected_score = ss["score"]
        global_score = gs["score"]
        lift = None
        if (
            selected_score is not None and global_score is not None
            and global_score > 0
        ):
            lift = (global_score - selected_score) / global_score

        result[target] = {
            "selected": ss,
            "global": gs,
            "relative_score_improvement_vs_global": lift,
        }
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", required=True)
    ap.add_argument("--output-root", required=True)
    ap.add_argument("--development-start", default="2023-01-01")
    ap.add_argument("--development-end", default="2024-12-31")
    ap.add_argument("--holdout-start", default="2025-01-01")
    ap.add_argument("--holdout-end", default="2026-04-30")
    ap.add_argument("--date-step", type=int, default=20)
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
    horizons = sorted({r["_horizon"] for r in history})

    development_dates = select_dates(
        indexes,
        date.fromisoformat(args.development_start),
        date.fromisoformat(args.development_end),
        args.date_step,
    )
    holdout_dates = select_dates(
        indexes,
        date.fromisoformat(args.holdout_start),
        date.fromisoformat(args.holdout_end),
        args.date_step,
    )

    dev_scores, _, _, dev_meta = collect_scores(indexes, development_dates)
    model_map, selection_diag = choose_model_map(dev_scores, horizons)

    _, holdout_selected, holdout_global, holdout_meta = collect_scores(
        indexes, holdout_dates, selected_models=model_map
    )
    target_holdout = aggregate_target_holdout(
        holdout_selected, holdout_global, horizons
    )

    chosen_counts = Counter(model_map.values())

    # Directional neutrality is acceptable: target-specific selector may choose
    # global history for return/probability. Require non-degradation versus global.
    return_lift = target_holdout["expected_return"]["relative_score_improvement_vs_global"]
    prob_lift = target_holdout["probability_up"]["relative_score_improvement_vs_global"]
    return_nondegrade = return_lift is not None and return_lift >= -0.005
    prob_nondegrade = prob_lift is not None and prob_lift >= -0.005

    non_directional = [
        t for t in ALL_TARGETS
        if t not in {"expected_return", "probability_up"}
    ]
    meaningful_wins = [
        t for t in non_directional
        if (
            target_holdout[t]["relative_score_improvement_vs_global"] is not None
            and target_holdout[t]["relative_score_improvement_vs_global"] >= 0.02
        )
    ]

    if return_nondegrade and prob_nondegrade and len(meaningful_wins) >= 2:
        decision = "TARGET_SPECIFIC_REFINEMENT_SUPPORTED"
        next_gate = "CALIBRATED_MULTI_TARGET_ENGINE_FREEZE"
    else:
        decision = "TARGET_SPECIFIC_EMPIRICAL_REFINEMENT_INSUFFICIENT"
        next_gate = "FEATURE_NATIVE_FORECAST_MODELING"

    summary = {
        "artifact_type": "signalforge_target_specific_forecast_refinement",
        "version": "1.4.7",
        "history_source": str(history_path),
        "development_window": {
            "start": args.development_start,
            "end": args.development_end,
            "date_step": args.date_step,
            "date_count": len(development_dates),
        },
        "holdout_window": {
            "start": args.holdout_start,
            "end": args.holdout_end,
            "date_step": args.date_step,
            "date_count": len(holdout_dates),
        },
        "candidate_models": list(MODEL_NAMES),
        "model_map": flatten_model_map(model_map),
        "model_selection_diagnostics": selection_diag,
        "chosen_model_counts": dict(chosen_counts),
        "development_metadata": dev_meta,
        "holdout_metadata": holdout_meta,
        "holdout_target_results": target_holdout,
        "promotion_evidence": {
            "expected_return_nondegradation_vs_global": return_nondegrade,
            "probability_up_nondegradation_vs_global": prob_nondegrade,
            "meaningful_non_directional_wins": meaningful_wins,
            "meaningful_non_directional_win_count": len(meaningful_wins),
        },
        "decision": decision,
        "current_workflow_changed": False,
        "strategy_selection_used": False,
        "next_gate": next_gate,
    }

    summary_path = out / "target_specific_forecast_refinement_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    model_map_path = out / "target_specific_forecast_model_map_v147.json"
    model_map_path.write_text(
        json.dumps({
            "version": "1.4.7",
            "development_window": summary["development_window"],
            "model_map": summary["model_map"],
        }, indent=2),
        encoding="utf-8",
    )

    print()
    print("--- target-specific refinement design compact ---")
    print(f"history rows:                    {len(history):,}")
    print(f"development dates:               {len(development_dates)}")
    print(f"holdout dates:                   {len(holdout_dates)}")
    print(f"horizons:                        {horizons}")
    print(f"candidate models:                {len(MODEL_NAMES)}")
    print(f"chosen model counts:             {dict(chosen_counts)}")
    print()

    print("--- target-specific holdout compact ---")
    for target in ALL_TARGETS:
        item = target_holdout[target]
        sel = item["selected"]
        glob = item["global"]
        lift = item["relative_score_improvement_vs_global"]
        metric = sel["selection_metric"]
        print(
            f"{target:32} metric={metric:5} "
            f"n={sel['n']:>6,} "
            f"selected={sel['score'] if sel['score'] is not None else float('nan'):.8f} "
            f"global={glob['score'] if glob['score'] is not None else float('nan'):.8f} "
            f"lift={(lift if lift is not None else float('nan')):+.4%} "
            f"corr={(sel['correlation'] if sel['correlation'] is not None else float('nan')):.6f}"
        )
    print()

    print("--- selected target/horizon model map ---")
    for target in ALL_TARGETS:
        choices = [
            f"{h}:{model_map[(target, h)]}"
            for h in horizons
        ]
        print(f"{target:32} {' | '.join(choices)}")
    print()

    evidence = summary["promotion_evidence"]
    print("--- target-specific refinement decision compact ---")
    print(f"return nondegradation vs global:       {evidence['expected_return_nondegradation_vs_global']}")
    print(f"probability nondegradation vs global:  {evidence['probability_up_nondegradation_vs_global']}")
    print(f"meaningful non-directional wins:       {evidence['meaningful_non_directional_wins']}")
    print(f"meaningful non-directional win count:  {evidence['meaningful_non_directional_win_count']}")
    print(f"decision:                              {decision}")
    print("current workflow changed:              False")
    print("strategy selection used:               False")
    print(f"next gate:                             {next_gate}")
    print()
    print(f"Model map: {model_map_path}")
    print(f"Summary:   {summary_path}")


if __name__ == "__main__":
    main()
