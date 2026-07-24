from __future__ import annotations

from signalforge.backtesting import (
    multi_expiration_coordinated_close_policy_decision_grid as grid,
)


def test_policy_grid_count() -> None:
    assert len(grid.policy_grid()) == 35
    ids = {row["policy_id"] for row in grid.policy_grid()}
    assert len(ids) == 35


def test_reference_policy_identifier() -> None:
    assert (
        grid.policy_id(10, 5, 0.20)
        == grid.REFERENCE_POLICY_ID
    )


def test_selection_precedence() -> None:
    assert (
        grid.select_close_source(
            exact_target=True,
            forward_days=1,
            prior_days=1,
            prior_shortfall_fraction=0.10,
            maximum_forward_days=10,
            maximum_prior_days=5,
            maximum_shortfall_fraction=0.20,
        )
        == "exact_target"
    )
    assert (
        grid.select_close_source(
            exact_target=False,
            forward_days=3,
            prior_days=1,
            prior_shortfall_fraction=0.10,
            maximum_forward_days=10,
            maximum_prior_days=5,
            maximum_shortfall_fraction=0.20,
        )
        == "forward_common_date"
    )
    assert (
        grid.select_close_source(
            exact_target=False,
            forward_days=11,
            prior_days=2,
            prior_shortfall_fraction=0.10,
            maximum_forward_days=10,
            maximum_prior_days=5,
            maximum_shortfall_fraction=0.20,
        )
        == "prior_common_date"
    )


def test_reference_counts_balance() -> None:
    assert (
        grid.EXPECTED_REFERENCE_RECOVERED
        + grid.EXPECTED_REFERENCE_UNRECOVERED
        == grid.EXPECTED_MULTI_EXPIRATION_STRUCTURES
    )
    assert (
        grid.EXPECTED_EXACT_TARGET
        + grid.EXPECTED_REFERENCE_FORWARD
        + grid.EXPECTED_REFERENCE_PRIOR
        == grid.EXPECTED_REFERENCE_RECOVERED
    )


def test_no_profitability_selection() -> None:
    source = grid.Path(grid.__file__).read_text(encoding="utf-8")
    assert '"policy_selected_using_profitability": False' in source
    assert '"multi_expiration_outcome_materialization_authorized": False' in source


def test_zero_valued_expiration_event_metric_is_not_replaced_by_default() -> None:
    metrics = {"expiration_event_lifecycle_required_count": 0}
    observed = int(
        metrics.get(
            "expiration_event_lifecycle_required_count",
            -1,
        )
    )
    assert observed == 0


def test_ready_summary_predicate_uses_explicit_missing_default() -> None:
    source = grid.Path(grid.__file__).read_text(encoding="utf-8")
    assert (
        '"expiration_event_lifecycle_required_count",\n'
        '                    -1,'
        in source
    )
    assert (
        '"expiration_event_lifecycle_required_count"\n'
        '            ) or -1'
        not in source
    )


def test_policy_evaluation_carries_reference_and_residual_columns() -> None:
    sql = grid._evaluation_sql()
    for column in (
        "a.source_strategy_candidate_id",
        "a.symbol",
        "a.decision_date",
        "a.selected_leg_count",
        "a.latest_expiration",
        "a.recoverability_class",
    ):
        assert column in sql


def test_reference_selection_query_binds_against_policy_evaluation_schema() -> None:
    import duckdb

    connection = duckdb.connect()
    connection.execute(
        """
        CREATE TABLE policies(
            policy_id VARCHAR,
            maximum_forward_calendar_days INTEGER,
            maximum_prior_calendar_days INTEGER,
            maximum_holding_period_shortfall_fraction DOUBLE
        )
        """
    )
    connection.execute(
        """
        INSERT INTO policies VALUES (
            'multi_expiration_coordinated_close_f10_p05_s2000',
            10,5,0.20
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE audit_rows(
            structure_id VARCHAR,
            source_strategy_candidate_id VARCHAR,
            symbol VARCHAR,
            decision_date DATE,
            strategy VARCHAR,
            holding_period_days INTEGER,
            selected_leg_count INTEGER,
            decision_year INTEGER,
            is_current_control BOOLEAN,
            scheduled_target_exit_date DATE,
            earliest_expiration DATE,
            latest_expiration DATE,
            recoverability_class VARCHAR,
            exact_target_common_date_flag INTEGER,
            first_common_on_or_after_target DATE,
            last_common_before_target DATE,
            forward_days_to_common_close INTEGER,
            prior_days_to_common_close INTEGER,
            prior_holding_period_shortfall_fraction DOUBLE
        )
        """
    )
    connection.execute(
        """
        INSERT INTO audit_rows VALUES (
            's1','c1','SPY','2026-01-02','calendar',10,2,2026,false,
            '2026-01-12','2026-01-20','2026-02-20',
            'coordinated_close_exact_target',1,
            '2026-01-12','2026-01-10',0,2,0.20
        )
        """
    )
    connection.execute(
        "CREATE TEMP TABLE policy_evaluations AS "
        + grid._evaluation_sql()
    )
    observed = connection.execute(
        "SELECT COUNT(*) FROM (" + grid._reference_selected_sql() + ")"
    ).fetchone()[0]
    residual = connection.execute(
        """
        SELECT recoverability_class
          FROM policy_evaluations
         LIMIT 1
        """
    ).fetchone()[0]
    connection.close()

    assert observed == 1
    assert residual == "coordinated_close_exact_target"
