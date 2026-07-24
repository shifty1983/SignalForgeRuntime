from __future__ import annotations

import json
from pathlib import Path

import pytest

from signalforge.engines.strategy_selection.all_rule_compliant_structure_universe import (
    iter_candidate_structures,
    summarize_candidate_structures,
)
from signalforge.backtesting.all_rule_compliant_structure_universe_materialization import (
    _append_rows,
    _fingerprint,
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
        for row in options:
            result.setdefault(row["expiration"], []).append(row)
        return result
    @staticmethod
    def _leg(*, action, quantity, option, role):
        return {
            "action": action, "quantity": quantity, "role": role,
            "option_symbol": option["option_symbol"], "option_right": option["right"],
            "expiration": option["expiration"], "dte": option["dte"], "strike": option["strike"],
            "bid": option["bid"], "ask": option["ask"], "mid_price": (option["bid"] + option["ask"]) / 2,
            "delta": option["delta"], "gamma": None, "theta": None, "vega": None,
            "implied_volatility": None, "volume": 1, "open_interest": 1, "spread_pct": option.get("spread_pct", .1),
        }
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


def _assert_iterator_parity(candidate, options, strategy_map):
    summary = summarize_candidate_structures(candidate, options, strategy_map=strategy_map, leg_selection_module=LegSelectionStub, alignment_module=AlignmentStub)
    rows = list(iter_candidate_structures(candidate, options, strategy_map=strategy_map, leg_selection_module=LegSelectionStub, alignment_module=AlignmentStub))
    assert len(rows) == summary.structure_count
    assert sum(len(row["selected_legs"]) for row in rows) == summary.leg_row_count
    assert len({row["structure_id"] for row in rows}) == len(rows)


def test_long_option_iterator_exactly_matches_sizing_count():
    candidate = {"strategy_candidate_id": "x", "strategy": "long_call", "holding_period_days": 10}
    options = [option("C1", "call", 100, .45), option("C2", "call", 105, .60), option("C3", "call", 110, .80)]
    _assert_iterator_parity(candidate, options, rules(dte_min=20, dte_max=60, long_leg_delta_min=.40, long_leg_delta_max=.65))


def test_vertical_iterator_exactly_matches_sizing_count():
    candidate = {"strategy_candidate_id": "v", "strategy": "bull_call_debit_spread", "holding_period_days": 10}
    options = [option("L1", "call", 100, .60, bid=4, ask=4.2), option("L2", "call", 105, .50, bid=2.5, ask=2.7), option("S1", "call", 110, .30, bid=1.0, ask=1.2), option("S2", "call", 115, .20, bid=.4, ask=.6)]
    _assert_iterator_parity(candidate, options, rules(dte_min=20, dte_max=60, long_leg_delta_min=.45, long_leg_delta_max=.70, short_leg_delta_min=.15, short_leg_delta_max=.35, spread_width_min=5, spread_width_max=15, max_debit_pct_of_width=.9))


def test_iron_condor_iterator_exactly_matches_sizing_count():
    candidate = {"strategy_candidate_id": "i", "strategy": "iron_condor", "holding_period_days": 10}
    options = [option("LP", "put", 90, -.10), option("SP", "put", 95, -.20), option("SC", "call", 105, .20), option("LC", "call", 110, .10)]
    _assert_iterator_parity(candidate, options, rules(dte_min=20, dte_max=60, long_leg_delta_min=.05, long_leg_delta_max=.15, short_put_delta_min=.15, short_put_delta_max=.25, short_call_delta_min=.15, short_call_delta_max=.25))


def test_fingerprint_is_stable_and_input_sensitive():
    base = {"inputs": {"option_rows_sha256": "a", "qualified_candidate_rows_sha256": "b", "current_control_rows_sha256": "c", "construction_summary_sha256": "d"}, "estimated_total_structure_count": 10, "estimated_total_leg_row_count": 20, "parameters": {"x": 1}}
    assert _fingerprint(base) == _fingerprint(json.loads(json.dumps(base)))
    changed = json.loads(json.dumps(base)); changed["estimated_total_structure_count"] = 11
    assert _fingerprint(base) != _fingerprint(changed)


def test_duckdb_batch_append_preserves_null_dates():
    duckdb = pytest.importorskip("duckdb")
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE TABLE t (id INTEGER, d DATE)")
    _append_rows(connection, "t", ["id", "d"], [(1, None), (2, "2026-01-02")])
    assert connection.execute("SELECT id, CAST(d AS VARCHAR) FROM t ORDER BY id").fetchall() == [(1, None), (2, "2026-01-02")]


def test_no_performance_gate_in_materialization_contract():
    source = Path(__file__).parents[1] / "src" / "signalforge" / "backtesting" / "all_rule_compliant_structure_universe_materialization.py"
    text = source.read_text(encoding="utf-8")
    assert '"performance_admission_gate": "none"' in text
    assert '"outcome_generation_performed": False' in text
