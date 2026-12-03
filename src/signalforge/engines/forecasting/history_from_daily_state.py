from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

DEFAULT_HORIZONS = (5, 10, 20, 40, 60)
REGIME_REL = (
    r"data\canonical\signalforge_pipeline\00_qc_source_root\source_support"
    r"\fred_regime\fred_regime_pipeline\signalforge_fred_regime_pipeline.json"
)

DATE_ALIASES = (
    "date", "as_of_date", "observation_date", "week_end", "week_start",
    "effective_date", "period_end", "timestamp", "as_of",
)
DIRECT_REGIME_ALIASES = (
    "regime_state", "macro_regime", "macro_regime_label",
    "composite_macro_regime", "market_regime", "regime_label",
)
REGIME_COMPONENT_GROUPS = (
    ("growth", ("growth_state", "growth_regime", "growth")),
    ("inflation", ("inflation_state", "inflation_regime", "inflation")),
    ("rates", ("rates_state", "rate_state", "rates_regime", "rate_regime")),
    ("liquidity", ("liquidity_state", "liquidity_regime", "liquidity")),
    ("risk", ("risk_state", "risk_regime", "risk_environment")),
    ("credit", ("credit_state", "credit_regime", "credit")),
    ("curve", ("curve_state", "curve_regime", "yield_curve_state", "curve")),
)


@dataclass(frozen=True)
class DailyStatePoint:
    day: date
    price: float
    atm_iv: float | None
    skew: float | None
    term_structure: float | None


