from __future__ import annotations

import copy
import json
from pathlib import Path

from signalforge.engines.execution.translation_rulebook import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_execution_translation_rulebook,
    build_portfolio_execution_translation_rulebook,
    read_json,
)
from signalforge.runtime.execution.readiness_contract import (
    validate_runtime_execution_readiness_contract,
)


OUTPUT_ROOT = Path("artifacts/execution_translation_mode_audit")
BASE_MAP_PATH = Path("config/options_execution/base_strategy_execution_map_v1.json")


def legs() -> list[dict]:
    return [
        {
            "role": "long_call_debit_leg",
            "action": "BUY",
            "quantity": 1,
            "option_symbol": "SPY_C_500",
            "option_right": "call",
            "expiration": "2026-08-21",
            "dte": 39,
            "strike": 500.0,
            "bid": 9.8,
            "ask": 10.2,
            "mid_price": 10.0,
            "delta": 0.58,
            "open_interest": 1000,
            "volume": 250,
            "spread_pct": 0.04,
        },
        {
            "role": "short_call_debit_leg",
            "action": "SELL",
            "quantity": 1,
            "option_symbol": "SPY_C_505",
            "option_right": "call",
            "expiration": "2026-08-21",
            "dte": 39,
            "strike": 505.0,
            "bid": 7.2,
            "ask": 7.6,
            "mid_price": 7.4,
            "delta": 0.36,
            "open_interest": 900,
            "volume": 200,
            "spread_pct": 0.055,
        },
    ]


def sized_row() -> dict:
    return {
        "position_sizing_id": "audit_position_1",
        "decision_mode": CURRENT_DECISION_MODE,
        "sizing_scope": "risk_budget_only",
        "sizing_state": "sized",
        "decision_date": "2026-07-13",
        "symbol": "SPY",
        "selected_strategy": "bull_call_debit_spread",
        "target_max_loss_dollars": 1000.0,
        "current_account_equity": 100000.0,
        "selected_legs": legs(),
        "entry_net_mid_debit": 2.6,
        "realized_return": None,
        "realized_pnl_dollars": None,
    }


def rule(state: str = "allowed") -> dict:
    return {
        "underlying_symbol": "SPY",
        "quote_date": "2026-07-13",
        "strategy_name": "bull_call_debit_spread",
        "final_execution_state": state,
        "can_backtest_new_entry": state in {"allowed", "conditional"},
        "requires_manual_review": state == "manual_review",
        "fill_price_mode": "mid_limit_with_slippage_guard",
        "max_allowed_relative_spread": 0.10,
        "blockers": [],
        "warnings": [],
    }


def summary(mode: str, state: str) -> dict:
    return {"is_ready": True, "decision_mode": mode, "decision_state": state}


