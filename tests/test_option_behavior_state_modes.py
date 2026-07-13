from __future__ import annotations

import json
from pathlib import Path

from signalforge.backtesting.historical_behavior_row_normalizer import (
    build_historical_option_behavior_rows_from_jsonl,
)
from signalforge.backtesting.historical_strategy_family_eligibility_enrichment import (
    _enriched_options_item,
)
from signalforge.engines.options_behavior.option_behavior_state import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_signalforge_option_behavior_state,
    normalize_option_behavior_policy_item,
)


def _rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for idx in range(10):
        rows.append(
            {
                "underlying_symbol": "SPY",
                "quote_date": "2026-07-10",
                "implied_volatility": 0.20,
                "spread_pct": 0.10,
                "volume": 5 + idx,
                "open_interest": 100 + idx,
                "realized_pnl": 999999,
            }
        )
    for idx in range(3):
        rows.append(
            {
                "underlying_symbol": "QQQ",
                "quote_date": "2026-07-10",
                "implied_volatility": 0.35,
                "spread_pct": 0.20,
                "volume": idx,
                "open_interest": 20,
            }
        )
    rows.append(
        {
            "underlying_symbol": "IWM",
            "quote_date": "2026-07-09",
            "implied_volatility": 0.50,
            "spread_pct": 0.40,
            "volume": 1,
            "open_interest": 1,
        }
    )
    return rows


def test_historical_and_current_modes_share_same_date_classification() -> None:
    historical = build_signalforge_option_behavior_state(
        _rows(),
        mode=HISTORICAL_REPLAY_MODE,
    )
    current = build_signalforge_option_behavior_state(
        _rows(),
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-10",
    )

    hist_items = {
        (item["date"], item["symbol"]): item
        for item in historical["option_behavior_items"]
    }
    current_items = {
        (item["date"], item["symbol"]): item
        for item in current["option_behavior_items"]
    }

    assert current["is_ready"] is True
    assert set(current_items) == {("2026-07-10", "QQQ"), ("2026-07-10", "SPY")}
    for key, item in current_items.items():
        assert item["option_behavior_state"] == hist_items[key]["option_behavior_state"]
        assert item["options_behavior_state"] == hist_items[key]["options_behavior_state"]
        assert item["premium_bias"] == hist_items[key]["premium_bias"]


def test_current_mode_requires_exact_date_and_does_not_carry_forward() -> None:
    result = build_signalforge_option_behavior_state(
        _rows(),
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-11",
    )
    assert result["is_ready"] is False
    assert "no_option_contract_rows_for_decision_date" in result["blockers"]
    assert result["option_behavior_items"] == []


def test_current_output_is_invariant_to_outcome_fields() -> None:
    baseline = build_signalforge_option_behavior_state(
        _rows(),
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-10",
    )
    changed = []
    for row in _rows():
        copy = dict(row)
        copy["realized_pnl"] = -123456789
        copy["realized_return"] = 42
        copy["outcome_state"] = "changed"
        changed.append(copy)
    mutated = build_signalforge_option_behavior_state(
        changed,
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-10",
    )
    assert baseline["option_behavior_items"] == mutated["option_behavior_items"]


def test_policy_bridge_preserves_existing_mapping() -> None:
    low = normalize_option_behavior_policy_item(
        {"option_behavior_state": "iv_low_liquid"},
        symbol="SPY",
        source_date="2026-07-10",
    )
    moderate = normalize_option_behavior_policy_item(
        {"option_behavior_state": "iv_moderate_moderate_liquidity"}
    )
    high = normalize_option_behavior_policy_item(
        {"option_behavior_state": "iv_high_illiquid_or_sparse"}
    )

    assert low["options_behavior_state"] == "long_premium_candidate"
    assert low["premium_bias"] == "long_premium_bias"
    assert moderate["options_behavior_state"] == "neutral_defined_risk_candidate"
    assert moderate["premium_bias"] == "balanced_premium_bias"
    assert high["options_behavior_state"] == "defined_risk_short_premium_candidate"
    assert high["premium_bias"] == "short_premium_bias"
    assert high["gamma_concentration_state"] == "gamma_not_provided"


def test_historical_adapter_preserves_legacy_row_shape(tmp_path: Path) -> None:
    path = tmp_path / "options.jsonl"
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in _rows()),
        encoding="utf-8",
    )
    rows = build_historical_option_behavior_rows_from_jsonl(path)
    spy = next(row for row in rows if row["symbol"] == "SPY")
    assert set(spy) == {
        "date",
        "symbol",
        "option_behavior_state",
        "behavior_state",
        "iv_level",
        "liquidity_state",
        "average_implied_volatility",
        "average_spread_pct",
        "average_volume",
        "average_open_interest",
        "option_row_count",
        "source_state",
    }
    assert spy["option_behavior_state"] == "iv_low_liquid"


def test_historical_eligibility_enrichment_delegates_to_core_bridge() -> None:
    source = {"option_behavior_state": "iv_high_moderate_liquidity"}
    direct = normalize_option_behavior_policy_item(
        source,
        symbol="SPY",
        source_date="2026-07-10",
        fallback_state=source["option_behavior_state"],
    )
    adapted = _enriched_options_item(
        source,
        row={"decision_date": "2026-07-10"},
        symbol="SPY",
    )
    assert adapted == direct
