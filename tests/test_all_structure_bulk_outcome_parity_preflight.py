from __future__ import annotations

import json
from pathlib import Path

import duckdb

from signalforge.backtesting.all_structure_bulk_outcome_parity_preflight import (
    POLICY_ID,
    load_baseline,
    mismatch_sql,
    project_clean_rebuild_baseline,
    source_candidate_id,
)


def test_source_candidate_id_prefers_explicit_source_id() -> None:
    assert source_candidate_id({"source_strategy_candidate_id": "abc", "strategy_candidate_id": "def"}) == "abc"


def test_mismatch_sql_contains_all_economic_fields() -> None:
    sql = mismatch_sql("control")
    for token in (
        "selected_exit_date_mismatch",
        "data_state_mismatch",
        "adjusted_return_mismatch",
        "net_pnl_mismatch",
        "entry_executable_mismatch",
        "exit_executable_mismatch",
        "fee_mismatch",
    ):
        assert token in sql


def test_duckdb_date_and_fill_primitives() -> None:
    con = duckdb.connect()
    result = con.execute(
        """
        SELECT DATE '2024-01-01' + 10 * INTERVAL 1 DAY,
               2.0 + 0.25*(2.2-2.0),
               1.5 - 0.25*(1.5-1.4),
               GREATEST(1.0,0.75)
        """
    ).fetchone()
    assert str(result[0])[:10] == "2024-01-11"
    assert abs(float(result[1]) - 2.05) < 1e-12
    assert abs(float(result[2]) - 1.475) < 1e-12
    assert result[3] == 1.0


def test_policy_id_is_scheduled_common_date() -> None:
    assert POLICY_ID == "scheduled_close_common_date.planning_25pct_fees.v1"