def main() -> int:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    base_map = read_json(BASE_MAP_PATH)
    static = build_execution_translation_rulebook(base_map)

    current = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[sized_row()],
        position_sizing_summary=summary(
            CURRENT_DECISION_MODE, "current_position_sizing_ready"
        ),
        resolved_execution_rule_rows=[rule()],
        base_strategy_map=base_map,
        output_dir=OUTPUT_ROOT / "current",
        mode=CURRENT_DECISION_MODE,
    )

    no_trade = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[],
        position_sizing_summary=summary(CURRENT_DECISION_MODE, "valid_no_trade"),
        resolved_execution_rule_rows=[],
        base_strategy_map=base_map,
        output_dir=OUTPUT_ROOT / "no_trade",
        mode=CURRENT_DECISION_MODE,
    )

    historical_row = sized_row()
    historical_row["decision_mode"] = HISTORICAL_REPLAY_MODE
    historical_row["contract_quantity"] = 2
    historical_row["realized_return"] = -1.0
    historical_row["realized_pnl_dollars"] = -520.0

    historical_a = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[historical_row],
        position_sizing_summary=summary(
            HISTORICAL_REPLAY_MODE, "historical_position_sizing_ready"
        ),
        resolved_execution_rule_rows=[rule()],
        base_strategy_map=base_map,
        output_dir=OUTPUT_ROOT / "historical_a",
        mode=HISTORICAL_REPLAY_MODE,
    )

    changed = copy.deepcopy(historical_row)
    changed["realized_return"] = 10.0
    changed["realized_pnl_dollars"] = 999999.0
    historical_b = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[changed],
        position_sizing_summary=summary(
            HISTORICAL_REPLAY_MODE, "historical_position_sizing_ready"
        ),
        resolved_execution_rule_rows=[rule()],
        base_strategy_map=base_map,
        output_dir=OUTPUT_ROOT / "historical_b",
        mode=HISTORICAL_REPLAY_MODE,
    )

    leakage_row = sized_row()
    leakage_row["realized_return"] = 1.0
    leakage = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[leakage_row],
        position_sizing_summary=summary(
            CURRENT_DECISION_MODE, "current_position_sizing_ready"
        ),
        resolved_execution_rule_rows=[rule()],
        base_strategy_map=base_map,
        output_dir=OUTPUT_ROOT / "leakage",
        mode=CURRENT_DECISION_MODE,
    )

    missing_rule = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[sized_row()],
        position_sizing_summary=summary(
            CURRENT_DECISION_MODE, "current_position_sizing_ready"
        ),
        resolved_execution_rule_rows=[],
        base_strategy_map=base_map,
        output_dir=OUTPUT_ROOT / "missing_rule",
        mode=CURRENT_DECISION_MODE,
    )

    runtime = validate_runtime_execution_readiness_contract()

    checks = {
        "static_rulebook_is_ready": static["is_ready"] is True,
        "all_strategy_close_rules_mapped": (
            static["strategy_count"] == static["close_rule_mapped_strategy_count"] == 10
        ),
        "all_strategy_defense_rules_mapped": (
            static["strategy_count"] == static["defense_rule_mapped_strategy_count"] == 10
        ),
        "current_unresolved_sized_trade_ready": (
            current.summary["is_ready"] is True
            and current.summary["decision_state"] == "current_execution_translation_ready"
        ),
        "current_contract_quantity_calculated": (
            current.rows[0]["contract_quantity"] == 3
            and current.rows[0]["contract_quantity_state"]
            == "calculated_from_forward_risk_budget"
        ),
        "current_no_trade_is_valid": (
            no_trade.summary["is_ready"] is True
            and no_trade.summary["decision_state"] == "valid_no_trade"
        ),
        "historical_translation_is_outcome_independent": (
            historical_a.rows == historical_b.rows
            and historical_a.summary["outcome_fields_used_for_translation"] == []
        ),
        "current_outcome_leakage_is_blocked": (
            leakage.summary["is_ready"] is False
            and any(
                item.startswith("current_mode_realized_outcome_present")
                for item in leakage.summary["blockers"]
            )
        ),
        "missing_resolved_rule_is_blocked": (
            missing_rule.summary["is_ready"] is False
            and "missing_resolved_execution_rule" in missing_rule.summary["blockers"]
        ),
        "paper_supported_live_blocked": (
            static["paper_trade_supported"] is True
            and static["live_trade_supported"] is False
            and runtime["is_ready_for_paper"] is True
            and runtime["is_ready_for_live"] is False
        ),
        "manual_approval_remains_required": (
            current.rows[0]["requires_manual_approval"] is True
            and current.rows[0]["order_submission_allowed"] is False
        ),
    }

    blockers = sorted(name for name, passed in checks.items() if not passed)
    report = {
        "adapter_type": "execution_translation_mode_auditor",
        "artifact_type": "signalforge_execution_translation_mode_audit",
        "contract": "execution_translation_historical_current_mode_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "static_rulebook_strategy_count": static["strategy_count"],
        "current_decision_state": current.summary["decision_state"],
        "current_contract_quantity": current.rows[0]["contract_quantity"],
        "historical_decision_state": historical_a.summary["decision_state"],
        "runtime_paper_ready": runtime["is_ready_for_paper"],
        "runtime_live_ready": runtime["is_ready_for_live"],
        "output_root": str(OUTPUT_ROOT),
    }

    report_path = OUTPUT_ROOT / "signalforge_execution_translation_mode_audit.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
