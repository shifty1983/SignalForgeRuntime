from __future__ import annotations

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from signalforge.engines.portfolio_construction.account_state import (
    validate_account_state_payload,
    write_json,
)
from signalforge.engines.portfolio_construction.position_sizing import (
    CURRENT_DECISION_MODE,
    build_portfolio_position_sizing_replay,
)


OUTPUT_ROOT = Path("artifacts/account_state_contract_audit")


def payload() -> dict:
    return {
        "account_state_id": "paper_20260713",
        "as_of_utc": "2026-07-13T21:00:00Z",
        "source": {"source_type": "manual_paper", "account_id": "paper"},
        "currency": "USD",
        "account_metrics": {
            "net_liquidation_value": 100000.0,
            "buying_power": 80000.0,
            "available_funds": 7000.0,
        },
        "open_positions": [
            {
                "position_id": "open_1",
                "symbol": "IWM",
                "quantity": 1,
                "status": "open",
                "strategy": "iron_condor",
                "maximum_loss_dollars": 2000.0,
            }
        ],
        "pending_orders": [
            {
                "order_id": "pending_1",
                "symbol": "QQQ",
                "status": "working",
                "strategy": "bull_call_debit_spread",
                "reserved_max_loss_dollars": 1000.0,
            }
        ],
    }


def row(symbol: str = "SPY", decision_date: str = "2026-07-13") -> dict:
    return {
        "decision_mode": CURRENT_DECISION_MODE,
        "portfolio_usable": True,
        "portfolio_skip_reasons": [],
        "realized_return": None,
        "sequence_id": "portfolio_selected_trade_00000001",
        "sequence_index": 1,
        "trade_key": f"{decision_date}|{symbol}|bull_call_debit_spread",
        "decision_date": decision_date,
        "symbol": symbol,
        "selected_strategy": "bull_call_debit_spread",
        "original_index": 0,
        "source_fields": {},
        "source_row": {
            "selection_state": "selected",
            "selection_uses_future_rows": False,
            "selection_uses_current_row_outcome": False,
            "selection_uses_realized_outcome": False,
        },
    }


def summary() -> dict:
    return {
        "is_ready": True,
        "decision_mode": CURRENT_DECISION_MODE,
        "decision_state": "current_selected_trade_sequence_ready",
    }


def main() -> int:
    ready = validate_account_state_payload(payload())

    unknown_position = payload()
    unknown_position["open_positions"][0].pop("maximum_loss_dollars")
    unknown_position_result = validate_account_state_payload(unknown_position)

    unknown_order = payload()
    unknown_order["pending_orders"][0].pop("reserved_max_loss_dollars")
    unknown_order_result = validate_account_state_payload(unknown_order)

    stale = payload()
    stale["as_of_utc"] = "2026-07-12T21:00:00Z"

    with TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        sized = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[row()],
            selected_trade_sequence_summary=summary(),
            output_dir=root / "sized",
            mode=CURRENT_DECISION_MODE,
            account_state=payload(),
            risk_per_trade_pct=0.01,
            max_trade_risk_dollars=1000.0,
            max_portfolio_heat_pct=0.035,
            max_new_positions=5,
        )
        stale_result = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[row()],
            selected_trade_sequence_summary=summary(),
            output_dir=root / "stale",
            mode=CURRENT_DECISION_MODE,
            account_state=stale,
            risk_per_trade_pct=0.01,
            max_trade_risk_dollars=1000.0,
            max_portfolio_heat_pct=0.10,
            max_new_positions=5,
        )
        overlap = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[row(symbol="QQQ")],
            selected_trade_sequence_summary=summary(),
            output_dir=root / "overlap",
            mode=CURRENT_DECISION_MODE,
            account_state=payload(),
            risk_per_trade_pct=0.01,
            max_trade_risk_dollars=1000.0,
            max_portfolio_heat_pct=0.10,
            max_new_positions=5,
        )
        legacy = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=[row()],
            selected_trade_sequence_summary=summary(),
            output_dir=root / "legacy",
            mode=CURRENT_DECISION_MODE,
            current_account_equity=100000.0,
            risk_per_trade_pct=0.01,
            max_trade_risk_dollars=1000.0,
            max_portfolio_heat_pct=0.10,
            existing_open_risk_dollars=0.0,
            max_new_positions=5,
            existing_open_symbols=[],
            pending_order_symbols=[],
        )

    checks = {
        "valid_manual_account_state_ready": bool(ready.summary["is_ready"]),
        "unknown_open_position_risk_blocked": (
            not unknown_position_result.summary["is_ready"]
            and any(
                "unknown_or_invalid_maximum_loss_dollars" in item
                for item in unknown_position_result.summary["blockers"]
            )
        ),
        "unknown_pending_order_risk_blocked": (
            not unknown_order_result.summary["is_ready"]
            and any(
                "unknown_or_invalid_reserved_max_loss_dollars" in item
                for item in unknown_order_result.summary["blockers"]
            )
        ),
        "open_and_pending_symbols_derived": (
            ready.account_state["derived_risk_state"]["existing_open_symbols"]
            == ["IWM"]
            and ready.account_state["derived_risk_state"]["pending_order_symbols"]
            == ["QQQ"]
        ),
        "pending_order_risk_reserved_in_portfolio_heat": (
            sized.summary["is_ready"]
            and sized.summary["capital_model"][
                "total_committed_risk_before_new_allocations_dollars"
            ]
            == 3000.0
            and math.isclose(
                sized.rows[0]["position_risk_dollars"], 500.0, abs_tol=0.01
            )
        ),
        "account_state_predates_decision_blocked": (
            not stale_result.summary["is_ready"]
            and "account_state_predates_decision_date"
            in stale_result.summary["blockers"]
        ),
        "pending_symbol_overlap_blocked_from_new_allocation": (
            overlap.summary["is_ready"]
            and overlap.summary["decision_state"] == "valid_no_trade"
            and "pending_order_symbol" in overlap.rows[0]["sizing_skip_reasons"]
        ),
        "position_sizing_consumes_single_account_state_contract": (
            sized.summary["account_state"]["source"]
            == "validated_account_state_contract"
            and sized.summary["account_state"]["account_state_id"]
            == "paper_20260713"
        ),
        "legacy_scalar_path_backward_compatible": (
            legacy.summary["is_ready"]
            and "legacy_scalar_account_state_inputs_deprecated"
            in legacy.summary["warnings"]
        ),
        "account_state_never_authorizes_orders": (
            ready.account_state["trade_authorization"]
            == "not_authorized_by_account_state"
        ),
    }

    blockers = [name for name, passed in checks.items() if not passed]
    report = {
        "adapter_type": "account_state_contract_auditor",
        "artifact_type": "signalforge_account_state_contract_audit",
        "contract": "account_open_position_state_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "validated_contract_state": (
            "account_state_ready" if ready.summary["is_ready"] else "blocked"
        ),
        "existing_open_risk_dollars": ready.summary[
            "existing_open_risk_dollars"
        ],
        "pending_order_reserved_risk_dollars": ready.summary[
            "pending_order_reserved_risk_dollars"
        ],
        "total_committed_risk_dollars": ready.summary[
            "total_committed_risk_dollars"
        ],
        "position_sizing_contract_source": sized.summary["account_state"]["source"],
        "output_root": str(OUTPUT_ROOT),
    }

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    write_json(OUTPUT_ROOT / "signalforge_account_state_contract_audit.json", report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
