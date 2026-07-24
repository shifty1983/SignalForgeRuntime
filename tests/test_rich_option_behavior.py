from __future__ import annotations

from signalforge.backtesting.historical_rich_option_behavior_replay import (
    build_capability_validation_rows,
)
from signalforge.engines.options_behavior.rich_option_behavior import (
    RICH_OPTION_FEATURES,
    build_signalforge_rich_option_behavior,
)


def row(
    *,
    right: str,
    strike: float,
    delta: float,
    iv: float,
    dte: int,
    expiration: str,
    oi: float = 100.0,
    volume: float = 20.0,
    spread: float = 0.08,
) -> dict:
    return {
        "underlying_symbol": "SPY",
        "quote_date": "2025-01-15",
        "expiration": expiration,
        "strike": strike,
        "option_right": right,
        "bid": 1.0,
        "ask": 1.0 + spread,
        "implied_volatility": iv,
        "delta": delta,
        "gamma": 0.02,
        "theta": -0.03,
        "vega": 0.12,
        "open_interest": oi,
        "volume": volume,
        "underlying_price": 100.0,
        "dte": dte,
        "moneyness": strike / 100.0,
        "spread_pct": spread,
        "mid_price": 1.0 + spread / 2.0,
    }


def fixture_rows() -> list[dict]:
    rows = []

    for expiration, dte, base_iv in (
        ("2025-02-14", 30, 0.24),
        ("2025-03-21", 65, 0.27),
        ("2025-04-18", 93, 0.29),
    ):
        rows.extend(
            [
                row(
                    right="put",
                    strike=90,
                    delta=-0.25,
                    iv=base_iv + 0.04,
                    dte=dte,
                    expiration=expiration,
                ),
                row(
                    right="put",
                    strike=100,
                    delta=-0.50,
                    iv=base_iv + 0.01,
                    dte=dte,
                    expiration=expiration,
                ),
                row(
                    right="call",
                    strike=100,
                    delta=0.50,
                    iv=base_iv,
                    dte=dte,
                    expiration=expiration,
                ),
                row(
                    right="call",
                    strike=110,
                    delta=0.25,
                    iv=base_iv - 0.01,
                    dte=dte,
                    expiration=expiration,
                ),
            ]
        )

    return rows


def history() -> list[dict]:
    return [
        {
            "date": f"2024-12-{day:02d}",
            "reference_iv": 0.20 + day * 0.001,
            "average_spread_pct": 0.10,
            "total_open_interest": 800.0,
            "total_volume": 120.0,
            "theta_abs_oi_weighted": 0.025,
            "vega_abs_oi_weighted": 0.10,
        }
        for day in range(1, 22)
    ]


def all_capabilities() -> dict[str, bool]:
    return {
        "iv_level": True,
        "iv_rank_percentile": True,
        "iv_expansion_contraction": True,
        "skew_behavior": True,
        "term_structure_behavior": True,
        "liquidity_state": True,
        "spread_width": True,
        "open_interest_behavior": True,
        "volume_behavior": True,
        "gamma_concentration": True,
        "delta_availability": True,
        "theta_sensitivity": True,
        "vega_sensitivity": True,
        "volatility_risk_premium": True,
    }


def test_rich_option_feature_contract_and_states() -> None:
    result = build_signalforge_rich_option_behavior(
        fixture_rows(),
        prior_history=history(),
        asset_realized_volatility=0.20,
        as_of_date="2025-01-15",
        capability_contract=all_capabilities(),
    )

    assert result["is_ready"] is True
    assert len(RICH_OPTION_FEATURES) == 81
    assert len(result["features"]) == 81
    assert result["features"]["skew_state"] == "put_skew_rich"
    assert result["features"]["term_structure_shape"] == "contango"
    assert result["features"]["gamma_concentration_state"] is not None
    assert result["features"]["volatility_risk_premium_state"] is not None


