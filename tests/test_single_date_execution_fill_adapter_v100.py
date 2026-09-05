import json
from pathlib import Path

from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import (
    rows_sha256,
    run_single_date_execution_fill,
)


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_preserves_row_and_calls_all_three_production_interfaces() -> None:
    root = Path(".t") / "historical_execution_fill_adapter_v100"
    root.mkdir(parents=True, exist_ok=True)
    annotated, construction, chain = root / "a.jsonl", root / "c.jsonl", root / "q.jsonl"
    _write(annotated, [{"candidate_key": "c", "decision_date": "2026-07-10", "horizon_days": 5,
                        "operator_id": "long_call", "symbol": "XYZ", "pareto_disposition": "RETAINED",
                        "objectives": {"expected_pnl": 2.0, "p05_pnl": -1.0, "probability_profit": 0.6},
                        "historical_expectancy_evidence": {"supporting_evidence_only": True}}])
    _write(construction, [{"candidate_key": "c", "symbol": "XYZ", "operator_id": "long_call",
                           "legs": [{"contract_id": "X", "side": "long", "quantity": 1}]}])
    _write(chain, [{"contract_id": "X", "bid": 1.0, "ask": 1.2, "mid_price": 1.1,
                    "volume": 10, "open_interest": 20, "quote_timestamp": "2026-07-10T15:00:00-04:00"}])
    rows, diagnostic = run_single_date_execution_fill(decision_date="2026-07-10",
        annotated_pareto_path=annotated, construction_path=construction, option_chain_path=chain)
    assert len(rows) == diagnostic["execution_output_count"] == 1
    result = rows[0]["execution_fill"]
    assert result["status"] == "MODELED"
    assert result["marketable_quote_cost"]["model_id"] == "signalforge_marketable_quoted_execution_cost_v100"
    assert result["structural_execution_prior"]["model_id"] == "signalforge_probabilistic_execution_structural_prior_v100"
    assert result["preallocation_observation_handoff"]["runtime_class"] == "PAPER_OBSERVATION_ONLY"
    assert result["order_generation_executed"] is False
    assert rows_sha256(rows) == rows_sha256(rows)


