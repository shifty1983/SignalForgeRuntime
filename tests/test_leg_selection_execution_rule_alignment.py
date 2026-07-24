from __future__ import annotations

from copy import deepcopy

from signalforge.engines.strategy_selection import (
    leg_selection,
)

from signalforge.engines.strategy_selection.leg_execution_rule_alignment import (
    find_strategy_execution_rule,
    validate_selected_structure_against_execution_rules,
)


def _rule_map():
    return {
        "strategies": [
            {
                "strategy": (
                    "bull_call_debit_spread"
                ),
                "entry": {
                    "dte_min": 21,
                    "dte_max": 60,
                    "long_leg_delta_min": 0.45,
                    "long_leg_delta_max": 0.70,
                    "short_leg_delta_min": 0.20,
                    "short_leg_delta_max": 0.50,
                    "spread_width_min": 1,
                    "spread_width_max": 10,
                    "max_debit_pct_of_width": 0.55,
                },
            },
            {
                "strategy": (
                    "put_credit_spread"
                ),
                "entry": {
                    "dte_min": 21,
                    "dte_max": 60,
                    "short_leg_delta_min": 0.15,
                    "short_leg_delta_max": 0.35,
                    "long_leg_delta_max": 0.15,
                    "spread_width_min": 1,
                    "spread_width_max": 10,
                    "minimum_credit_pct_of_width": 0.25,
                },
            },
        ]
    }


def _qqq_selection():
    return {
        "strategy": "bull_call_debit_spread",
        "leg_selection_state": "selected",
        "selection_rule": (
            "bull_call_debit_spread"
        ),
        "selected_leg_count": 2,
        "selected_legs": [
            {
                "action": "buy",
                "role": "long_call_debit_leg",
                "option_right": "call",
                "delta": 0.5003397,
                "dte": 7,
                "strike": 718.0,
            },
            {
                "action": "sell",
                "role": (
                    "short_higher_strike_call"
                ),
                "option_right": "call",
                "delta": 0.460569,
                "dte": 7,
                "strike": 720.0,
            },
        ],
        "entry_net_mid_debit": 1.14,
        "entry_net_mid_credit": None,
    }


def _xsd_selection():
    return {
        "strategy": "put_credit_spread",
        "leg_selection_state": "selected",
        "selection_rule": (
            "put_credit_spread_30_delta_"
            "short_next_strike_protection"
        ),
        "selected_leg_count": 2,
        "selected_legs": [
            {
                "action": "sell",
                "role": (
                    "short_put_credit_leg"
                ),
                "option_right": "put",
                "delta": -0.301868,
                "dte": 37,
                "strike": 495.0,
            },
            {
                "action": "buy",
                "role": (
                    "long_lower_strike_"
                    "put_protection"
                ),
                "option_right": "put",
                "delta": -0.2846965,
                "dte": 37,
                "strike": 490.0,
            },
        ],
        "entry_net_mid_debit": -1.55,
        "entry_net_mid_credit": 1.55,
    }


def test_list_based_entry_rule_is_resolved():
    rule = find_strategy_execution_rule(
        _rule_map(),
        strategy="bull_call_debit_spread",
    )

    assert rule is not None
    assert "entry" in rule

    assert (
        rule["entry"][
            "max_debit_pct_of_width"
        ]
        == 0.55
    )


def test_qqq_debit_cap_is_rejected():
    result = (
        validate_selected_structure_against_execution_rules(
            _qqq_selection(),
            base_strategy_map=_rule_map(),
        )
    )

    assert result["rule_found"] is True
    assert result["entry_rules_found"] is True
    assert result["is_valid"] is False

    assert (
        "entry_mid_debit_above_max_pct_of_width"
        in result["block_reasons"]
    )


def test_xsd_long_leg_delta_is_rejected():
    result = (
        validate_selected_structure_against_execution_rules(
            _xsd_selection(),
            base_strategy_map=_rule_map(),
        )
    )

    assert result["is_valid"] is False

    assert (
        "leg_2_long_delta_above_maximum"
        in result["block_reasons"]
    )


def test_valid_credit_structure_remains_valid():
    selection = _xsd_selection()

    selection["selected_legs"][1][
        "delta"
    ] = -0.10

    result = (
        validate_selected_structure_against_execution_rules(
            selection,
            base_strategy_map=_rule_map(),
        )
    )

    assert result["is_valid"] is True
    assert result["block_reasons"] == []


def test_public_selector_converts_invalid_selection_to_blocked(
    monkeypatch,
):
    selection = _xsd_selection()

    monkeypatch.setattr(
        leg_selection,
        "_select_legs_for_candidate_unvalidated",
        lambda *args, **kwargs: deepcopy(
            selection
        ),
    )

    monkeypatch.setattr(
        (
            "signalforge.engines.strategy_selection."
            "leg_execution_rule_alignment."
            "load_default_base_strategy_map"
        ),
        lambda: _rule_map(),
    )

    result = (
        leg_selection.select_legs_for_candidate()
    )

    assert (
        result["leg_selection_state"]
        == "blocked"
    )

    assert result["selected_legs"] == []

    assert (
        "leg_2_long_delta_above_maximum"
        in result[
            "leg_selection_block_reasons"
        ]
    )


def _pair_search_option(
    *,
    symbol,
    right,
    expiration,
    dte,
    strike,
    delta,
    mid,
):
    return {
        "option_symbol": symbol,
        "option_right": right,
        "expiration": expiration,
        "dte": dte,
        "strike": strike,
        "delta": delta,
        "bid": mid - 0.05,
        "ask": mid + 0.05,
        "mid_price": mid,
        "spread_pct": 0.02,
        "volume": 100,
        "open_interest": 500,
    }


def test_debit_pair_search_skips_too_short_expiration(
    monkeypatch,
):
    from signalforge.engines.strategy_selection import (
        leg_execution_rule_alignment,
    )

    monkeypatch.setattr(
        leg_execution_rule_alignment,
        "load_default_base_strategy_map",
        lambda: _rule_map(),
    )

    options = [
        _pair_search_option(
            symbol="SHORT_LONG",
            right="call",
            expiration="2026-07-22",
            dte=7,
            strike=100,
            delta=0.50,
            mid=5.00,
        ),
        _pair_search_option(
            symbol="SHORT_SHORT",
            right="call",
            expiration="2026-07-22",
            dte=7,
            strike=102,
            delta=0.40,
            mid=4.00,
        ),
        _pair_search_option(
            symbol="VALID_LONG",
            right="call",
            expiration="2026-08-14",
            dte=30,
            strike=100,
            delta=0.50,
            mid=4.00,
        ),
        _pair_search_option(
            symbol="VALID_SHORT",
            right="call",
            expiration="2026-08-14",
            dte=30,
            strike=102,
            delta=0.40,
            mid=3.00,
        ),
    ]

    result = (
        leg_selection._select_vertical_debit(
            candidate={
                "strategy": (
                    "bull_call_debit_spread"
                )
            },
            options=options,
            strategy=(
                "bull_call_debit_spread"
            ),
            right="call",
            holding_period_days=5,
            exit_buffer_days=2,
        )
    )

    assert (
        result["leg_selection_state"]
        == "selected"
    )

    assert {
        leg["expiration"]
        for leg in result["selected_legs"]
    } == {"2026-08-14"}

    assert (
        result[
            "execution_rule_pair_search"
        ]["search_state"]
        == "compliant_pair_selected"
    )


def test_credit_pair_search_uses_farther_valid_protection(
    monkeypatch,
):
    from signalforge.engines.strategy_selection import (
        leg_execution_rule_alignment,
    )

    monkeypatch.setattr(
        leg_execution_rule_alignment,
        "load_default_base_strategy_map",
        lambda: _rule_map(),
    )

    options = [
        _pair_search_option(
            symbol="SHORT_PUT",
            right="put",
            expiration="2026-08-14",
            dte=30,
            strike=100,
            delta=-0.30,
            mid=5.00,
        ),
        _pair_search_option(
            symbol="INVALID_NEAR_LONG",
            right="put",
            expiration="2026-08-14",
            dte=30,
            strike=95,
            delta=-0.28,
            mid=3.60,
        ),
        _pair_search_option(
            symbol="VALID_FAR_LONG",
            right="put",
            expiration="2026-08-14",
            dte=30,
            strike=90,
            delta=-0.10,
            mid=2.00,
        ),
    ]

    result = (
        leg_selection._select_vertical_credit(
            candidate={
                "strategy": "put_credit_spread"
            },
            options=options,
            strategy="put_credit_spread",
            right="put",
            holding_period_days=5,
            exit_buffer_days=2,
        )
    )

    assert (
        result["leg_selection_state"]
        == "selected"
    )

    assert (
        result["selected_legs"][1][
            "option_symbol"
        ]
        == "VALID_FAR_LONG"
    )

    assert (
        result[
            "execution_rule_pair_search"
        ]["search_state"]
        == "compliant_pair_selected"
    )


def test_public_wrapper_uses_candidate_strategy_context(
    monkeypatch,
):
    from signalforge.engines.strategy_selection import (
        leg_execution_rule_alignment,
    )

    monkeypatch.setattr(
        leg_execution_rule_alignment,
        "load_default_base_strategy_map",
        lambda: _rule_map(),
    )

    invalid_selection = (
        _qqq_selection()
    )

    invalid_selection.pop(
        "strategy"
    )

    monkeypatch.setattr(
        leg_selection,
        "_select_legs_for_candidate_unvalidated",
        lambda *args, **kwargs: deepcopy(
            invalid_selection
        ),
    )

    result = (
        leg_selection.select_legs_for_candidate(
            candidate={
                "strategy": (
                    "bull_call_debit_spread"
                )
            }
        )
    )

    assert (
        result["leg_selection_state"]
        == "blocked"
    )

    assert (
        "entry_mid_debit_above_max_pct_of_width"
        in result[
            "leg_selection_block_reasons"
        ]
    )

