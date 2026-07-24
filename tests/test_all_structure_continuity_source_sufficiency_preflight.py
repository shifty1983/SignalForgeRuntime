from __future__ import annotations

from signalforge.backtesting import all_structure_continuity_source_sufficiency_preflight as audit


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


def test_source_identity_execution_feature() -> None:
    row = {
        "option_symbol": "SPY 260117C00100000",
        "underlying_symbol": "SPY",
        "expiration": "2026-01-17",
        "strike": 100.0,
        "right": "call",
    }
    symbol, key = audit.source_identity(row)
    assert symbol == "SPY260117C00100000"
    assert key == "SPY|2026-01-17|100|call"


def test_source_identity_boolean_right() -> None:
    row = {
        "contract_symbol": "QQQ 260117P00400000",
        "symbol": "QQQ",
        "expiration": "2026-01-17",
        "strike": 400,
        "is_put": True,
    }
    symbol, key = audit.source_identity(row)
    assert symbol == "QQQ260117P00400000"
    assert key == "QQQ|2026-01-17|400|put"
