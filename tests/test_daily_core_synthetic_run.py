from datetime import date, timedelta
import json
from pathlib import Path

from signalforge.workflows.daily_core_decision import (
    daily_core_status,
    run_daily_core_decision,
)


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _contract_rows():
    rows = []
    for day_index in range(5):
        quote_date = (date(2026, 7, 6) + timedelta(days=day_index)).isoformat()
        for expiration, base_dte in (
            ("2026-08-21", 42),
            ("2026-09-18", 70),
        ):
            for right in ("call", "put"):
                for strike_index, strike in enumerate((90, 95, 100, 105, 110)):
                    abs_delta = 0.15 + 0.17 * strike_index
                    delta = abs_delta if right == "call" else -abs_delta
                    bid = 1.0 + 0.1 * strike_index
                    ask = bid + 0.05
                    mid = (bid + ask) / 2.0
                    rows.append(
                        {
                            "underlying_symbol": "SPY",
                            "quote_date": quote_date,
                            "option_symbol": (
                                f"SPY_{quote_date}_{expiration}_{right}_{strike}"
                            ),
                            "right": right,
                            "strike": strike,
                            "expiration": expiration,
                            "dte": base_dte - day_index,
                            "delta": delta,
                            "abs_delta": abs(delta),
                            "bid": bid,
                            "ask": ask,
                            "mid_price": mid,
                            "spread": ask - bid,
                            "spread_pct": (ask - bid) / mid,
                            "open_interest": 100,
                            "volume": 50,
                            "implied_volatility": 0.22,
                            "quote_complete": 1,
                            "greeks_complete": 1,
                            "open_interest_available": 1,
                            "volume_available": 1,
                            "liquidity_tier": "A",
                            "underlying_price": 100.0,
                        }
                    )
    return rows


def test_synthetic_daily_core_run_closes_valid_no_trade(tmp_path: Path):
    repository_root = Path(__file__).resolve().parents[1]

    universe_path = tmp_path / "config" / "universes.yaml"
    universe_path.parent.mkdir(parents=True, exist_ok=True)
    universe_path.write_text(
        "ingestion_universes:\n"
        "  - etf_core\n"
        "universes:\n"
        "  etf_core:\n"
        "    symbols:\n"
        "      - SPY\n",
        encoding="utf-8",
    )

    contracts_path = tmp_path / "contracts.jsonl"
    contracts_path.write_text(
        "\n".join(json.dumps(row, sort_keys=True) for row in _contract_rows())
        + "\n",
        encoding="utf-8",
    )

    regime_path = tmp_path / "regime.json"
    _write_json(
        regime_path,
        {
            "artifact_type": "synthetic_current_regime",
            "status": "ready",
            "is_ready": True,
            "date_map_items": [
                {
                    "date": "2026-07-10",
                    "macro_regime": "goldilocks",
                    "policy_regime_label": "goldilocks",
                    "risk_environment": "risk_on",
                    "volatility_regime": "normal_volatility",
                }
            ],
        },
    )

    asset_path = tmp_path / "asset.json"
    _write_json(
        asset_path,
        {
            "artifact_type": "synthetic_current_asset_behavior",
            "status": "ready",
            "is_ready": True,
            "as_of_date": "2026-07-10",
            "asset_behavior_items": [
                {
                    "symbol": "SPY",
                    "date": "2026-07-10",
                    "status": "ready",
                    "behavior_state": "bullish_trend",
                    "trend_behavior": "uptrend",
                    "trend_quality": "strong",
                    "relative_strength_state": "strong",
                    "volatility_behavior": "normal",
                    "drawdown_behavior": "contained",
                    "beta_state": "market_beta",
                    "liquidity_state": "liquid",
                }
            ],
        },
    )

    training_path = tmp_path / "training.jsonl"
    training_path.write_text("", encoding="utf-8")

    account_path = tmp_path / "account.json"
    _write_json(
        account_path,
        {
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
    )

    config_path = tmp_path / "daily_core_config.json"
    _write_json(
        config_path,
        {
            "schema_version": "signalforge_daily_core_config.v2",
            # Keep this path short because nested daily-core
            # filenames can exceed the Windows path limit.
            "artifact_root": str(tmp_path / "sf"),
            "discovery_roots": [],
            "input_paths": {
                "regime_source": str(regime_path),
                "asset_behavior_source": str(asset_path),
                "option_contract_features": str(contracts_path),
                "expectancy_training_rows": str(training_path),
                "account_state": str(account_path),
                "universe_config": str(universe_path),
                "base_strategy_map": str(
                    repository_root
                    / "config"
                    / "options_execution"
                    / "base_strategy_execution_map_v1.json"
                ),
                "market_price_rows": None,
                "strategy_policy": None,
            },
            "regime": {"max_age_days": 14},
            "execution_context": {
                "lookback_calendar_days": 180,
                "rolling_window": 5,
            },
            "leg_selection": {
                "max_spread_pct": 0.50,
                "exit_buffer_days": 1,
            },
            "selection": {
                "minimum_sample_count": 20,
                "allowed_construction_qualities": [],
            },
            "position_sizing": {
                "risk_per_trade_pct": 0.01,
                "max_trade_risk_dollars": 1000.0,
                "max_portfolio_heat_pct": 0.10,
                "max_new_positions": 10,
                "symbol_risk_cap_dollars": None,
            },
        },
    )

    closure = run_daily_core_decision(
        decision_date="2026-07-10",
        config_path=config_path,
    )

    assert closure["is_ready"] is True
    assert closure["daily_decision_state"] == "valid_no_trade"
    assert closure["blocker_count"] == 0
    assert closure["coverage"] == {
        "configured_underlying_symbol_count": 1,
        "exact_date_option_symbol_count": 1,
        "option_unavailable_symbol_count": 0,
        "active_decision_symbol_count": 1,
        "option_coverage_state": "ready",
    }
    assert closure["readiness_state"] == "daily_core_decision_ready_valid_no_trade"
    assert closure["requires_manual_approval"] is True
    assert closure["paper_execution_supported"] is True
    assert closure["live_execution_supported"] is False
    assert closure["order_submission_allowed"] is False

    status = daily_core_status(config_path=config_path)
    assert status["is_ready"] is True
    assert status["state"] == "ready"
    assert status["daily_decision_state"] == "valid_no_trade"