def test_preserves_eight_valid_historical_july10_rows_and_rejects_nonfinite_anchor() -> None:
    root = Path(".t") / "historical_execution_fill_adapter_v100_july10_regression"
    root.mkdir(parents=True, exist_ok=True)
    annotated = root / "annotated.jsonl"
    construction = root / "construction.jsonl"
    chain = root / "chain.jsonl"

    keys = [
        ("1b9e73c74efe520debd80bee059282072425cc2113156539b5630dfb8539b66b", 20),
        ("1054f42bf8e9a1de3ee4aa3068d726a5a111c7fb5ed5a5051104f323a99e6be3", 40),
        ("1b9e73c74efe520debd80bee059282072425cc2113156539b5630dfb8539b66b", 40),
        ("369fc1d04bb6bee34c5e7443ea7f2d784f8b38f7e967ed70a675d0b73035b1aa", 40),
        ("6547463c88a3ab5ae9e6779d6370c1d813f5b8257d41e7c993d450fdc086b61a", 40),
        ("369fc1d04bb6bee34c5e7443ea7f2d784f8b38f7e967ed70a675d0b73035b1aa", 60),
        ("6547463c88a3ab5ae9e6779d6370c1d813f5b8257d41e7c993d450fdc086b61a", 60),
        ("66b59ba5a2db88bdc396c8a472259257dd727139dddba15ebf845c92d9685fcd", 60),
    ]
    key_set = {(key, horizon) for key, horizon in keys}
    annotations = [
        {
            "candidate_key": key,
            "decision_date": "2026-07-10",
            "horizon_days": horizon,
            "operator_id": "bull_call_debit_spread" if "b9e" in key else "long_call" if "369" in key or "654" in key else "long_strangle",
            "symbol": "SMH",
            "pareto_disposition": "RETAINED",
            "objectives": {"expected_pnl": 2.0, "p05_pnl": -1.0, "probability_profit": 0.6},
            "historical_expectancy_evidence": {"supporting_evidence_only": True},
        }
        for key, horizon in keys
    ]
    _write(annotated, annotations)

    construction_rows = [
        {"candidate_key": "1b9e73c74efe520debd80bee059282072425cc2113156539b5630dfb8539b66b", "symbol": "SMH", "operator_id": "bull_call_debit_spread", "legs": [{"contract_id": "SMH|2026-07-15|call|637.50000000", "side": "long", "quantity": 1}, {"contract_id": "SMH|2026-07-15|call|630.00000000", "side": "short", "quantity": 1}]},
        {"candidate_key": "1054f42bf8e9a1de3ee4aa3068d726a5a111c7fb5ed5a5051104f323a99e6be3", "symbol": "SMH", "operator_id": "bull_call_debit_spread", "legs": [{"contract_id": "SMH|2026-07-15|call|640.00000000", "side": "long", "quantity": 1}, {"contract_id": "SMH|2026-07-15|call|652.50000000", "side": "short", "quantity": 1}]},
        {"candidate_key": "369fc1d04bb6bee34c5e7443ea7f2d784f8b38f7e967ed70a675d0b73035b1aa", "symbol": "SMH", "operator_id": "long_call", "legs": [{"contract_id": "SMH|2026-07-15|call|652.50000000", "side": "long", "quantity": 1}]},
        {"candidate_key": "6547463c88a3ab5ae9e6779d6370c1d813f5b8257d41e7c993d450fdc086b61a", "symbol": "SMH", "operator_id": "long_call", "legs": [{"contract_id": "SMH|2026-07-15|call|632.50000000", "side": "long", "quantity": 1}]},
        {"candidate_key": "66b59ba5a2db88bdc396c8a472259257dd727139dddba15ebf845c92d9685fcd", "symbol": "SMH", "operator_id": "long_strangle", "legs": [{"contract_id": "SMH|2026-07-15|put|620.00000000", "side": "long", "quantity": 1}, {"contract_id": "SMH|2026-07-15|call|632.50000000", "side": "long", "quantity": 1}]},
    ]
    _write(construction, construction_rows)

    chain_rows = [
        {"contract_id": "SMH|2026-07-15|call|630.00000000", "bid": 3.95, "ask": 5.10, "mid_price": 4.525, "volume": 33, "open_interest": 33, "quote_timestamp": "2026-07-10T15:44:46.497000-04:00"},
        {"contract_id": "SMH|2026-07-15|call|637.50000000", "bid": 2.58, "ask": 4.55, "mid_price": 3.565, "volume": 1, "open_interest": None, "quote_timestamp": "2026-07-10T15:44:46.497000-04:00"},
        {"contract_id": "SMH|2026-07-15|call|640.00000000", "bid": 2.14, "ask": 3.00, "mid_price": 2.57, "volume": 16, "open_interest": 33, "quote_timestamp": "2026-07-10T15:44:46.497000-04:00"},
        {"contract_id": "SMH|2026-07-15|call|652.50000000", "bid": 0.21, "ask": 2.34, "mid_price": 1.275, "volume": 0, "open_interest": None, "quote_timestamp": "2026-07-10T15:44:46.497000-04:00"},
        {"contract_id": "SMH|2026-07-15|call|632.50000000", "bid": 3.5, "ask": 4.6, "mid_price": 4.05, "volume": 14, "open_interest": None, "quote_timestamp": "2026-07-10T15:44:46.497000-04:00"},
        {"contract_id": "SMH|2026-07-15|put|620.00000000", "bid": 15.65, "ask": 18.1, "mid_price": 16.875, "volume": 78, "open_interest": 1, "quote_timestamp": "2026-07-10T15:44:46.497000-04:00"},
    ]
    _write(chain, chain_rows)

    rows, diagnostic = run_single_date_execution_fill(decision_date="2026-07-10",
        annotated_pareto_path=annotated, construction_path=construction, option_chain_path=chain)
    assert diagnostic["unavailable_output_count"] == 0
    assert diagnostic["execution_output_count"] == 8
    assert {(row["candidate_key"], row["horizon_days"]) for row in rows} == key_set
    assert all(row["execution_fill"]["status"] == "MODELED" for row in rows)

    invalid_annotated = root / "invalid_annotated.jsonl"
    _write(invalid_annotated, [{
        "candidate_key": "bad_candidate",
        "decision_date": "2026-07-10",
        "horizon_days": 5,
        "operator_id": "long_call",
        "symbol": "SMH",
        "pareto_disposition": "RETAINED",
        "objectives": {"expected_pnl": 2.0, "p05_pnl": -1.0, "probability_profit": 0.6},
        "historical_expectancy_evidence": {"supporting_evidence_only": True},
    }])
    _write(construction, [{
        "candidate_key": "bad_candidate",
        "symbol": "SMH",
        "operator_id": "long_call",
        "legs": [{"contract_id": "SMH|2026-07-15|call|637.50000000", "side": "long", "quantity": 1}],
    }])
    _write(chain, [{
        "contract_id": "SMH|2026-07-15|call|637.50000000",
        "bid": float("nan"),
        "ask": 4.55,
        "mid_price": 3.565,
        "volume": 1,
        "open_interest": None,
        "quote_timestamp": "2026-07-10T15:44:46.497000-04:00",
    }])
    invalid_rows, invalid_diag = run_single_date_execution_fill(decision_date="2026-07-10",
        annotated_pareto_path=invalid_annotated, construction_path=construction, option_chain_path=chain)
    assert invalid_diag["unavailable_output_count"] == 1
    assert invalid_rows[0]["execution_fill"]["status"] == "UNAVAILABLE"
