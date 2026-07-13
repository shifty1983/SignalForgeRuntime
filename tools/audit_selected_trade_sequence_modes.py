from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from signalforge.engines.portfolio_construction.selected_trade_sequence import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_portfolio_selected_trade_sequence,
)


OUTPUT_ROOT = Path("artifacts/selected_trade_sequence_mode_audit")


def _ready_summary() -> dict[str, Any]:
    return {
        "artifact_type": "signalforge_historical_strategy_selection_rows",
        "is_ready": True,
        "blocker_count": 0,
        "blockers": [],
    }


def _historical_row() -> dict[str, Any]:
    return {
        "decision_date": "2026-06-10",
        "symbol": "SPY",
        "selection_state": "selected",
        "selected_strategy": "bull_call_debit_spread",
        "selected_strategy_adjusted_return": 0.12,
        "selected_training_window_end": "2026-06-09",
        "data_state": "complete",
        "outcome_state": "complete",
        "is_selected_trade": True,
        "is_portfolio_reconstructable": True,
        "selection_uses_realized_outcome": False,
        "selection_uses_current_row_outcome": False,
        "selection_uses_future_rows": False,
    }


def _current_row(strategy: str = "bull_call_debit_spread") -> dict[str, Any]:
    return {
        "decision_date": "2026-06-10",
        "symbol": "SPY",
        "selection_state": "selected",
        "selected_strategy": strategy,
        "selected_training_window_end": "2026-06-09",
        "selected_data_state": "partial_contract_outcome_missing",
        "selected_outcome_state": "outcome_pending",
        "selection_uses_realized_outcome": False,
        "selection_uses_current_row_outcome": False,
        "selection_uses_future_rows": False,
        "source_candidate": {
            "data_state": "partial_contract_outcome_missing",
            "training_window_end": "2026-06-09",
            "uses_current_row_outcome": False,
            "uses_future_rows": False,
        },
    }


def main() -> int:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    historical_default = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[_historical_row()],
        strategy_selection_summary=_ready_summary(),
        output_dir=OUTPUT_ROOT / "historical_default",
    )
    historical_explicit = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[_historical_row()],
        strategy_selection_summary=_ready_summary(),
        output_dir=OUTPUT_ROOT / "historical_explicit",
        mode=HISTORICAL_REPLAY_MODE,
    )

    current_selected = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[_current_row()],
        strategy_selection_summary=_ready_summary(),
        output_dir=OUTPUT_ROOT / "current_selected",
        mode=CURRENT_DECISION_MODE,
    )

    current_no_trade = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[
            {
                "decision_date": "2026-06-10",
                "symbol": "SPY",
                "selection_state": "no_trade",
                "selected_strategy": None,
            }
        ],
        strategy_selection_summary={
            "is_ready": False,
            "blocker_count": 1,
            "blockers": ["no_selected_strategy_rows"],
        },
        output_dir=OUTPUT_ROOT / "current_no_trade",
        mode=CURRENT_DECISION_MODE,
    )

    duplicate_symbol_date = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[
            _current_row("bull_call_debit_spread"),
            _current_row("put_credit_spread"),
        ],
        strategy_selection_summary=_ready_summary(),
        output_dir=OUTPUT_ROOT / "duplicate_symbol_date",
        mode=CURRENT_DECISION_MODE,
    )

    checks = {
        "historical_default_matches_explicit": (
            historical_default.rows == historical_explicit.rows
        ),
        "historical_realized_return_required": (
            historical_default.summary.get("realized_return_required") is True
        ),
        "current_unresolved_selected_trade_ready": (
            current_selected.summary.get("is_ready") is True
            and current_selected.summary.get("decision_state")
            == "current_selected_trade_sequence_ready"
            and current_selected.rows[0].get("realized_return") is None
        ),
        "current_no_trade_is_valid": (
            current_no_trade.summary.get("is_ready") is True
            and current_no_trade.summary.get("decision_state") == "valid_no_trade"
        ),
        "one_strategy_per_symbol_date_enforced": (
            duplicate_symbol_date.summary.get("is_ready") is False
            and "duplicate_symbol_date_trade_keys"
            in duplicate_symbol_date.summary.get("blockers", [])
        ),
    }

    blockers = [name for name, passed in checks.items() if not passed]
    summary = {
        "adapter_type": "selected_trade_sequence_mode_auditor",
        "artifact_type": "signalforge_selected_trade_sequence_mode_audit",
        "contract": "selected_trade_sequence_historical_current_mode_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "historical_mode_state": historical_default.summary.get("decision_state"),
        "current_selected_mode_state": current_selected.summary.get("decision_state"),
        "current_no_trade_mode_state": current_no_trade.summary.get("decision_state"),
        "duplicate_guard_blockers": duplicate_symbol_date.summary.get("blockers", []),
        "output_root": str(OUTPUT_ROOT),
    }

    output_path = OUTPUT_ROOT / "signalforge_selected_trade_sequence_mode_audit.json"
    output_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
