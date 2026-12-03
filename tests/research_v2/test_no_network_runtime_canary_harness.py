from __future__ import annotations

from tools.workflow.research_v2.build_and_execute_bounded_research_v2_no_network_runtime_canary_harness_v100 import (
    materialize_valuation_surface_view,
    opportunity_contract_diagnostics,
    state_success_allows_forecast,
)

import json
from unittest.mock import patch


def test_invalid_state_stops_before_forecast():
    assert not state_success_allows_forecast({"is_ready": False, "blocker_count": 1})


def test_corrected_state_proceeds_beyond_state():
    assert state_success_allows_forecast({"is_ready": True, "blocker_count": 0})


def _row(symbol: str, horizon: int, provenance: bool = True):
    return {
        "symbol": symbol,
        "horizon_days": horizon,
        "provenance": {"forecast_source_sha256": "sha", "forecast_chain_key": f"2026-08-27|{symbol}|{horizon}"} if provenance else {},
    }


def test_single_scope_is_rejected_for_construction_population():
    expected = {("AMLP", horizon) for horizon in (5, 10, 20, 40, 60)}
    result = opportunity_contract_diagnostics([_row("AMLP", 5)], expected)
    assert result["missing_key_count"] == 4


def test_exact_193x5_shape_and_provenance_proceed():
    expected = {(f"S{index}", horizon) for index in range(193) for horizon in (5, 10, 20, 40, 60)}
    result = opportunity_contract_diagnostics([_row(symbol, horizon) for symbol, horizon in sorted(expected)], expected)
    assert result["actual_row_count"] == 965
    assert result["missing_key_count"] == result["unexpected_key_count"] == result["duplicate_key_count"] == result["missing_provenance_count"] == 0


def test_duplicate_and_missing_keys_fail_closed():
    expected = {("AMLP", 5), ("AMLP", 10)}
    result = opportunity_contract_diagnostics([_row("AMLP", 5), _row("AMLP", 5)], expected)
    assert result["duplicate_key_count"] == 1
    assert result["missing_key_count"] == 1


def test_missing_physical_forecast_provenance_fails_closed():
    result = opportunity_contract_diagnostics([_row("AMLP", 5, provenance=False)], {("AMLP", 5)})
    assert result["missing_provenance_count"] == 1


def test_downstream_assertion_does_not_narrow_upstream_authority():
    expected = {(f"S{index}", horizon) for index in range(193) for horizon in (5, 10, 20, 40, 60)}
    assert len(expected) == 965
    assert ("AMLP", 5) not in expected


def _surface_rows(quote_date="2026-08-27"):
    return [
        {"symbol": f"S{index}", "quote_date": quote_date, "atm_iv_30d": 0.2 + index / 10000.0}
        for index in range(193)
    ]


def test_surface_compatibility_view_adds_date_binding_only():
    from tools.workflow.research_v2 import build_and_execute_bounded_research_v2_no_network_runtime_canary_harness_v100 as harness
    source = harness.SURFACE
    target = harness.OUT / "test_surface_compatibility_view.jsonl"
    result = materialize_valuation_surface_view(source, target, "2026-08-27")
    source_rows = harness._read_jsonl(source)
    view_rows = harness._read_jsonl(target)
    assert result["value_mismatches"] == 0
    assert len(view_rows) == 193
    assert all(row["decision_date"] == row["quote_date"] for row in view_rows)
    assert all({key: value for key, value in row.items() if key != "decision_date"} == source_row for row, source_row in zip(view_rows, source_rows))


def test_surface_compatibility_view_rejects_wrong_quote_date():
    rows = _surface_rows()
    rows[0]["quote_date"] = "2026-08-26"
    with patch("tools.workflow.research_v2.build_and_execute_bounded_research_v2_no_network_runtime_canary_harness_v100._read_jsonl", return_value=rows):
        try:
            materialize_valuation_surface_view(__file__, __file__, "2026-08-27")
        except ValueError as exc:
            assert "quote_date_binding_failure" in str(exc)
        else:
            raise AssertionError("wrong quote date must fail closed")


def test_surface_compatibility_view_rejects_duplicate_symbol():
    rows = _surface_rows()
    rows[-1]["symbol"] = rows[0]["symbol"]
    with patch("tools.workflow.research_v2.build_and_execute_bounded_research_v2_no_network_runtime_canary_harness_v100._read_jsonl", return_value=rows):
        try:
            materialize_valuation_surface_view(__file__, __file__, "2026-08-27")
        except ValueError as exc:
            assert "surface_population_failure" in str(exc)
        else:
            raise AssertionError("duplicate symbol must fail closed")