def _finite(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    if len(text) == 8 and text.isdigit():
        try:
            return datetime.strptime(text, "%Y%m%d").date()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _eod_utc(day: date) -> str:
    return datetime(
        day.year, day.month, day.day, 23, 59, 59, tzinfo=timezone.utc
    ).isoformat().replace("+00:00", "Z")


def _walk_mappings(value: Any) -> Iterable[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        yield value
        for child in value.values():
            if isinstance(child, (Mapping, list)):
                yield from _walk_mappings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_mappings(child)


def _low(row: Mapping[str, Any]) -> dict[str, Any]:
    return {str(k).strip().lower(): v for k, v in row.items()}


def _direct_regime(low: Mapping[str, Any]) -> str | None:
    for key in DIRECT_REGIME_ALIASES:
        value = low.get(key)
        if value not in (None, ""):
            text = str(value).strip()
            if text:
                return text
    return None


def _composite_regime(low: Mapping[str, Any]) -> str | None:
    parts = []
    for _, aliases in REGIME_COMPONENT_GROUPS:
        value = None
        for key in aliases:
            candidate = low.get(key)
            if candidate not in (None, ""):
                value = str(candidate).strip()
                break
        if value:
            parts.append(value)
    # Require several dimensions so arbitrary mappings do not become regimes.
    return "|".join(parts) if len(parts) >= 4 else None


def load_regime_series(path: Path) -> tuple[list[date], list[str], dict[str, Any]]:
    if not path.exists():
        return [], [], {
            "source": str(path),
            "is_available": False,
            "point_count": 0,
            "resolution_mode": "missing",
        }

    obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    direct_pairs = {}
    composite_pairs = {}
    inspected = 0
    date_field_counts = Counter()

    for row in _walk_mappings(obj):
        inspected += 1
        low = _low(row)
        day = None
        for key in DATE_ALIASES:
            if key in low:
                day = _date(low.get(key))
                if day:
                    date_field_counts[key] += 1
                    break
        if day is None:
            continue

        direct = _direct_regime(low)
        if direct:
            direct_pairs[day] = direct

        composite = _composite_regime(low)
        if composite:
            composite_pairs[day] = composite

    if len(direct_pairs) >= len(composite_pairs) and direct_pairs:
        chosen = direct_pairs
        mode = "direct_regime_label"
    elif composite_pairs:
        chosen = composite_pairs
        mode = "derived_composite_regime"
    else:
        chosen = {}
        mode = "unresolved"

    days = sorted(chosen)
    labels = [chosen[d] for d in days]
    return days, labels, {
        "source": str(path),
        "is_available": bool(days),
        "objects_inspected": inspected,
        "date_field_counts": dict(date_field_counts),
        "direct_regime_point_count": len(direct_pairs),
        "composite_regime_point_count": len(composite_pairs),
        "point_count": len(days),
        "resolution_mode": mode,
        "min_date": days[0].isoformat() if days else None,
        "max_date": days[-1].isoformat() if days else None,
    }


def regime_asof(days: Sequence[date], labels: Sequence[str], day: date) -> str | None:
    if not days:
        return None
    idx = bisect.bisect_right(days, day) - 1
    return labels[idx] if idx >= 0 else None


def load_daily_state(path: Path) -> tuple[dict[str, list[DailyStatePoint]], dict[str, Any]]:
    by_symbol: dict[str, list[DailyStatePoint]] = defaultdict(list)
    rows = accepted = 0
    missing_price = 0
    atm = skew = term = 0
    min_day = None
    max_day = None

    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            rows += 1
            try:
                row = json.loads(line)
            except Exception:
                continue
            if not isinstance(row, Mapping):
                continue

            symbol = str(row.get("underlying_symbol") or "").strip().upper()
            day = _date(row.get("quote_date"))
            price = _finite(row.get("underlying_price"))
            if not symbol or day is None:
                continue
            if price is None or price <= 0:
                missing_price += 1
                continue

            atm_iv = _finite(row.get("atm_iv"))
            skew_val = _finite(row.get("skew"))
            term_val = _finite(row.get("term_structure"))

            by_symbol[symbol].append(
                DailyStatePoint(
                    day=day,
                    price=price,
                    atm_iv=atm_iv,
                    skew=skew_val,
                    term_structure=term_val,
                )
            )
            accepted += 1
            atm += int(atm_iv is not None)
            skew += int(skew_val is not None)
            term += int(term_val is not None)
            min_day = day if min_day is None or day < min_day else min_day
            max_day = day if max_day is None or day > max_day else max_day

    # Enforce one point per symbol/date and deterministic chronology.
    duplicates = 0
    result = {}
    for symbol, points in by_symbol.items():
        dedup = {}
        for p in points:
            if p.day in dedup:
                duplicates += 1
            dedup[p.day] = p
        result[symbol] = [dedup[d] for d in sorted(dedup)]

    return result, {
        "input_rows": rows,
        "accepted_price_rows": accepted,
        "missing_underlying_price_rows": missing_price,
        "duplicate_symbol_date_rows": duplicates,
        "symbol_count": len(result),
        "min_date": min_day.isoformat() if min_day else None,
        "max_date": max_day.isoformat() if max_day else None,
        "atm_iv_coverage_on_accepted": atm / accepted if accepted else 0.0,
        "skew_coverage_on_accepted": skew / accepted if accepted else 0.0,
        "term_structure_coverage_on_accepted": term / accepted if accepted else 0.0,
    }


def _realized_vol(points: Sequence[DailyStatePoint], start: int, end: int) -> float | None:
    log_returns = []
    for i in range(start + 1, end + 1):
        p0 = points[i - 1].price
        p1 = points[i].price
        if p0 > 0 and p1 > 0:
            log_returns.append(math.log(p1 / p0))
    if len(log_returns) < 2:
        return None
    return statistics.stdev(log_returns) * math.sqrt(252.0)


def _adverse_excursion(points: Sequence[DailyStatePoint], start: int, end: int) -> float | None:
    p0 = points[start].price
    if p0 <= 0 or end <= start:
        return None
    vals = [points[i].price / p0 - 1.0 for i in range(start + 1, end + 1)]
    # Drawdown is an adverse excursion from the starting price.  A path that
    # never falls below start has zero drawdown, not a positive value.
    return min(0.0, min(vals)) if vals else None


def materialize(
    daily_state: Mapping[str, Sequence[DailyStatePoint]],
    output_path: Path,
    horizons: Sequence[int],
    regime_days: Sequence[date],
    regime_labels: Sequence[str],
) -> dict[str, Any]:
    counts = Counter()
    horizon_counts = Counter()
    symbol_counts = Counter()
    min_feature = None
    max_target = None

    with output_path.open("w", encoding="utf-8") as out:
        for symbol, points in sorted(daily_state.items()):
            days = [p.day for p in points]
            if len(points) < 3:
                continue

            for start_idx, start in enumerate(points[:-1]):
                regime = regime_asof(regime_days, regime_labels, start.day)

                for horizon in horizons:
                    target_calendar_day = start.day.fromordinal(start.day.toordinal() + horizon)
                    end_idx = bisect.bisect_left(days, target_calendar_day, lo=start_idx + 1)
                    if end_idx >= len(points):
                        continue

                    end = points[end_idx]
                    ret = end.price / start.price - 1.0
                    rv = _realized_vol(points, start_idx, end_idx)
                    adverse = _adverse_excursion(points, start_idx, end_idx)

                    iv_change = (
                        end.atm_iv - start.atm_iv
                        if start.atm_iv is not None and end.atm_iv is not None
                        else None
                    )
                    iv_realized_spread = (
                        start.atm_iv - rv
                        if start.atm_iv is not None and rv is not None
                        else None
                    )

                    row = {
                        "symbol": symbol,
                        "feature_as_of": _eod_utc(start.day),
                        "target_end": _eod_utc(end.day),
                        "horizon_days": int(horizon),
                        "regime": regime,
                        "forward_return": ret,
                        "forward_absolute_move": abs(ret),
                        "forward_realized_volatility": rv,
                        "forward_implied_volatility_change": iv_change,
                        "forward_iv_realized_spread": iv_realized_spread,
                        "forward_skew": end.skew,
                        "forward_term_structure": end.term_structure,
                        "forward_drawdown_before_upside": adverse,
                        "provenance": {
                            "materializer": "forecast_history_from_daily_state_v1.4.4",
                            "daily_state_authority": "recovered_320_v103",
                            "post_r5_policy": "excluded_after_v1.4.2d",
                            "horizon_semantics": "calendar_days_first_available_symbol_observation_on_or_after",
                            "feature_timestamp_semantics": "end_of_feature_calendar_day_utc",
                            "target_timestamp_semantics": "end_of_target_calendar_day_utc",
                            "strategy_outcomes_used": False,
                            "selected_trades_used": False,
                        },
                    }
                    out.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")

                    counts["rows"] += 1
                    counts["regime"] += int(regime is not None)
                    counts["return"] += 1
                    counts["realized_vol"] += int(rv is not None)
                    counts["iv_change"] += int(iv_change is not None)
                    counts["iv_realized_spread"] += int(iv_realized_spread is not None)
                    counts["skew"] += int(end.skew is not None)
                    counts["term"] += int(end.term_structure is not None)
                    counts["adverse"] += int(adverse is not None)
                    horizon_counts[int(horizon)] += 1
                    symbol_counts[symbol] += 1
                    min_feature = start.day if min_feature is None or start.day < min_feature else min_feature
                    max_target = end.day if max_target is None or end.day > max_target else max_target

    total = counts["rows"]
    def frac(name: str) -> float:
        return counts[name] / total if total else 0.0

    return {
        "row_count": total,
        "symbol_count": len(symbol_counts),
        "horizon_counts": dict(sorted(horizon_counts.items())),
        "min_feature_date": min_feature.isoformat() if min_feature else None,
        "max_target_date": max_target.isoformat() if max_target else None,
        "coverage": {
            "regime": frac("regime"),
            "forward_return": frac("return"),
            "forward_realized_volatility": frac("realized_vol"),
            "forward_implied_volatility_change": frac("iv_change"),
            "forward_iv_realized_spread": frac("iv_realized_spread"),
            "forward_skew": frac("skew"),
            "forward_term_structure": frac("term"),
            "forward_drawdown_before_upside": frac("adverse"),
        },
        "minimum_symbol_history_rows": min(symbol_counts.values()) if symbol_counts else 0,
        "maximum_symbol_history_rows": max(symbol_counts.values()) if symbol_counts else 0,
    }


def validate_history(path: Path) -> dict[str, Any]:
    rows = 0
    blockers = []
    last_key = None
    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line_no, line in enumerate(fh, start=1):
            try:
                row = json.loads(line)
            except Exception:
                blockers.append(f"line {line_no}: invalid JSON")
                if len(blockers) >= 20:
                    break
                continue
            rows += 1
            try:
                feature = datetime.fromisoformat(str(row["feature_as_of"]).replace("Z", "+00:00"))
                target = datetime.fromisoformat(str(row["target_end"]).replace("Z", "+00:00"))
                horizon = int(row["horizon_days"])
            except Exception as exc:
                blockers.append(f"line {line_no}: required field parse failure: {exc}")
                if len(blockers) >= 20:
                    break
                continue

            if not feature < target:
                blockers.append(f"line {line_no}: feature_as_of >= target_end")
            if horizon <= 0:
                blockers.append(f"line {line_no}: nonpositive horizon")
            if row.get("forward_return") is None:
                blockers.append(f"line {line_no}: forward_return missing")
            if len(blockers) >= 20:
                break

    return {
        "is_ready": rows > 0 and not blockers,
        "row_count": rows,
        "blocker_count": len(blockers),
        "blockers": blockers,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--output-root", required=True)
    ap.add_argument("--daily-state", required=True)
    ap.add_argument("--horizons", default="5,10,20,40,60")
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    out = Path(args.output_root).resolve()
    out.mkdir(parents=True, exist_ok=True)
    daily_path = Path(args.daily_state).resolve()
    if not daily_path.exists():
        raise RuntimeError(f"Daily option state missing: {daily_path}")

    horizons = tuple(sorted({int(x.strip()) for x in args.horizons.split(",") if x.strip()}))
    if not horizons or any(h <= 0 for h in horizons):
        raise RuntimeError("Horizons must be positive integers.")

    regime_path = repo / REGIME_REL
    regime_days, regime_labels, regime_stats = load_regime_series(regime_path)
    daily, daily_stats = load_daily_state(daily_path)

    history_path = out / "signalforge_forecast_history_rows_v144.jsonl"
    materialized = materialize(
        daily_state=daily,
        output_path=history_path,
        horizons=horizons,
        regime_days=regime_days,
        regime_labels=regime_labels,
    )
    validation = validate_history(history_path)

    summary = {
        "artifact_type": "signalforge_forecast_history_from_daily_option_state",
        "version": "1.4.4",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "daily_state_source": str(daily_path),
        "daily_state_authority": "recovered_320_v103",
        "post_r5_policy": "excluded_after_v1.4.2d",
        "regime_source": str(regime_path),
        "regime_stats": regime_stats,
        "daily_state_stats": daily_stats,
        "horizons": list(horizons),
        "history_stats": materialized,
        "validation": validation,
        "strategy_outcomes_used": False,
        "selected_trades_used": False,
        "winner_filter_used": False,
        "future_rows_filtered_at_forecast_time": True,
        "canonical_mutation": False,
        "history_path": str(history_path),
        "next_gate": (
            "FORECAST_ENGINE_HISTORY_REPLAY"
            if validation["is_ready"]
            else "FORECAST_HISTORY_REPAIR"
        ),
    }
    summary_path = out / "forecast_history_materialization_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    cov = materialized["coverage"]
    print()
    print("--- forecast history source compact ---")
    print(f"daily state:                    {daily_path}")
    print(f"daily authority:                recovered_320_v103")
    print(f"daily rows accepted:            {daily_stats['accepted_price_rows']:,}")
    print(f"daily symbols:                  {daily_stats['symbol_count']:,}")
    print(f"regime source:                  {regime_path}")
    print(f"regime resolution:              {regime_stats['resolution_mode']}")
    print(f"regime points:                  {regime_stats['point_count']:,}")
    print()

    print("--- forecast history materialization compact ---")
    print(f"is_ready:                       {validation['is_ready']}")
    print(f"blocker_count:                  {validation['blocker_count']}")
    print(f"history rows:                   {materialized['row_count']:,}")
    print(f"symbols:                        {materialized['symbol_count']:,}")
    print(f"horizon counts:                 {materialized['horizon_counts']}")
    print(f"feature/target range:           {materialized['min_feature_date']} -> {materialized['max_target_date']}")
    print(f"regime coverage:                {cov['regime']:.6f}")
    print(f"return coverage:                {cov['forward_return']:.6f}")
    print(f"realized-vol coverage:          {cov['forward_realized_volatility']:.6f}")
    print(f"IV-change coverage:             {cov['forward_implied_volatility_change']:.6f}")
    print(f"IV-realized spread coverage:    {cov['forward_iv_realized_spread']:.6f}")
    print(f"skew coverage:                  {cov['forward_skew']:.6f}")
    print(f"term-structure coverage:        {cov['forward_term_structure']:.6f}")
    print(f"drawdown/path coverage:         {cov['forward_drawdown_before_upside']:.6f}")
    print("strategy outcomes used:         False")
    print("selected trades used:           False")
    print("winner filter used:             False")
    print("canonical mutation:             False")
    print(f"next gate:                      {summary['next_gate']}")
    print()
    print(f"History: {history_path}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()
