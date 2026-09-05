from pathlib import Path

from signalforge.runtime.historical_replay.single_date_historical_expectancy_adapter_v100 import (
    build_annotations,
    serialized_sha256,
)


def test_explicit_availability_cutoff_and_no_history() -> None:
    tmp_path = Path(".t") / "historical_expectancy_adapter_v100"
    tmp_path.mkdir(parents=True, exist_ok=True)
    pareto = tmp_path / "pareto.jsonl"
    outcome = tmp_path / "outcome.jsonl"
    mapping = tmp_path / "mapping.jsonl"
    pareto.write_text(
        '{"candidate_key":"a","horizon_days":5,"operator_id":"op","pareto_disposition":"RETAINED"}\n'
        '{"candidate_key":"b","horizon_days":5,"operator_id":"none","pareto_disposition":"RETAINED"}\n', encoding="utf-8"
    )
    outcome.write_text(
        '{"outcome_availability_date":"2026-07-10","_historical_outcome_materialization":{"outcome_status":"COMPLETE_DIRECT_AND_DERIVED_PARITY","outcome_pnl":2.0}}\n'
        '{"outcome_availability_date":"2026-07-11","_historical_outcome_materialization":{"outcome_status":"COMPLETE_DIRECT_AND_DERIVED_PARITY","outcome_pnl":99.0}}\n', encoding="utf-8"
    )
    mapping.write_text(
        '{"source_row_index":0,"estimator_eligible":true,"mapped_current_operator":"op"}\n'
        '{"source_row_index":1,"estimator_eligible":true,"mapped_current_operator":"op"}\n', encoding="utf-8"
    )
    rows, diagnostic = build_annotations(decision_date="2026-07-10", pareto_path=pareto, outcome_path=outcome, mapping_path=mapping)
    assert diagnostic["chronological_complete_eligible"] == 1
    assert diagnostic["future_complete_excluded"] == 1
    assert rows[0]["historical_expectancy_evidence"]["operator_raw_mean_pnl"] == 2.0
    assert rows[1]["historical_expectancy_evidence"]["operator_historical_evidence_status"] == "NO_PRIOR_OPERATOR_HISTORY"
    assert serialized_sha256(rows) == serialized_sha256(rows)
