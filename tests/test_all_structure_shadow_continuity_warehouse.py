from __future__ import annotations

from signalforge.backtesting import all_structure_shadow_continuity_warehouse as warehouse


def test_normalize_option_symbol() -> None:
    assert warehouse.normalize_option_symbol(" spy 260117c00100000 ") == "SPY260117C00100000"


def test_normalize_right() -> None:
    assert warehouse.normalize_right("C") == "call"
    assert warehouse.normalize_right("OptionRight.Put") == "put"


def test_normalize_strike() -> None:
    assert warehouse.normalize_strike("100.000000") == "100"
    assert warehouse.normalize_strike("100.125") == "100.125"


def test_source_identity_execution_feature() -> None:
    symbol, key = warehouse.source_identity(
        {
            "option_symbol": "SPY 260117C00100000",
            "underlying_symbol": "SPY",
            "expiration": "2026-01-17",
            "strike": 100,
            "right": "call",
        }
    )
    assert symbol == "SPY260117C00100000"
    assert key == "SPY|2026-01-17|100|call"


def test_source_identity_gap_fill() -> None:
    symbol, key = warehouse.source_identity(
        {
            "canonical_contract_symbol": "QQQ 260117P00400000",
            "selected_symbol": "QQQ",
            "expiration": "2026-01-17",
            "strike": 400,
            "option_right": "put",
        }
    )
    assert symbol == "QQQ260117P00400000"
    assert key == "QQQ|2026-01-17|400|put"


def test_normalized_quote_derives_mid() -> None:
    value = warehouse.normalized_quote(
        {"quote_date": "2026-01-05", "bid": 1.0, "ask": 1.2},
        canonical_option_symbol="SPY260117C00100000",
        canonical_contract_key="SPY|2026-01-17|100|call",
        layer_id="L00",
        layer_type="execution_feature",
        source_path=warehouse.Path("source.jsonl"),
    )
    assert value is not None
    assert value[8] == 1.1


def test_normalized_quote_rejects_crossed_market() -> None:
    value = warehouse.normalized_quote(
        {"quote_date": "2026-01-05", "bid": 1.2, "ask": 1.0},
        canonical_option_symbol="SPY260117C00100000",
        canonical_contract_key="SPY|2026-01-17|100|call",
        layer_id="L00",
        layer_type="execution_feature",
        source_path=warehouse.Path("source.jsonl"),
    )
    assert value is None


def test_batch_frame_columns_and_rows() -> None:
    row = (
        "L00",
        "execution_feature",
        "source.jsonl",
        "SPY260117C00100000",
        "SPY|2026-01-17|100|call",
        "2026-01-05",
        1.0,
        1.2,
        1.1,
        10.0,
        100.0,
        0.5,
        1,
        0.2,
    )
    frame = warehouse.batch_frame([row])
    assert list(frame.columns) == warehouse.BATCH_COLUMNS
    assert len(frame) == 1
    assert frame.iloc[0]["option_symbol_norm"] == "SPY260117C00100000"
