from __future__ import annotations

from signalforge.backtesting import all_structure_contract_quote_coverage_scope_audit as audit


def test_normalize_option_symbol() -> None:
    assert audit.normalize_option_symbol(" spy  260117c00100000 ") == "SPY260117C00100000"


def test_normalize_right() -> None:
    assert audit.normalize_right("C") == "call"
    assert audit.normalize_right("OptionRight.Put") == "put"


def test_normalize_strike() -> None:
    assert audit.normalize_strike(100.0) == "100"
    assert audit.normalize_strike("100.12500000") == "100.125"


def test_contract_key() -> None:
    assert audit.contract_key("spy", "2026-01-17", 100.0, "C") == "SPY|2026-01-17|100|call"
