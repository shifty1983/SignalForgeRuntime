from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Iterator

from signalforge.options_execution.rolling_symbol_execution_metrics import (
    classify_rolling_liquidity,
)


HISTORICAL_REPLAY_MODE = "historical_replay"
CURRENT_DECISION_MODE = "current_decision"
VALID_MODES = {HISTORICAL_REPLAY_MODE, CURRENT_DECISION_MODE}

SYMBOL_FIELDS = (
    "underlying_symbol",
    "symbol",
    "requested_underlying_symbol",
    "option_underlying",
    "underlying",
    "root_symbol",
    "ticker",
)
DATE_FIELDS = (
    "quote_date",
    "date",
    "as_of_date",
    "decision_date",
    "trade_date",
)


@dataclass
class _MetricAccumulator:
    row_count: int = 0
    bid_count: int = 0
    ask_count: int = 0
    mid_count: int = 0
    spread_count: int = 0
    relative_spread_count: int = 0
    open_interest_count: int = 0
    volume_count: int = 0
    delta_count: int = 0
    dte_count: int = 0
    implied_volatility_count: int = 0
    quote_complete_count: int = 0
    greeks_complete_count: int = 0
    expirations: set[str] = field(default_factory=set)
    liquidity_tier_counts: Counter[str] = field(default_factory=Counter)
    spreads: list[float] = field(default_factory=list)
    relative_spreads: list[float] = field(default_factory=list)
    open_interests: list[float] = field(default_factory=list)
    volumes: list[float] = field(default_factory=list)
    deltas: list[float] = field(default_factory=list)
    dtes: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class SymbolDateMetricBuildResult:
    summary: dict[str, Any]
    rows: list[dict[str, Any]]


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            value = json.loads(line)
            if isinstance(value, dict):
                yield value


def _first_present(row: dict[str, Any], fields: Iterable[str]) -> Any:
    for field_name in fields:
        value = row.get(field_name)
        if value not in (None, ""):
            return value
    return None


def _normalize_symbol(row: dict[str, Any]) -> str | None:
    value = _first_present(row, SYMBOL_FIELDS)
    if value is None:
        return None
    text = str(value).strip().upper()
    return text or None


def _normalize_date(row: dict[str, Any]) -> str | None:
    value = _first_present(row, DATE_FIELDS)
    if value is None:
        return None
    text = str(value).strip()[:10]
    if not text:
        return None
    try:
        date.fromisoformat(text)
    except Exception:
        return None
    return text


