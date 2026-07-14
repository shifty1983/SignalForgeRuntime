import json
from pathlib import Path

from signalforge.engines.execution.translation_rulebook import (
    build_portfolio_execution_translation_rulebook,
)
from signalforge.engines.portfolio_construction.account_state import (
    build_account_state_contract,
)
from signalforge.engines.portfolio_construction.position_sizing import (
    build_portfolio_position_sizing_replay,
)
from signalforge.engines.portfolio_construction.selected_trade_sequence import (
    build_portfolio_selected_trade_sequence,
)
from signalforge.engines.strategy_selection.grouped_ranked_selection import (
    build_grouped_ranked_strategy_selection,
)


def test_valid_no_trade_survives_current_core_chain(tmp_path: Path):
    selection_rows, selection_summary = build_grouped_ranked_strategy_selection(
        expectancy_rows=[],
        decision_groups=[
            {
                "decision_date": "2026-07-10",
                "symbol": "SPY",
                "decision_row_id": "2026-07-10_SPY",
            }
        ],
    )

    sequence = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=selection_rows,
        strategy_selection_summary=selection_summary,
        output_dir=tmp_path / "sequence",
        mode="current_decision",
    )

    account = build_account_state_contract(
        payload={
            "account_state_id": "paper_20260710",
            "as_of_utc": "2026-07-10T21:00:00Z",
            "source": {
                "source_type": "manual_paper",
                "account_id": "paper",
            },
            "currency": "USD",
            "account_metrics": {
                "net_liquidation_value": 100000.0,
                "buying_power": 100000.0,
                "available_funds": 100000.0,
            },
            "open_positions": [],
            "pending_orders": [],
        },
        output_dir=tmp_path / "account",
    )

    sizing = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=sequence.rows,
        selected_trade_sequence_summary=sequence.summary,
        output_dir=tmp_path / "sizing",
        mode="current_decision",
        account_state=account.account_state,
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
        max_portfolio_heat_pct=0.10,
        max_new_positions=10,
    )

    repository_root = Path(__file__).resolve().parents[1]
    base_map_path = (
        repository_root
        / "config"
        / "options_execution"
        / "base_strategy_execution_map_v1.json"
    )
    base_map = json.loads(base_map_path.read_text(encoding="utf-8-sig"))

    translation = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=sizing.rows,
        position_sizing_summary=sizing.summary,
        resolved_execution_rule_rows=[],
        base_strategy_map=base_map,
        output_dir=tmp_path / "translation",
        mode="current_decision",
    )

    assert sequence.summary["decision_state"] == "valid_no_trade"
    assert sizing.summary["decision_state"] == "valid_no_trade"
    assert translation.summary["decision_state"] == "valid_no_trade"
    assert translation.summary["is_ready"] is True
    assert translation.summary["live_trade_supported"] is False
    assert translation.summary["requires_manual_approval"] is True


def test_selected_candidate_survives_current_sequence_sizing_translation(tmp_path: Path):
    candidate = {
        "decision_date": "2026-07-10",
        "date": "2026-07-10",
        "symbol": "SPY",
        "decision_row_id": "2026-07-10_SPY",
        "strategy": "long_call",
        "strategy_instance": "long_call_30d",
        "strategy_family": "directional_long_premium",
        "strategy_structure": "single_leg",
        "holding_period_days": 30,
        "leg_selection_state": "selected",
        "strategy_candidate_state": "available",
        "expectancy_state": "positive_expectancy_candidate",
        "expectancy_average_return": 0.10,
        "expectancy_median_return": 0.08,
        "expectancy_win_rate": 0.60,
        "expectancy_sample_count": 50,
        "expectancy_scope": "symbol_strategy_regime_asset_option",
        "training_window_end": "2026-07-09",
        "uses_current_row_outcome": False,
        "uses_future_rows": False,
        "data_state": "complete",
        "selected_legs": [
            {
                "role": "long_call",
                "action": "BUY",
                "option_symbol": "SPY260821C00100000",
                "right": "call",
                "expiration": "2026-08-21",
                "dte": 42,
                "strike": 100.0,
                "bid": 4.90,
                "ask": 5.00,
                "mid_price": 4.95,
                "delta": 0.55,
                "open_interest": 200,
                "volume": 30,
                "spread_pct": 0.02,
            }
        ],
        "net_mid_debit": 4.95,
    }

    selection_rows, selection_summary = build_grouped_ranked_strategy_selection(
        expectancy_rows=[candidate],
        decision_groups=[candidate],
    )
    sequence = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=selection_rows,
        strategy_selection_summary=selection_summary,
        output_dir=tmp_path / "selected_sequence",
        mode="current_decision",
    )
    account = build_account_state_contract(
        payload={
            "account_state_id": "paper_20260710_selected",
            "as_of_utc": "2026-07-10T21:00:00Z",
            "source": {
                "source_type": "manual_paper",
                "account_id": "paper",
            },
            "currency": "USD",
            "account_metrics": {
                "net_liquidation_value": 100000.0,
                "buying_power": 100000.0,
                "available_funds": 100000.0,
            },
            "open_positions": [],
            "pending_orders": [],
        },
        output_dir=tmp_path / "selected_account",
    )
    sizing = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=sequence.rows,
        selected_trade_sequence_summary=sequence.summary,
        output_dir=tmp_path / "selected_sizing",
        mode="current_decision",
        account_state=account.account_state,
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
        max_portfolio_heat_pct=0.10,
        max_new_positions=10,
    )

    repository_root = Path(__file__).resolve().parents[1]
    base_map = json.loads(
        (
            repository_root
            / "config"
            / "options_execution"
            / "base_strategy_execution_map_v1.json"
        ).read_text(encoding="utf-8-sig")
    )
    translation = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=sizing.rows,
        position_sizing_summary=sizing.summary,
        resolved_execution_rule_rows=[
            {
                "underlying_symbol": "SPY",
                "quote_date": "2026-07-10",
                "strategy_name": "long_call",
                "final_execution_state": "allowed",
                "blockers": [],
                "warnings": [],
                "max_allowed_relative_spread": 0.10,
            }
        ],
        base_strategy_map=base_map,
        output_dir=tmp_path / "selected_translation",
        mode="current_decision",
    )

    assert selection_summary["selected_row_count"] == 1
    assert sequence.summary["decision_state"] == "current_selected_trade_sequence_ready"
    assert sizing.summary["decision_state"] == "current_position_sizing_ready"
    assert translation.summary["decision_state"] == "current_execution_translation_ready"
    assert translation.rows[0]["translation_state"] == "current_execution_translation_ready"
    assert translation.rows[0]["contract_quantity"] == 2
    assert translation.rows[0]["live_trade_supported"] is False
    assert translation.rows[0]["requires_manual_approval"] is True
