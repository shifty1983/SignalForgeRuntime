from __future__ import annotations

import json
from pathlib import Path
import tempfile

from signalforge.engines.portfolio_construction.position_sizing import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_portfolio_position_sizing_replay,
)


OUTPUT_ROOT = Path("artifacts/position_sizing_mode_audit")
OUTPUT_PATH = OUTPUT_ROOT / "signalforge_position_sizing_mode_audit.json"


def historical_row(realized_return: float | None = 0.25) -> dict:
    return {
        "portfolio_usable": True,
        "realized_return": realized_return,
        "sequence_id": "portfolio_selected_trade_00000001",
        "sequence_index": 1,
        "trade_key": "2026-06-10|SPY|bull_call_debit_spread",
        "decision_date": "2026-06-10",
        "selected_outcome_availability_date": "2026-07-10",
        "symbol": "SPY",
        "selected_strategy": "bull_call_debit_spread",
        "original_index": 0,
        "source_fields": {},
        "source_row": {
            "selection_state": "selected",
            "selected_expectancy_score": 0.2,
            "selected_expectancy_sample_count": 50,
        },
    }


def current_row(symbol: str = "SPY", sequence_index: int = 1) -> dict:
    return {
        "decision_mode": CURRENT_DECISION_MODE,
        "portfolio_usable": True,
        "portfolio_skip_reasons": [],
        "realized_return": None,
        "sequence_id": f"portfolio_selected_trade_{sequence_index:08d}",
        "sequence_index": sequence_index,
        "trade_key": f"2026-07-13|{symbol}|bull_call_debit_spread",
        "decision_date": "2026-07-13",
        "symbol": symbol,
        "selected_strategy": "bull_call_debit_spread",
        "original_index": sequence_index - 1,
        "source_fields": {},
        "source_row": {
            "selection_state": "selected",
            "selection_uses_future_rows": False,
            "selection_uses_current_row_outcome": False,
            "selection_uses_realized_outcome": False,
        },
    }


def current_summary(state: str = "current_selected_trade_sequence_ready") -> dict:
    return {
        "is_ready": True,
        "decision_mode": CURRENT_DECISION_MODE,
        "decision_state": state,
    }


def current_kwargs() -> dict:
    return {
        "mode": CURRENT_DECISION_MODE,
        "current_account_equity": 100000.0,
        "risk_per_trade_pct": 0.01,
        "max_trade_risk_dollars": 1000.0,
        "max_portfolio_heat_pct": 0.10,
        "existing_open_risk_dollars": 0.0,
        "max_new_positions": 10,
        "existing_open_symbols": [],
        "pending_order_symbols": [],
    }


def main() -> int:
    checks: dict[str, bool] = {}
    blockers: list[str] = []

    with tempfile.TemporaryDirectory() as temporary_directory:
        root = Path(temporary_directory)

        historical_default = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[historical_row()],
            selected_trade_sequence_summary={"is_ready": True},
            output_dir=root / "historical_same",
        )
        historical_explicit = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[historical_row()],
            selected_trade_sequence_summary={"is_ready": True},
            output_dir=root / "historical_same",
            mode=HISTORICAL_REPLAY_MODE,
        )
        checks["historical_default_matches_explicit"] = (
            historical_default.rows == historical_explicit.rows
            and historical_default.summary == historical_explicit.summary
        )

        historical_missing = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[historical_row(None)],
            selected_trade_sequence_summary={"is_ready": True},
            output_dir=root / "historical_missing",
            mode=HISTORICAL_REPLAY_MODE,
        )
        checks["historical_realized_return_required"] = (
            historical_missing.summary["is_ready"] is False
            and "missing_realized_return"
            in historical_missing.rows[0]["sizing_skip_reasons"]
        )

        current_selected = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[current_row()],
            selected_trade_sequence_summary=current_summary(),
            output_dir=root / "current_selected",
            **current_kwargs(),
        )
        checks["current_unresolved_selected_trade_ready"] = (
            current_selected.summary["is_ready"] is True
            and current_selected.summary["decision_state"]
            == "current_position_sizing_ready"
            and current_selected.rows[0]["realized_return"] is None
            and current_selected.rows[0]["position_risk_dollars"] == 1000.0
        )
        checks["contract_quantity_deferred_to_execution_translation"] = (
            current_selected.rows[0]["contract_quantity"] is None
            and current_selected.rows[0]["contract_quantity_state"]
            == "deferred_to_execution_translation"
        )

        no_trade_row = current_row()
        no_trade_row["portfolio_usable"] = False
        no_trade_row["portfolio_skip_reasons"] = ["no_trade"]
        no_trade_row["source_row"] = {
            "selection_state": "no_trade",
            "is_no_trade": True,
        }
        current_no_trade = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[no_trade_row],
            selected_trade_sequence_summary=current_summary("valid_no_trade"),
            output_dir=root / "current_no_trade",
            **current_kwargs(),
        )
        checks["current_no_trade_is_valid"] = (
            current_no_trade.summary["is_ready"] is True
            and current_no_trade.summary["decision_state"] == "valid_no_trade"
        )

        heat_kwargs = current_kwargs()
        heat_kwargs["max_portfolio_heat_pct"] = 0.015
        heat_result = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[
                current_row("SPY", 1),
                current_row("QQQ", 2),
            ],
            selected_trade_sequence_summary=current_summary(),
            output_dir=root / "heat",
            **heat_kwargs,
        )
        checks["portfolio_heat_is_enforced"] = (
            [row["position_risk_dollars"] for row in heat_result.rows]
            == [1000.0, 500.0]
            and heat_result.summary["capital_model"][
                "newly_allocated_risk_dollars"
            ]
            == 1500.0
        )

        account_state_missing = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[current_row()],
            selected_trade_sequence_summary=current_summary(),
            output_dir=root / "missing_account_state",
            mode=CURRENT_DECISION_MODE,
            current_account_equity=None,
            max_portfolio_heat_pct=None,
            existing_open_risk_dollars=None,
            max_new_positions=None,
            existing_open_symbols=None,
            pending_order_symbols=None,
        )
        checks["current_account_state_is_required"] = (
            account_state_missing.summary["is_ready"] is False
            and "invalid_or_missing_current_account_equity"
            in account_state_missing.summary["blockers"]
            and "existing_open_symbols_not_supplied"
            in account_state_missing.summary["blockers"]
        )

        leakage_row = current_row()
        leakage_row["source_row"]["selection_uses_realized_outcome"] = True
        leakage_result = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[leakage_row],
            selected_trade_sequence_summary=current_summary(),
            output_dir=root / "leakage",
            **current_kwargs(),
        )
        checks["current_selection_leakage_is_blocked"] = (
            leakage_result.summary["is_ready"] is False
            and "selection_leakage_flags_detected"
            in leakage_result.summary["blockers"]
        )

    for check_name, passed in checks.items():
        if not passed:
            blockers.append(f"check_failed:{check_name}")

    result = {
        "adapter_type": "position_sizing_mode_auditor",
        "artifact_type": "signalforge_position_sizing_mode_audit",
        "contract": "position_sizing_historical_current_mode_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "historical_mode_state": historical_default.summary.get("is_ready")
        and "historical_position_sizing_ready"
        or "blocked",
        "current_selected_mode_state": current_selected.summary.get("decision_state"),
        "current_no_trade_mode_state": current_no_trade.summary.get("decision_state"),
        "current_sizing_scope": current_selected.summary.get("sizing_scope"),
        "output_root": str(OUTPUT_ROOT),
    }

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
