from signalforge.workflows.daily_core_decision import _coverage_artifact


def test_partial_exact_date_option_coverage_is_ready_and_explicitly_skipped():
    coverage, skips = _coverage_artifact(
        decision_date="2026-07-10",
        configured_symbols=["SPY", "ITOT", "AGG"],
        groups_by_symbol={
            "SPY": ["etf_core"],
            "ITOT": ["etf_core"],
            "AGG": ["bonds_rates"],
        },
        option_symbols={"SPY"},
        asset_symbols={"SPY", "ITOT", "AGG"},
    )

    assert coverage["is_ready"] is True
    assert coverage["decision_state"] == "partial_ready"
    assert coverage["configured_underlying_symbol_count"] == 3
    assert coverage["exact_date_option_symbol_count"] == 1
    assert coverage["option_unavailable_symbol_count"] == 2
    assert {row["symbol"] for row in skips} == {"ITOT", "AGG"}
    assert {
        row["skip_reason"] for row in skips
    } == {"no_exact_date_option_contract_features"}


def test_zero_exact_date_option_coverage_blocks():
    coverage, _skips = _coverage_artifact(
        decision_date="2026-07-10",
        configured_symbols=["SPY"],
        groups_by_symbol={"SPY": ["etf_core"]},
        option_symbols=set(),
        asset_symbols={"SPY"},
    )

    assert coverage["is_ready"] is False
    assert coverage["decision_state"] == "blocked"
    assert "no_exact_date_option_symbols" in coverage["blockers"]
