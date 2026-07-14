from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from signalforge.options_execution.current_execution_context import (
    build_current_execution_context,
)
from signalforge.options_execution.symbol_date_execution_metrics import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_symbol_date_execution_metrics,
)


OUTPUT_ROOT = Path("artifacts/current_execution_context_audit")
DECISION_DATE = "2026-07-10"


def business_dates(end_date: str, count: int) -> list[str]:
    cursor = date.fromisoformat(end_date)
    values: list[str] = []
    while len(values) < count:
        if cursor.weekday() < 5:
            values.append(cursor.isoformat())
        cursor -= timedelta(days=1)
    return sorted(values)


def source_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for quote_date in business_dates(DECISION_DATE, 65):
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
                            "realized_pnl": 100000,
                            "realized_return": 10.0,
                        }
                    )
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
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
        json.dumps({"strategies": [{"strategy_name": item} for item in strategies]}),
        encoding="utf-8",
    )


def main() -> int:
    rows = source_rows()
    historical = build_symbol_date_execution_metrics(
        rows,
        mode=HISTORICAL_REPLAY_MODE,
    )
    current = build_symbol_date_execution_metrics(
        rows,
        mode=CURRENT_DECISION_MODE,
        decision_date=DECISION_DATE,
        start_date="2026-01-01",
        end_date=DECISION_DATE,
    )
    missing = build_symbol_date_execution_metrics(
        rows,
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-13",
        start_date="2026-01-01",
        end_date="2026-07-13",
    )

    mutated = [
        dict(row, realized_pnl=-999999, realized_return=-25, outcome_state="mutated")
        for row in rows
    ]
    current_mutated = build_symbol_date_execution_metrics(
        mutated,
        mode=CURRENT_DECISION_MODE,
        decision_date=DECISION_DATE,
        start_date="2026-01-01",
        end_date=DECISION_DATE,
    )

    historical_index = {
        (row["symbol"], row["quote_date"]): row
        for row in historical.rows
    }
    exact_rows = [row for row in current.rows if row["quote_date"] == DECISION_DATE]
    same_date_parity = all(
        row["row_count"] == historical_index[(row["symbol"], row["quote_date"])]["row_count"]
        and row["median_relative_spread"]
        == historical_index[(row["symbol"], row["quote_date"])]["median_relative_spread"]
        and row["liquidity_tier"]
        == historical_index[(row["symbol"], row["quote_date"])]["liquidity_tier"]
        for row in exact_rows
    )

    with TemporaryDirectory() as temporary_directory:
        root = Path(temporary_directory)
        source_path = root / "contract_features.jsonl"
        future_source_path = root / "contract_features_with_future.jsonl"
        base_map_path = root / "base_map.json"
        write_jsonl(source_path, rows)
        write_base_map(base_map_path)

        future_rows = []
        for row in rows[-40:]:
            item = dict(row)
            item["quote_date"] = "2026-07-13"
            item["option_symbol"] = "FUTURE-" + item["option_symbol"]
            item["spread_pct"] = 99.0
            future_rows.append(item)
        write_jsonl(future_source_path, rows + future_rows)

        context = build_current_execution_context(
            contract_features_path=source_path,
            base_strategy_map_path=base_map_path,
            decision_date=DECISION_DATE,
            output_dir=root / "context",
            lookback_calendar_days=180,
            rolling_window=60,
        ).summary
        future_context = build_current_execution_context(
            contract_features_path=future_source_path,
            base_strategy_map_path=base_map_path,
            decision_date=DECISION_DATE,
            output_dir=root / "future_context",
            lookback_calendar_days=180,
            rolling_window=60,
        ).summary

    resolved = context["resolved_execution_report"]
    checks = {
        "symbol_date_owner_exists_and_is_ready": current.summary["is_ready"] is True,
        "historical_current_same_date_metric_parity": same_date_parity,
        "current_exact_decision_date_required": (
            missing.summary["is_ready"] is False
            and "no_option_contract_rows_for_decision_date" in missing.summary["blockers"]
        ),
        "current_outcome_fields_are_ignored": current.rows == current_mutated.rows,
        "current_future_rows_are_ignored": (
            context["is_ready"] is True
            and future_context["is_ready"] is True
            and context["resolved_execution_report"]["final_execution_state_counts"]
            == future_context["resolved_execution_report"]["final_execution_state_counts"]
        ),
        "rolling_context_uses_sixty_observations": (
            context["stage_summaries"]["rolling_symbol_execution_metrics"]
            ["minimum_window_observation_count"] == 60
        ),
        "metric_overlay_v21_is_ready": (
            context["stage_summaries"]["metric_driven_execution_overlay_v21"]["is_ready"]
            is True
        ),
        "strategy_structure_availability_is_ready": (
            context["stage_summaries"]["strategy_structure_availability_v21"]["is_ready"]
            is True
        ),
        "resolved_rules_are_exact_decision_date": (
            resolved["decision_date_only"] is True
            and resolved["row_count"] == 20
            and resolved["strategy_count"] == 10
        ),
        "current_execution_context_is_ready": context["is_ready"] is True,
        "manual_approval_preserved": context["requires_manual_approval"] is True,
        "paper_supported_live_blocked": (
            context["paper_execution_supported"] is True
            and context["live_execution_supported"] is False
        ),
        "no_order_authorization": context["order_intent"] is None,
    }

    blockers = [name for name, passed in checks.items() if not passed]
    report = {
        "adapter_type": "current_execution_context_auditor",
        "artifact_type": "signalforge_current_execution_context_audit",
        "contract": "current_execution_context_owner_and_no_lookahead_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "decision_date": DECISION_DATE,
        "decision_date_symbol_count": context.get("decision_date_symbol_count"),
        "resolved_execution_rule_count": resolved.get("row_count"),
        "resolved_execution_state_counts": resolved.get("final_execution_state_counts"),
        "output_root": str(OUTPUT_ROOT),
    }

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUTPUT_ROOT / "signalforge_current_execution_context_audit.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