def _to_float(value: Any) -> float | None:
    if value in (None, "", "NaN", "nan"):
        return None
    try:
        number = float(value)
    except Exception:
        return None
    if number != number:
        return None
    return number


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value in (1, "1", "true", "True", "yes", "YES"):
        return True
    return False


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _average(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _maximum(values: list[float]) -> float | None:
    return max(values) if values else None


def _minimum(values: list[float]) -> float | None:
    return min(values) if values else None


def _rate(count: int, total: int) -> float:
    return count / total if total else 0.0


def _normalized_range(
    *,
    mode: str,
    decision_date: str | None,
    start_date: str | None,
    end_date: str | None,
) -> tuple[str | None, str | None, str | None]:
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported symbol/date metric mode: {mode}")

    normalized_decision_date = None
    if decision_date:
        normalized_decision_date = date.fromisoformat(str(decision_date)[:10]).isoformat()

    normalized_start = None
    if start_date:
        normalized_start = date.fromisoformat(str(start_date)[:10]).isoformat()

    normalized_end = None
    if end_date:
        normalized_end = date.fromisoformat(str(end_date)[:10]).isoformat()

    if mode == CURRENT_DECISION_MODE:
        if normalized_decision_date is None:
            raise ValueError("current_decision mode requires decision_date")
        if normalized_end is None:
            normalized_end = normalized_decision_date
        if normalized_end != normalized_decision_date:
            raise ValueError(
                "current_decision end_date must equal decision_date to prevent future-data use"
            )

    if normalized_start and normalized_end and normalized_start > normalized_end:
        raise ValueError("start_date must not be after end_date")

    return normalized_decision_date, normalized_start, normalized_end


def _source_contract_key(row: dict[str, Any], symbol: str, quote_date: str) -> tuple[str, str, str] | None:
    option_symbol = str(
        row.get("option_symbol")
        or row.get("option_contract_symbol")
        or row.get("contract_symbol")
        or ""
    ).strip()
    if not option_symbol:
        return None
    return symbol, quote_date, option_symbol


def _update(accumulator: _MetricAccumulator, row: dict[str, Any]) -> None:
    accumulator.row_count += 1

    bid = _to_float(row.get("bid") if "bid" in row else row.get("bid_price"))
    ask = _to_float(row.get("ask") if "ask" in row else row.get("ask_price"))
    mid = _to_float(
        row.get("mid_price")
        if "mid_price" in row
        else row.get("mid")
    )

    spread = _to_float(row.get("spread"))
    if spread is None and bid is not None and ask is not None:
        spread = ask - bid

    relative_spread = _to_float(
        row.get("spread_pct")
        if "spread_pct" in row
        else row.get("relative_spread")
    )
    if relative_spread is None and spread is not None and mid not in (None, 0):
        relative_spread = spread / mid

    open_interest = _to_float(
        row.get("open_interest")
        if "open_interest" in row
        else row.get("oi")
    )
    volume = _to_float(row.get("volume"))
    delta = _to_float(row.get("delta"))
    dte = _to_float(
        row.get("dte")
        if "dte" in row
        else row.get("days_to_expiration")
    )
    implied_volatility = _to_float(
        row.get("implied_volatility")
        if "implied_volatility" in row
        else row.get("iv")
    )

    if bid is not None:
        accumulator.bid_count += 1
    if ask is not None:
        accumulator.ask_count += 1
    if mid is not None:
        accumulator.mid_count += 1
    if spread is not None:
        accumulator.spread_count += 1
        accumulator.spreads.append(spread)
    if relative_spread is not None:
        accumulator.relative_spread_count += 1
        accumulator.relative_spreads.append(relative_spread)
    if open_interest is not None:
        accumulator.open_interest_count += 1
        accumulator.open_interests.append(open_interest)
    if volume is not None:
        accumulator.volume_count += 1
        accumulator.volumes.append(volume)
    if delta is not None:
        accumulator.delta_count += 1
        accumulator.deltas.append(delta)
    if dte is not None:
        accumulator.dte_count += 1
        accumulator.dtes.append(dte)
    if implied_volatility is not None:
        accumulator.implied_volatility_count += 1

    expiration = str(
        row.get("expiration")
        or row.get("expiration_date")
        or row.get("expiry")
        or ""
    ).strip()[:10]
    if expiration:
        accumulator.expirations.add(expiration)

    if _to_bool(row.get("quote_complete")) or (
        bid is not None and ask is not None and mid is not None
    ):
        accumulator.quote_complete_count += 1

    if _to_bool(row.get("greeks_complete")):
        accumulator.greeks_complete_count += 1

    tier = str(row.get("liquidity_tier") or "unknown").strip() or "unknown"
    accumulator.liquidity_tier_counts[tier] += 1


def _daily_liquidity_tier(accumulator: _MetricAccumulator) -> str:
    row_count = accumulator.row_count
    median_relative_spread = _median(accumulator.relative_spreads)
    ab_contract_count = (
        accumulator.liquidity_tier_counts.get("A", 0)
        + accumulator.liquidity_tier_counts.get("B", 0)
    )
    ab_contract_rate = _rate(ab_contract_count, row_count)

    # Reuse the established rolling threshold function. Passing a complete
    # synthetic observation count avoids its sample-size branch while keeping
    # the A/B/C/D thresholds owned in one place.
    return classify_rolling_liquidity(
        observation_count=5,
        avg_daily_contract_row_count=float(row_count),
        median_relative_spread=median_relative_spread,
        ab_day_rate=ab_contract_rate,
    )


def _build_output_row(
    symbol: str,
    quote_date: str,
    accumulator: _MetricAccumulator,
    *,
    mode: str,
) -> dict[str, Any]:
    row_count = accumulator.row_count
    daily_tier = _daily_liquidity_tier(accumulator)

    return {
        "adapter_type": "symbol_date_execution_metrics_builder",
        "artifact_type": "signalforge_options_execution_symbol_date_metrics",
        "contract": "options_execution_symbol_date_metrics",
        "mode": mode,
        "source": "option_contract_execution_features_v21",
        "asof_rule": "uses_only_contract_features_with_quote_date_equal_to_output_quote_date",
        "symbol": symbol,
        "underlying_symbol": symbol,
        "quote_date": quote_date,
        "row_count": row_count,
        "contract_count": row_count,
        "expiration_count": len(accumulator.expirations),
        "bid_count": accumulator.bid_count,
        "ask_count": accumulator.ask_count,
        "mid_count": accumulator.mid_count,
        "spread_count": accumulator.spread_count,
        "relative_spread_count": accumulator.relative_spread_count,
        "open_interest_count": accumulator.open_interest_count,
        "volume_count": accumulator.volume_count,
        "delta_count": accumulator.delta_count,
        "dte_count": accumulator.dte_count,
        "avg_spread": _average(accumulator.spreads),
        "median_spread": _median(accumulator.spreads),
        "max_spread": _maximum(accumulator.spreads),
        "avg_relative_spread": _average(accumulator.relative_spreads),
        "median_relative_spread": _median(accumulator.relative_spreads),
        "max_relative_spread": _maximum(accumulator.relative_spreads),
        "avg_open_interest": _average(accumulator.open_interests),
        "median_open_interest": _median(accumulator.open_interests),
        "max_open_interest": _maximum(accumulator.open_interests),
        "avg_volume": _average(accumulator.volumes),
        "median_volume": _median(accumulator.volumes),
        "max_volume": _maximum(accumulator.volumes),
        "min_delta": _minimum(accumulator.deltas),
        "max_delta": _maximum(accumulator.deltas),
        "min_dte": _minimum(accumulator.dtes),
        "max_dte": _maximum(accumulator.dtes),
        "quote_seen_rate": _rate(
            max(accumulator.bid_count, accumulator.ask_count, accumulator.mid_count),
            row_count,
        ),
        "bid_ask_complete_rate": _rate(
            min(accumulator.bid_count, accumulator.ask_count),
            row_count,
        ),
        "mid_available_rate": _rate(accumulator.mid_count, row_count),
        "spread_pct_available_rate": _rate(
            accumulator.relative_spread_count,
            row_count,
        ),
        "open_interest_seen_rate": _rate(accumulator.open_interest_count, row_count),
        "volume_seen_rate": _rate(accumulator.volume_count, row_count),
        "delta_seen_rate": _rate(accumulator.delta_count, row_count),
        "greeks_seen_rate": _rate(accumulator.greeks_complete_count, row_count),
        "iv_seen_rate": _rate(accumulator.implied_volatility_count, row_count),
        "quote_complete_rate": _rate(accumulator.quote_complete_count, row_count),
        "contract_liquidity_tier_counts": dict(
            sorted(accumulator.liquidity_tier_counts.items())
        ),
        "liquidity_tier": daily_tier,
    }


def build_symbol_date_execution_metrics(
    rows: Iterable[dict[str, Any]],
    *,
    mode: str = HISTORICAL_REPLAY_MODE,
    decision_date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> SymbolDateMetricBuildResult:
    normalized_decision_date, normalized_start, normalized_end = _normalized_range(
        mode=mode,
        decision_date=decision_date,
        start_date=start_date,
        end_date=end_date,
    )

    grouped: dict[tuple[str, str], _MetricAccumulator] = defaultdict(_MetricAccumulator)
    seen_contract_keys: set[tuple[str, str, str]] = set()
    duplicate_contract_keys: list[tuple[str, str, str]] = []

    input_row_count = 0
    included_row_count = 0
    bad_row_count = 0
    skipped_before_range_count = 0
    skipped_after_range_count = 0

    for source_row in rows:
        input_row_count += 1
        symbol = _normalize_symbol(source_row)
        quote_date = _normalize_date(source_row)

        if not symbol or not quote_date:
            bad_row_count += 1
            continue

        if normalized_start and quote_date < normalized_start:
            skipped_before_range_count += 1
            continue
        if normalized_end and quote_date > normalized_end:
            skipped_after_range_count += 1
            continue

        contract_key = _source_contract_key(source_row, symbol, quote_date)
        if contract_key is not None:
            if contract_key in seen_contract_keys:
                duplicate_contract_keys.append(contract_key)
            seen_contract_keys.add(contract_key)

        _update(grouped[(symbol, quote_date)], source_row)
        included_row_count += 1

    output_rows = [
        _build_output_row(symbol, quote_date, grouped[(symbol, quote_date)], mode=mode)
        for symbol, quote_date in sorted(grouped)
    ]

    exact_decision_rows = [
        row
        for row in output_rows
        if row["quote_date"] == normalized_decision_date
    ] if normalized_decision_date else []

    blockers: list[str] = []
    if bad_row_count:
        blockers.append("bad_option_contract_feature_rows")
    if duplicate_contract_keys:
        blockers.append("duplicate_option_contract_feature_keys")
    if not output_rows:
        blockers.append("no_symbol_date_execution_metric_rows")
    if mode == CURRENT_DECISION_MODE and not exact_decision_rows:
        blockers.append("no_option_contract_rows_for_decision_date")

    summary = {
        "adapter_type": "symbol_date_execution_metrics_builder",
        "artifact_type": "signalforge_options_execution_symbol_date_metrics",
        "contract": "options_execution_symbol_date_metrics",
        "schema_version": "signalforge_options_execution_symbol_date_metrics.v1",
        "mode": mode,
        "decision_date": normalized_decision_date,
        "start_date": normalized_start,
        "end_date": normalized_end,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "decision_state": (
            "current_symbol_date_execution_metrics_ready"
            if mode == CURRENT_DECISION_MODE and not blockers
            else "historical_symbol_date_execution_metrics_ready"
            if mode == HISTORICAL_REPLAY_MODE and not blockers
            else "symbol_date_execution_metrics_blocked"
        ),
        "input_row_count": input_row_count,
        "included_contract_row_count": included_row_count,
        "bad_row_count": bad_row_count,
        "duplicate_contract_key_count": len(duplicate_contract_keys),
        "duplicate_contract_keys_sample": [
            {
                "symbol": key[0],
                "quote_date": key[1],
                "option_symbol": key[2],
            }
            for key in duplicate_contract_keys[:20]
        ],
        "skipped_before_range_count": skipped_before_range_count,
        "skipped_after_range_count": skipped_after_range_count,
        "output_row_count": len(output_rows),
        "symbol_count": len({row["symbol"] for row in output_rows}),
        "symbol_date_count": len(output_rows),
        "minimum_quote_date": min((row["quote_date"] for row in output_rows), default=None),
        "maximum_quote_date": max((row["quote_date"] for row in output_rows), default=None),
        "decision_date_row_count": len(exact_decision_rows),
        "decision_date_symbol_count": len({row["symbol"] for row in exact_decision_rows}),
        "requires_manual_approval": True,
        "order_intent": None,
    }

    return SymbolDateMetricBuildResult(summary=summary, rows=output_rows)


def build_symbol_date_execution_metrics_from_jsonl(
    *,
    contract_features_path: Path,
    output_dir: Path,
    mode: str = HISTORICAL_REPLAY_MODE,
    decision_date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    decision_contract_rows_path: Path | None = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)

    rows_path = output_dir / "signalforge_options_execution_symbol_date_metrics.jsonl"
    summary_path = output_dir / "signalforge_options_execution_symbol_date_metrics_summary.json"

    exact_date = str(decision_date)[:10] if decision_date else None

    def source_rows() -> Iterator[dict[str, Any]]:
        decision_handle = None
        try:
            if decision_contract_rows_path is not None:
                decision_contract_rows_path.parent.mkdir(parents=True, exist_ok=True)
                decision_handle = decision_contract_rows_path.open(
                    "w",
                    encoding="utf-8",
                    newline="\n",
                )

            for row in read_jsonl(contract_features_path):
                row_date = _normalize_date(row)
                if decision_handle is not None and exact_date and row_date == exact_date:
                    decision_handle.write(json.dumps(row, sort_keys=True) + "\n")
                yield row
        finally:
            if decision_handle is not None:
                decision_handle.close()

    result = build_symbol_date_execution_metrics(
        source_rows(),
        mode=mode,
        decision_date=decision_date,
        start_date=start_date,
        end_date=end_date,
    )

    with rows_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in result.rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")

    summary = dict(result.summary)
    summary["contract_features_path"] = str(contract_features_path)
    summary["paths"] = {
        "rows_path": str(rows_path),
        "summary_path": str(summary_path),
        "decision_contract_rows_path": (
            str(decision_contract_rows_path)
            if decision_contract_rows_path is not None
            else None
        ),
    }

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary
