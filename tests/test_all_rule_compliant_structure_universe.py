from __future__ import annotations

from signalforge.engines.strategy_selection.all_rule_compliant_structure_universe import (
    candidate_id,
    structure_signature,
    summarize_candidate_structures,
)


class LegSelectionStub:
    @staticmethod
    def _valid_option(row, *, max_spread_pct):
        return bool(row.get("option_symbol")) and row["ask"] >= row["bid"] >= 0 and row.get("spread_pct", 0) <= max_spread_pct

    @staticmethod
    def _right(row): return row["right"]
    @staticmethod
    def _dte(row): return row["dte"]
    @staticmethod
    def _strike(row): return row["strike"]
    @staticmethod
    def _delta_abs(row): return abs(row["delta"])
    @staticmethod
    def _expiration_dte(group): return group[0]["dte"]
    @staticmethod
    def _group_by_expiration(options):
        result = {}
        for row in options: result.setdefault(row["expiration"], []).append(row)
        return result
    @staticmethod
    def _leg(*, action, quantity, option, role):
        return {"action": action, "quantity": quantity, "role": role, "option_symbol": option["option_symbol"], "option_right": option["right"], "expiration": option["expiration"], "dte": option["dte"], "strike": option["strike"], "bid": option["bid"], "ask": option["ask"], "mid_price": (option["bid"] + option["ask"]) / 2, "delta": option["delta"]}
    @staticmethod
    def _net_mid_debit(legs):
        return sum((1 if leg["action"] == "buy" else -1) * leg["mid_price"] for leg in legs)


class AlignmentStub:
    @staticmethod
    def find_strategy_execution_rule(strategy_map, *, strategy):
        return strategy_map["strategies"].get(strategy)


def option(symbol, right, strike, delta, dte=30, expiration="2026-02-20", bid=1.0, ask=1.2):
    return {"option_symbol": symbol, "right": right, "strike": strike, "delta": delta, "dte": dte, "expiration": expiration, "bid": bid, "ask": ask, "spread_pct": 0.1}


def rules(**entry):
    return {"strategies": {"long_call": {"entry": entry}, "bull_call_debit_spread": {"entry": entry}, "iron_condor": {"entry": entry}}}


def test_candidate_id_is_stable():
    row = {"symbol": "SPY", "decision_date": "2026-01-02", "strategy": "long_call", "holding_period_days": 10, "candidate_rank": 1}
    assert candidate_id(row) == candidate_id(dict(row))


def test_signature_includes_exact_contracts():
    a = structure_signature([{"role": "long_call", "action": "buy", "quantity": 1, "option_symbol": "A", "option_right": "call", "expiration": "2026-02-20", "strike": 100}])
    b = structure_signature([{"role": "long_call", "action": "buy", "quantity": 1, "option_symbol": "B", "option_right": "call", "expiration": "2026-02-20", "strike": 100}])
    assert a != b


def test_long_call_counts_all_rule_compliant_contracts():
    candidate = {"strategy_candidate_id": "x", "strategy": "long_call", "holding_period_days": 10}
    options = [option("C1", "call", 100, .45), option("C2", "call", 105, .60), option("C3", "call", 110, .80)]
    result = summarize_candidate_structures(candidate, options, strategy_map=rules(dte_min=20, dte_max=60, long_leg_delta_min=.40, long_leg_delta_max=.65), leg_selection_module=LegSelectionStub, alignment_module=AlignmentStub)
    assert result.structure_count == 2
    assert result.leg_row_count == 2


def test_vertical_counts_all_width_and_delta_compliant_pairs():
    candidate = {"strategy_candidate_id": "v", "strategy": "bull_call_debit_spread", "holding_period_days": 10}
    options = [option("L1", "call", 100, .60, bid=4, ask=4.2), option("L2", "call", 105, .50, bid=2.5, ask=2.7), option("S1", "call", 110, .30, bid=1.0, ask=1.2), option("S2", "call", 115, .20, bid=.4, ask=.6)]
    result = summarize_candidate_structures(candidate, options, strategy_map=rules(dte_min=20, dte_max=60, long_leg_delta_min=.45, long_leg_delta_max=.70, short_leg_delta_min=.15, short_leg_delta_max=.35, spread_width_min=5, spread_width_max=15, max_debit_pct_of_width=.9), leg_selection_module=LegSelectionStub, alignment_module=AlignmentStub)
    assert result.structure_count >= 3


def test_iron_condor_counts_cross_product_without_performance_filter():
    candidate = {"strategy_candidate_id": "i", "strategy": "iron_condor", "holding_period_days": 10}
    options = [option("LP", "put", 90, -.10), option("SP", "put", 95, -.20), option("SC", "call", 105, .20), option("LC", "call", 110, .10)]
    result = summarize_candidate_structures(candidate, options, strategy_map=rules(dte_min=20, dte_max=60, long_leg_delta_min=.05, long_leg_delta_max=.15, short_put_delta_min=.15, short_put_delta_max=.25, short_call_delta_min=.15, short_call_delta_max=.25), leg_selection_module=LegSelectionStub, alignment_module=AlignmentStub)
    assert result.structure_count == 1
    assert result.leg_row_count == 4