def test_duckdb_parquet_round_trip(tmp_path: Path) -> None:
    con = duckdb.connect()
    path = tmp_path / "x.parquet"
    con.execute("CREATE TABLE x(a INTEGER, b VARCHAR)")
    con.execute("INSERT INTO x VALUES (1,'a'),(2,'b')")
    con.execute(f"COPY x TO '{str(path).replace(chr(92), '/')}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    assert con.execute(f"SELECT COUNT(*) FROM read_parquet('{str(path).replace(chr(92), '/')}')").fetchone()[0] == 2


def test_bulk_scope_build_synthetic_complete() -> None:
    from signalforge.backtesting.all_structure_bulk_outcome_parity_preflight import build_scope_tables

    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE structures_all (
            structure_id VARCHAR, source_strategy_candidate_id VARCHAR, symbol VARCHAR,
            decision_date DATE, decision_year INTEGER, strategy VARCHAR,
            holding_period_days INTEGER, lifecycle_policy_id VARCHAR,
            selected_leg_count INTEGER, entry_net_mid_debit DOUBLE,
            entry_net_mid_credit DOUBLE, map_status VARCHAR,
            is_current_control BOOLEAN, candidate_structure_ordinal INTEGER
        );
        INSERT INTO structures_all VALUES
        ('s1','c1','SPY',DATE '2024-01-01',2024,'long_call',5,
         'scheduled_close_common_date.planning_25pct_fees.v1',1,1.0,NULL,'allowed',TRUE,1);

        CREATE TABLE legs_all (
            structure_id VARCHAR, source_strategy_candidate_id VARCHAR, symbol VARCHAR,
            decision_date DATE, decision_year INTEGER, strategy VARCHAR,
            holding_period_days INTEGER, lifecycle_policy_id VARCHAR,
            leg_index INTEGER, role VARCHAR, action VARCHAR, quantity INTEGER,
            option_symbol VARCHAR, option_right VARCHAR, expiration DATE, dte INTEGER,
            strike DOUBLE, bid DOUBLE, ask DOUBLE, mid_price DOUBLE, delta DOUBLE,
            gamma DOUBLE, theta DOUBLE, vega DOUBLE, implied_volatility DOUBLE,
            volume BIGINT, open_interest BIGINT, spread_pct DOUBLE
        );
        INSERT INTO legs_all VALUES
        ('s1','c1','SPY',DATE '2024-01-01',2024,'long_call',5,
         'scheduled_close_common_date.planning_25pct_fees.v1',1,'long_call','buy',1,
         'SPYTEST','call',DATE '2024-02-16',46,500,0.9,1.1,1.0,0.5,
         NULL,NULL,NULL,NULL,100,1000,0.2);

        CREATE TABLE quotes_valid (
            layer_id VARCHAR, layer_type VARCHAR, source_path VARCHAR,
            option_symbol_norm VARCHAR, contract_key VARCHAR, quote_date DATE,
            bid DOUBLE, ask DOUBLE, mid DOUBLE, volume DOUBLE,
            open_interest DOUBLE, delta DOUBLE, quote_complete INTEGER
        );
        INSERT INTO quotes_valid VALUES
        ('exec','execution_feature','x','SPYTEST','',DATE '2024-01-06',1.4,1.6,1.5,10,100,0.6,1);
        """
    )
    build_scope_tables(con, prefix="control", structure_filter_sql="is_current_control")
    row = con.execute(
        "SELECT data_state, selected_exit_date, net_executable_adjusted_return FROM control_planning_outcomes"
    ).fetchone()
    assert row[0] == "complete"
    assert str(row[1])[:10] == "2024-01-06"
    assert row[2] is not None


def test_common_date_is_layer_scoped_not_source_path_scoped() -> None:
    from signalforge.backtesting.all_structure_bulk_outcome_parity_preflight import build_scope_tables

    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE structures_all (
            structure_id VARCHAR, source_strategy_candidate_id VARCHAR, symbol VARCHAR,
            decision_date DATE, decision_year INTEGER, strategy VARCHAR,
            holding_period_days INTEGER, lifecycle_policy_id VARCHAR,
            selected_leg_count INTEGER, entry_net_mid_debit DOUBLE,
            entry_net_mid_credit DOUBLE, map_status VARCHAR,
            is_current_control BOOLEAN, candidate_structure_ordinal INTEGER
        );
        INSERT INTO structures_all VALUES
        ('s2','c2','SPY',DATE '2024-01-01',2024,'bull_call_debit_spread',5,
         'scheduled_close_common_date.planning_25pct_fees.v1',2,1.0,NULL,'allowed',TRUE,1);

        CREATE TABLE legs_all (
            structure_id VARCHAR, source_strategy_candidate_id VARCHAR, symbol VARCHAR,
            decision_date DATE, decision_year INTEGER, strategy VARCHAR,
            holding_period_days INTEGER, lifecycle_policy_id VARCHAR,
            leg_index INTEGER, role VARCHAR, action VARCHAR, quantity INTEGER,
            option_symbol VARCHAR, option_right VARCHAR, expiration DATE, dte INTEGER,
            strike DOUBLE, bid DOUBLE, ask DOUBLE, mid_price DOUBLE, delta DOUBLE,
            gamma DOUBLE, theta DOUBLE, vega DOUBLE, implied_volatility DOUBLE,
            volume BIGINT, open_interest BIGINT, spread_pct DOUBLE
        );
        INSERT INTO legs_all VALUES
        ('s2','c2','SPY',DATE '2024-01-01',2024,'bull_call_debit_spread',5,
         'scheduled_close_common_date.planning_25pct_fees.v1',1,'long_call','buy',1,
         'SPYLONG','call',DATE '2024-02-16',46,500,1.9,2.1,2.0,0.5,
         NULL,NULL,NULL,NULL,100,1000,0.1),
        ('s2','c2','SPY',DATE '2024-01-01',2024,'bull_call_debit_spread',5,
         'scheduled_close_common_date.planning_25pct_fees.v1',2,'short_call','sell',1,
         'SPYSHORT','call',DATE '2024-02-16',46,505,0.9,1.1,1.0,0.3,
         NULL,NULL,NULL,NULL,100,1000,0.2);

        CREATE TABLE quotes_valid (
            layer_id VARCHAR, layer_type VARCHAR, source_path VARCHAR,
            option_symbol_norm VARCHAR, contract_key VARCHAR, quote_date DATE,
            bid DOUBLE, ask DOUBLE, mid DOUBLE, volume DOUBLE,
            open_interest DOUBLE, delta DOUBLE, quote_complete INTEGER
        );
        INSERT INTO quotes_valid VALUES
        ('raw','raw_or_source_raw','file_a','SPYLONG','',DATE '2024-01-06',2.4,2.6,2.5,10,100,0.6,1),
        ('raw','raw_or_source_raw','file_b','SPYSHORT','',DATE '2024-01-06',1.1,1.3,1.2,10,100,0.4,1);
        """
    )
    build_scope_tables(con, prefix="control", structure_filter_sql="is_current_control")
    row = con.execute(
        "SELECT data_state, selected_exit_date, selected_source_layer_id FROM control_planning_outcomes"
    ).fetchone()
    assert row[0] == "complete"
    assert str(row[1])[:10] == "2024-01-06"
    assert row[2] == "raw"



