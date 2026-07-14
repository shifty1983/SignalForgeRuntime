from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from signalforge.options_execution.current_execution_context import (
    build_current_execution_context,
)
from signalforge.options_execution.symbol_date_execution_metrics import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_symbol_date_execution_metrics,
)


def business_dates(end_date: str, count: int) -> list[str]:
    cursor = date.fromisoformat(end_date)
    values: list[str] = []
    while len(values) < count:
        if cursor.weekday() < 5:
            values.append(cursor.isoformat())
        cursor -= timedelta(days=1)
    return sorted(values)


def contract_rows(end_date: str = "2026-07-10") -> list[dict]:
    rows: list[dict] = []
    for quote_date in business_dates(end_date, 65):
        quote_day = date.fromisoformat(quote_date)
        for symbol in ("SPY", "QQQ"):
            for dte in (30, 75):
                expiration = (quote_day + timedelta(days=dte)).isoformat()
                legs = [
                    ("call", 90.0, 0.75),
                    ("call", 95.0, 0.60),
                    ("call", 100.0, 0.50),
                    ("call", 105.0, 0.30),
                    ("call", 110.0, 0.15),
                    ("put", 90.0, -0.15),
                    ("put", 95.0, -0.30),
                    ("put", 100.0, -0.50),
                    ("put", 105.0, -0.60),
                    ("put", 110.0, -0.75),
                ]
                for right, strike, delta in legs:
                    mid = 2.0 + abs(strike - 100.0) * 0.02
                    rows.append(
                        {
                            "underlying_symbol": symbol,
                            "quote_date": quote_date,
                            "option_symbol": f"{symbol}-{quote_date}-{expiration}-{right}-{strike}",
                            "right": right,
                            "strike": strike,
                            "expiration": expiration,
                            "dte": dte,
                            "underlying_price": 100.0,
                            "bid": mid - 0.05,
                            "ask": mid + 0.05,
                            "mid_price": mid,
                            "spread": 0.10,
                            "spread_pct": 0.10 / mid,
                            "delta": delta,
                            "abs_delta": abs(delta),
                            "gamma": 0.01,
                            "theta": -0.02,
                            "vega": 0.10,
                            "implied_volatility": 0.25,
                            "open_interest": 500,
                            "volume": 50,
                            "quote_complete": True,
                            "greeks_complete": True,
                            "open_interest_available": True,
                            "volume_available": True,
                            "liquidity_tier": "B",
                            "realized_pnl": 99999,
                        }
                    )
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )


def write_base_map(path: Path) -> None:
    strategies = [
        "long_call",
        "long_put",
        "bull_call_debit_spread",
        "bear_put_debit_spread",
        "put_credit_spread",
        "call_credit_spread",
        "iron_condor",
        "iron_butterfly",
        "calendar_spread",
        "diagonal_spread",
    ]
    path.write_text(
        json.dumps({"strategies": [{"strategy_name": value} for value in strategies]}),
        encoding="utf-8",
    )


def test_symbol_date_metrics_current_exact_date_and_outcome_invariance() -> None:
    rows = contract_rows()
    historical = build_symbol_date_execution_metrics(
        rows,
        mode=HISTORICAL_REPLAY_MODE,
    )
    current = build_symbol_date_execution_metrics(
        rows,
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-10",
        start_date="2026-01-01",
        end_date="2026-07-10",
    )
    mutated = [dict(row, realized_pnl=-123, realized_return=25) for row in rows]
    current_mutated = build_symbol_date_execution_metrics(
        mutated,
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-10",
        start_date="2026-01-01",
        end_date="2026-07-10",
    )

    hist_index = {
        (row["symbol"], row["quote_date"]): row
        for row in historical.rows
    }
    current_exact = [row for row in current.rows if row["quote_date"] == "2026-07-10"]

    assert current.summary["is_ready"] is True
    assert len(current_exact) == 2
    assert current.rows == current_mutated.rows
    for row in current_exact:
        historical_row = hist_index[(row["symbol"], row["quote_date"])]
        assert row["row_count"] == historical_row["row_count"]
        assert row["median_relative_spread"] == historical_row["median_relative_spread"]
        assert row["liquidity_tier"] == historical_row["liquidity_tier"]

    missing = build_symbol_date_execution_metrics(
        rows,
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-13",
        start_date="2026-01-01",
        end_date="2026-07-13",
    )
    assert missing.summary["is_ready"] is False
    assert "no_option_contract_rows_for_decision_date" in missing.summary["blockers"]


def test_current_execution_context_builds_exact_date_rules(tmp_path: Path) -> None:
    rows = contract_rows()
    source_path = tmp_path / "contract_features.jsonl"
    base_map_path = tmp_path / "base_map.json"
    write_jsonl(source_path, rows)
    write_base_map(base_map_path)

    result = build_current_execution_context(
        contract_features_path=source_path,
        base_strategy_map_path=base_map_path,
        decision_date="2026-07-10",
        output_dir=tmp_path / "execution_context",
        lookback_calendar_days=180,
        rolling_window=60,
    ).summary

    assert result["is_ready"] is True
    assert result["decision_state"] == "current_execution_context_ready"
    assert result["decision_date_symbol_count"] == 2
    assert result["resolved_execution_report"]["row_count"] == 20
    assert result["resolved_execution_report"]["decision_date_only"] is True
    assert result["requires_manual_approval"] is True
    assert result["paper_execution_supported"] is True
    assert result["live_execution_supported"] is False
    assert result["order_intent"] is None


def test_current_execution_context_ignores_future_contract_rows(tmp_path: Path) -> None:
    rows = contract_rows()
    source_a = tmp_path / "a.jsonl"
    source_b = tmp_path / "b.jsonl"
    base_map_path = tmp_path / "base_map.json"
    write_base_map(base_map_path)
    write_jsonl(source_a, rows)

    future_rows = []
    for row in rows[-40:]:
        item = dict(row)
        item["quote_date"] = "2026-07-13"
        item["option_symbol"] = "FUTURE-" + item["option_symbol"]
        item["spread_pct"] = 9.0
        future_rows.append(item)
    write_jsonl(source_b, rows + future_rows)

    result_a = build_current_execution_context(
        contract_features_path=source_a,
        base_strategy_map_path=base_map_path,
        decision_date="2026-07-10",
        output_dir=tmp_path / "context_a",
        lookback_calendar_days=180,
        rolling_window=60,
    ).summary
    result_b = build_current_execution_context(
        contract_features_path=source_b,
        base_strategy_map_path=base_map_path,
        decision_date="2026-07-10",
        output_dir=tmp_path / "context_b",
        lookback_calendar_days=180,
        rolling_window=60,
    ).summary

    assert result_a["is_ready"] is True
    assert result_b["is_ready"] is True
    assert (
        result_a["resolved_execution_report"]["final_execution_state_counts"]
        == result_b["resolved_execution_report"]["final_execution_state_counts"]
    )
