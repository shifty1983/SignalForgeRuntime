from signalforge.engines.construction.option_chain_adapter_v1523a import (
    adapt_option_chain,
)


def test_alias_normalization_without_filtering():
    rows = [
        {
            "underlying_symbol": "SPY",
            "quote_date": "2026-07-10",
            "expiration_date": "2026-08-21",
            "strike_price": 100,
            "put_call": "CALL",
            "bid_price": 4.9,
            "ask_price": 5.1,
            "iv": 0.22,
            "delta": 0.55,
            "oi": 1000,
            "volume": 200,
            "days_to_expiration": 42,
        },
        {
            "underlying_symbol": "SPY",
            "quote_date": "2026-07-10",
            "expiration_date": "2026-08-21",
            "strike_price": 100,
            "put_call": "PUT",
            "bid_price": 3.9,
            "ask_price": 4.1,
            "iv": 0.24,
            "delta": -0.45,
            "oi": 900,
            "volume": 180,
            "days_to_expiration": 42,
        },
    ]
    contracts, summary = adapt_option_chain(
        rows,
        expected_symbol="SPY",
        expected_quote_date="2026-07-10",
    )
    assert len(contracts) == 2
    assert {c.option_type for c in contracts} == {"call", "put"}
    assert summary.input_row_count == summary.output_contract_count == 2
    assert summary.rejected_row_count == 0
    assert summary.filter_logic_used is False
    assert summary.liquidity_filter_used is False
    assert summary.opportunity_filter_used is False
    assert summary.expectancy_filter_used is False


def test_source_contract_ids_are_preserved():
    rows = [{
        "symbol": "QQQ",
        "expiration": "2026-08-21",
        "strike": 500,
        "option_type": "call",
        "contract_symbol": "QQQ260821C00500000",
    }]
    contracts, summary = adapt_option_chain(rows)
    assert contracts[0].contract_id == "QQQ260821C00500000"
    assert summary.source_contract_id_count == 1
    assert summary.derived_contract_id_count == 0


def test_missing_contract_id_gets_deterministic_identity_not_filter():
    rows = [{
        "symbol": "QQQ",
        "expiration": "2026-08-21",
        "strike": 500,
        "option_type": "call",
    }]
    a, _ = adapt_option_chain(rows)
    b, _ = adapt_option_chain(rows)
    assert a[0].contract_id == b[0].contract_id
    assert a[0].contract_id.startswith("derived:")