def test_clean_rebuild_missing_row_ignores_stale_legacy_payload() -> None:
    row = {
        "source_strategy_candidate_id": "c-missing",
        "outcome_date": "2024-01-05",
        "data_state": "partial_missing_target_through_forward_common_date",
        "outcome_state": "partial_missing_target_through_forward_common_date",
        "exclusion_reason": "missing_target_through_forward_common_date",
        "execution_policy_outcomes": {
            "planning_25pct_adverse_half_spread_fees_v1": {
                "data_state": "complete",
                "net_executable_adjusted_return": 0.25,
                "net_pnl_per_contract_dollars": 25.0,
                "entry_net_executable_debit": 1.0,
                "exit_strategy_executable_value": 1.29,
                "round_trip_fees_per_contract_dollars": 4.0,
            }
        },
    }
    projected = project_clean_rebuild_baseline(row)
    assert projected["data_state"] == "partial_missing_target_through_forward_common_date"
    assert projected["outcome_date"] is None
    assert projected["adjusted_return"] is None
    assert projected["net_pnl_dollars"] is None
    assert projected["legacy_complete_payload_ignored"] is True


def test_clean_rebuild_complete_row_preserves_selected_outcome() -> None:
    row = {
        "source_strategy_candidate_id": "c-complete",
        "package_common_date_rebuild_applied": True,
        "outcome_date": "2024-01-08",
        "data_state": "complete",
        "execution_policy_outcomes": {
            "planning_25pct_adverse_half_spread_fees_v1": {
                "data_state": "complete",
                "net_executable_adjusted_return": -0.5,
                "net_pnl_per_contract_dollars": -52.0,
                "entry_net_executable_debit": 1.0,
                "exit_strategy_executable_value": 0.5,
                "round_trip_fees_per_contract_dollars": 2.0,
            }
        },
    }
    projected = project_clean_rebuild_baseline(row)
    assert projected["outcome_date"] == "2024-01-08"
    assert projected["data_state"] == "complete"
    assert projected["adjusted_return"] == -0.5
    assert projected["legacy_complete_payload_ignored"] is False


def test_load_baseline_normalizes_stale_excluded_payload(tmp_path: Path) -> None:
    path = tmp_path / "baseline.jsonl"
    rows = [
        {
            "source_strategy_candidate_id": "c1",
            "package_common_date_rebuild_applied": True,
            "outcome_date": "2024-01-08",
            "data_state": "complete",
            "execution_policy_outcomes": {
                "planning_25pct_adverse_half_spread_fees_v1": {
                    "data_state": "complete",
                    "net_executable_adjusted_return": 0.1,
                    "net_pnl_per_contract_dollars": 10.0,
                    "entry_net_executable_debit": 1.0,
                    "exit_strategy_executable_value": 1.12,
                    "round_trip_fees_per_contract_dollars": 2.0,
                }
            },
        },
        {
            "source_strategy_candidate_id": "c2",
            "outcome_date": "2024-01-04",
            "data_state": "partial_missing_target_through_forward_common_date",
            "execution_policy_outcomes": {
                "planning_25pct_adverse_half_spread_fees_v1": {
                    "data_state": "complete",
                    "net_executable_adjusted_return": 0.2,
                }
            },
        },
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    con = duckdb.connect()
    stats = load_baseline(con, path)
    assert stats["row_count"] == 2
    assert stats["selected_exit_date_count"] == 1
    assert stats["missing_selected_exit_date_count"] == 1
    assert stats["legacy_complete_payload_ignored_count"] == 1
    assert stats["state_counts"] == {
        "complete": 1,
        "partial_missing_target_through_forward_common_date": 1,
    }
    excluded = con.execute(
        "SELECT outcome_date, data_state, adjusted_return FROM baseline WHERE source_strategy_candidate_id='c2'"
    ).fetchone()
    assert excluded[0] is None
    assert excluded[1] == "partial_missing_target_through_forward_common_date"
    assert excluded[2] is None


def test_mismatch_sql_detects_numeric_null_asymmetry() -> None:
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE baseline (
            source_strategy_candidate_id VARCHAR, outcome_date DATE, data_state VARCHAR,
            adjusted_return DOUBLE, net_pnl_dollars DOUBLE, entry_exec_debit DOUBLE,
            exit_exec_value DOUBLE, fee_dollars DOUBLE
        );
        INSERT INTO baseline VALUES ('c1', DATE '2024-01-08', 'complete', NULL, 1.0, 1.0, 1.03, 2.0);
        CREATE TABLE control_planning_outcomes (
            source_strategy_candidate_id VARCHAR, structure_id VARCHAR, selected_exit_date DATE,
            data_state VARCHAR, net_executable_adjusted_return DOUBLE,
            net_pnl_per_contract_dollars DOUBLE, entry_net_executable_debit DOUBLE,
            exit_strategy_executable_value DOUBLE, round_trip_fees_per_contract_dollars DOUBLE
        );
        INSERT INTO control_planning_outcomes VALUES
        ('c1','s1',DATE '2024-01-08','complete',0.1,1.0,1.0,1.03,2.0);
        """
    )
    reason = con.execute(mismatch_sql("control")).fetchone()[-1]
    assert reason == "adjusted_return_mismatch"
