from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest
import zstandard

from signalforge.runtime.historical_replay.package_limit_ohlc_range_research_v100 import (
    OHLCResearchError,
    STATUS_LIFECYCLE_BLOCKED,
    STATUS_MULTILEG_FEASIBLE,
    STATUS_NO_TOUCH,
    STATUS_RANGE_TOUCH,
    STATUS_UNAVAILABLE,
    evaluate_order_range,
    validate_bar,
)

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = "EWS|2022-10-21|put|17.00000000"
SESSION = "2022-10-07"


def bar(**updates):
    row = {
        "symbol": "EWS", "expiration": "2022-10-21", "right": "PUT", "strike": 17.0,
        "observation_date": SESSION, "timestamp": "2022-10-07T12:46:02.589000-04:00",
        "open": 0.2, "high": 0.2, "low": 0.2, "close": 0.2,
        "volume": 4, "count": 2, "source_path": "fixture.ndjson.zst",
        "source_sha256": "a" * 64, "source_row_sha256": "b" * 64,
    }
    row.update(updates)
    return row


def one_leg(action="BUY", quantity=1):
    return [{"contract_id": CONTRACT, "action": action, "quantity_contracts": quantity}]


def evaluate(action, limit, *, row=None, quantity=1, expiry="2022-10-21", session=SESSION):
    cid = CONTRACT if expiry == "2022-10-21" else f"EWS|{expiry}|put|17.00000000"
    return evaluate_order_range(
        order_legs=[{"contract_id": cid, "action": action, "quantity_contracts": quantity}],
        bars_by_contract={cid: row or bar()}, limit_premium_units=limit,
        decision_session="2022-10-06", execution_session=session,
        source_hash_by_contract={cid: "a" * 64},
    )


def test_single_leg_buy_and_sell_use_correct_range_boundary():
    assert evaluate("BUY", 0.20)["classification"] == STATUS_RANGE_TOUCH
    assert evaluate("BUY", 0.19)["classification"] == STATUS_NO_TOUCH
    assert evaluate("SELL", 0.21)["classification"] == STATUS_NO_TOUCH
    assert evaluate("SELL", 0.19)["classification"] == STATUS_RANGE_TOUCH


def test_single_leg_quantity_does_not_scale_option_price_limit():
    assert evaluate("BUY", 0.40, quantity=2)["classification"] == STATUS_RANGE_TOUCH
    assert evaluate("BUY", 0.38, quantity=2)["classification"] == STATUS_NO_TOUCH


def test_multileg_signed_extrema_preserve_quantities_and_disclose_optimism():
    legs = [
        {"contract_id": CONTRACT, "action": "BUY", "quantity_contracts": 1},
        {"contract_id": "EWS|2022-10-21|put|18.00000000", "action": "SELL", "quantity_contracts": 2},
    ]
    second = bar(strike=18.0, open=0.6, high=0.8, low=0.4, close=0.5)
    result = evaluate_order_range(
        order_legs=legs,
        bars_by_contract={CONTRACT: bar(), legs[1]["contract_id"]: second},
        limit_premium_units=-1.30, decision_session="2022-10-06",
        execution_session=SESSION,
        source_hash_by_contract={CONTRACT: "a" * 64, legs[1]["contract_id"]: "a" * 64},
    )
    assert result["classification"] == STATUS_MULTILEG_FEASIBLE
    assert result["package_min_cashflow_premium_units"] == pytest.approx(-1.4)
    assert result["leg_quantity_and_action"][1]["quantity_contracts"] == 2
    assert result["simultaneous_leg_extrema_claimed"] is False
    assert result["actual_fill"] is False


def test_unavailable_zero_volume_invalid_source_and_expiry_are_explicit():
    assert evaluate("BUY", 0.20, row=bar(volume=0))["classification"] == STATUS_UNAVAILABLE
    assert evaluate("BUY", 0.20, row=bar(count=0))["classification"] == STATUS_UNAVAILABLE
    assert evaluate("BUY", 0.20, row=bar(source_sha256="c" * 64))["classification"] == STATUS_UNAVAILABLE
    assert evaluate("BUY", 0.20, expiry="2022-10-07")["classification"] == STATUS_LIFECYCLE_BLOCKED