def test_no_future_history_is_allowed() -> None:
    result = build_signalforge_rich_option_behavior(
        fixture_rows(),
        prior_history=[
            {
                "date": "2025-01-15",
                "reference_iv": 0.20,
            }
        ],
        as_of_date="2025-01-15",
        capability_contract=all_capabilities(),
    )

    assert result["is_ready"] is False
    assert "non_prior_history_row_detected" in result["blockers"]


def test_missing_chain_is_explicit() -> None:
    result = build_signalforge_rich_option_behavior(
        [],
        as_of_date="2025-01-15",
    )

    assert result["status"] == "missing_exact_option_chain"
    assert result["availability_counts"]["missing"] == 81


def test_capability_contract_suppresses_unavailable_surface() -> None:
    capabilities = all_capabilities()
    capabilities["skew_behavior"] = False

    result = build_signalforge_rich_option_behavior(
        fixture_rows(),
        prior_history=history(),
        asset_realized_volatility=0.20,
        as_of_date="2025-01-15",
        capability_contract=capabilities,
    )

    assert result["features"]["skew_state"] is None
    assert result["availability"]["skew_state"] == "missing"
    assert result["features"]["average_implied_volatility"] is not None



def test_blocked_result_has_complete_availability_contract() -> None:
    rows = fixture_rows()
    rows[0]["quote_date"] = "2025-01-16"

    result = build_signalforge_rich_option_behavior(
        rows,
        as_of_date="2025-01-15",
        capability_contract=all_capabilities(),
    )

    assert result["status"] == "blocked"
    assert result["availability_counts"] == {
        "available": 0,
        "constrained": 0,
        "missing": 81,
    }



def test_zero_implied_volatility_is_preserved() -> None:
    rows = fixture_rows()

    for item in rows:
        item["implied_volatility"] = 0.0

    result = build_signalforge_rich_option_behavior(
        rows,
        prior_history=history(),
        asset_realized_volatility=0.20,
        as_of_date="2025-01-15",
        capability_contract=all_capabilities(),
    )

    assert result["features"]["average_implied_volatility"] == 0.0
    assert result["availability"]["average_implied_volatility"] == "available"
    assert result["features"]["implied_realized_spread"] == -0.20


def test_false_capability_outputs_are_missing() -> None:
    capabilities = all_capabilities()
    capabilities["iv_expansion_contraction"] = False

    result = build_signalforge_rich_option_behavior(
        fixture_rows(),
        prior_history=history(),
        as_of_date="2025-01-15",
        capability_contract=capabilities,
    )

    assert result["features"]["iv_expansion_state"] is None
    assert result["availability"]["iv_expansion_state"] == "missing"


def test_capability_validation_uses_exact_primary_contract() -> None:
    expected = {
        "iv_level": 10,
        "iv_rank_percentile": 9,
        "iv_expansion_contraction": 8,
        "skew_behavior": 7,
        "term_structure_behavior": 6,
        "liquidity_state": 10,
        "spread_width": 10,
        "open_interest_behavior": 10,
        "volume_behavior": 10,
        "gamma_concentration": 5,
        "delta_availability": 10,
        "theta_sensitivity": 10,
        "vega_sensitivity": 10,
        "volatility_risk_premium": 9,
    }
    primary = {
        "average_implied_volatility": 10,
        "iv_rank_percentile_20": 9,
        "iv_expansion_state": 7,
        "skew_contract_count": 7,
        "term_expiration_count": 6,
        "liquidity_state": 10,
        "average_spread_pct": 10,
        "total_open_interest": 10,
        "total_volume": 10,
        "gamma_oi_total": 5,
        "average_abs_delta": 10,
        "theta_abs_oi_weighted": 10,
        "vega_abs_oi_weighted": 10,
        "implied_realized_spread": 9,
    }
    constrained = {"iv_expansion_state": 1}

    rows = build_capability_validation_rows(
        field_available=primary,
        field_constrained=constrained,
        expected_counts=expected,
        contract_true_counts=expected,
        false_contract_present_violations={},
    )

    assert all(row["is_valid"] for row in rows)
