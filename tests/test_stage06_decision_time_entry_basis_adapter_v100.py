from __future__ import annotations

import hashlib

import pytest

from tools.workflow.historical_replay.build_bounded_realized_outcome_materialization_canary_v100 import (
    entry_basis,
)
from tools.workflow.historical_replay.stage06_decision_time_entry_basis_adapter_v100 import (
    derive_entry_basis,
)


SOURCE_SHA = "a" * 64


def _candidate() -> dict:
    return {
        "candidate_key": "candidate-1",
        "decision_date": "2024-02-05",
        "operator_id": "bull_call_debit_spread",
        "provenance": {"option_chain_source_sha256": SOURCE_SHA},
        "legs": [
            {"symbol": "SPY", "expiration": "2024-02-16", "right": "call", "strike": 490,
             "side": "long", "quantity": 2},
            {"symbol": "SPY", "expiration": "2024-02-16", "right": "call", "strike": 500,
             "side": "short", "quantity": 1},
        ],
    }


def _quotes() -> list[dict]:
    return [
        {"symbol": "SPY", "expiration": "2024-02-16", "right": "call", "strike": 490,
         "decision_date": "2024-02-05", "observation_date": "2024-02-05",
         "quote_date": "2024-02-05", "quote_timestamp": "2024-02-05T15:44:00-05:00",
         "bid": 3.0, "ask": 3.2, "mid_price": 3.1},
        {"symbol": "SPY", "expiration": "2024-02-16", "right": "call", "strike": 500,
         "decision_date": "2024-02-05", "observation_date": "2024-02-05",
         "quote_date": "2024-02-05", "quote_timestamp": "2024-02-05T15:44:00-05:00",
         "bid": 1.0, "ask": 1.2, "mid_price": 1.1},
    ]


def _derive(candidate: dict | None = None, quotes: list[dict] | None = None) -> dict:
    return derive_entry_basis(
        candidate or _candidate(),
        _quotes() if quotes is None else quotes,
        quote_source_path="bounded-test-chain.jsonl",
        quote_source_sha256=SOURCE_SHA,
    )


def test_emits_existing_consumer_leg_detail_shape_and_preserves_signed_legs() -> None:
    result = _derive()
    assert result["entry_basis_status"] == "MODELED_ENTRY_BASIS_AVAILABLE"
    row = result["consumer_row"]
    legs, valid = entry_basis(row)
    assert valid is True
    assert [leg["sign"] for leg in legs] == [1, -1]
    assert [leg["quantity"] for leg in legs] == [2.0, 1.0]
    assert [leg["entry_price"] for leg in legs] == [3.2, 1.0]
    assert row["execution_fill"]["marketable_quote_cost"]["model_id"] == (
        "signalforge_marketable_quoted_execution_cost_v100"
    )
    assert row["execution_fill"]["marketable_quote_cost"]["leg_detail"][0]["quote_timestamp"].startswith(
        "2024-02-05T15:44"
    )
    assert result["actual_fill_observed"] is False
    assert all(not x["price_is_observed_transaction"] for x in row["execution_fill"]["marketable_quote_cost"]["leg_detail"])
    assert result["candidate_population_preserved"] is True
    assert "horizon_days" not in row


def test_missing_and_wrong_date_quotes_preserve_candidate_with_explicit_disposition() -> None:
    result = _derive(quotes=_quotes()[:1])
    assert result["entry_basis_status"] == "ENTRY_BASIS_UNAVAILABLE"
    assert result["candidate"]["candidate_key"] == "candidate-1"
    assert result["consumer_row"]["candidate_key"] == "candidate-1"
    assert entry_basis(result["consumer_row"])[1] is False
    assert result["entry_basis_dispositions"][1]["status"] == "MISSING_DECISION_DATE_QUOTE"

    late = _quotes()
    late[1]["quote_timestamp"] = "2024-02-06T09:30:00-05:00"
    late[1]["observation_date"] = "2024-02-06"
    result = _derive(quotes=late)
    assert result["entry_basis_status"] == "ENTRY_BASIS_UNAVAILABLE"
    assert result["entry_basis_dispositions"][1]["status"] == "STALE_OR_WRONG_DATE_QUOTE"


def test_crossed_quote_is_rejected_by_production_execution_cost_engine() -> None:
    quotes = _quotes()
    quotes[0]["bid"], quotes[0]["ask"] = 3.3, 3.2
    result = _derive(quotes=quotes)
    assert result["entry_basis_status"] == "ENTRY_BASIS_UNAVAILABLE"
    assert {x["status"] for x in result["entry_basis_dispositions"]} == {"CROSSED_QUOTE"}


def test_rejects_source_hash_mismatch_and_ambiguous_quote_identity() -> None:
    with pytest.raises(ValueError, match="QUOTE_SOURCE_BINDING_MISMATCH"):
        derive_entry_basis(
            _candidate(), _quotes(), quote_source_path="chain.jsonl", quote_source_sha256="b" * 64
        )
    result = _derive(quotes=_quotes() + [_quotes()[0]])
    assert result["entry_basis_status"] == "ENTRY_BASIS_UNAVAILABLE"
    assert result["entry_basis_dispositions"][0]["status"] == "AMBIGUOUS_DUPLICATE_QUOTE_IDENTITY"


def test_quote_row_binding_hash_is_stable() -> None:
    result = _derive()
    details = result["consumer_row"]["execution_fill"]["marketable_quote_cost"]["leg_detail"]
    assert details[0]["quote_row_sha256"] == hashlib.sha256(
        __import__("json").dumps(_quotes()[0], sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