def test_future_order_session_and_invalid_ohlc_fail_closed():
    with pytest.raises(OHLCResearchError, match="OHLC_EXECUTION_NOT_AFTER_DECISION"):
        evaluate_order_range(order_legs=one_leg(), bars_by_contract={CONTRACT: bar()},
                             limit_premium_units=0.2, decision_session=SESSION,
                             execution_session=SESSION, source_hash_by_contract={CONTRACT: "a" * 64})
    result = evaluate("BUY", 0.20, row=bar(high=0.1))
    assert result["classification"] == STATUS_UNAVAILABLE


def test_wrong_session_and_wrong_contract_rejected_by_row_validator():
    with pytest.raises(OHLCResearchError, match="OHLC_WRONG_CONTRACT"):
        validate_bar(bar(strike=19), contract_id=CONTRACT, session=SESSION,
                     expected_source_sha256="a" * 64)
    with pytest.raises(OHLCResearchError, match="OHLC_WRONG_SESSION"):
        validate_bar(bar(observation_date="2022-10-10"), contract_id=CONTRACT,
                     session=SESSION, expected_source_sha256="a" * 64)


def test_genuine_retained_candidate_eod_bar_is_range_touch_only():
    authority = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576"
    receipt_path = authority / "receipts/greeks_eod/EWS_2022Q4.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    normalized = receipt["outputs"]["normalized"]
    partition = Path(normalized["path"])
    raw_source = partition.read_bytes()
    source_sha = hashlib.sha256(raw_source).hexdigest()
    assert source_sha == normalized["compressed_sha256"]
    assert hashlib.sha256(receipt_path.read_bytes()).hexdigest()

    found = None
    with partition.open("rb") as stream, zstandard.ZstdDecompressor().stream_reader(stream) as reader:
        for raw in io.BufferedReader(reader):
            row = json.loads(raw)
            cid = f"{row['symbol']}|{row['expiration']}|{str(row['right']).lower()}|{float(row['strike']):.8f}"
            if cid == CONTRACT and row.get("observation_date") == SESSION and row.get("volume", 0) > 0 and row.get("count", 0) > 0:
                found = dict(row)
                found["source_path"] = str(partition)
                found["source_sha256"] = source_sha
                found["source_row_sha256"] = hashlib.sha256(raw.rstrip(b"\r\n")).hexdigest()
                break
    assert found is not None
    assert found["volume"] > 0 and found["count"] > 0

    # Positive-activity observation is also from this exact retained option/EOD partition.
    positive_contract = "EWS|2022-10-21|put|17.00000000"
    found = None
    with partition.open("rb") as stream, zstandard.ZstdDecompressor().stream_reader(stream) as reader:
        for raw in io.BufferedReader(reader):
            row = json.loads(raw)
            cid = f"{row['symbol']}|{row['expiration']}|{str(row['right']).lower()}|{float(row['strike']):.8f}"
            if cid == positive_contract and row.get("observation_date") == SESSION and row.get("volume", 0) > 0 and row.get("count", 0) > 0:
                found = dict(row)
                found.update(source_path=str(partition), source_sha256=source_sha,
                             source_row_sha256=hashlib.sha256(raw.rstrip(b"\r\n")).hexdigest())
                break
    assert found is not None
    result = evaluate_order_range(
        order_legs=[{"contract_id": positive_contract, "action": "BUY", "quantity_contracts": 1}],
        bars_by_contract={positive_contract: found}, limit_premium_units=0.2,
        decision_session="2022-10-06", execution_session=SESSION,
        source_hash_by_contract={positive_contract: source_sha},
    )
    assert result["classification"] == STATUS_RANGE_TOUCH
    assert result["actual_fill"] is False
    assert result["bars"][0]["source_row_sha256"] == found["source_row_sha256"]
