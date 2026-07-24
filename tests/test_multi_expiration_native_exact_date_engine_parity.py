from __future__ import annotations

from pathlib import Path

import duckdb

from signalforge.backtesting import (
    multi_expiration_native_exact_date_engine_parity as stage,
)
from signalforge.engines.outcomes import (
    multi_expiration_exact_date_coordinated_close as engine,
)


def test_structure_projection_appends_required_fields() -> None:
    sql = engine.structure_projection_sql(
        {
            "structure_id",
            "decision_date",
            "holding_period_days",
        },
        economic_policy_id="economic_policy",
    )
    assert "AS lifecycle_policy_id" in sql
    assert "AS source_lifecycle_policy_id" in sql
    assert "AS earliest_expiration" in sql
    assert "AS latest_expiration" in sql


def test_structure_projection_binds_in_duckdb() -> None:
    connection = duckdb.connect()
    connection.execute(
        """
        CREATE TABLE core_original_structures(
            structure_id VARCHAR,
            decision_date DATE,
            holding_period_days INTEGER,
            lifecycle_policy_id VARCHAR
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE core_selected_policy_rows(
            structure_id VARCHAR,
            selected_close_date DATE,
            earliest_expiration DATE
        )
        """
    )
    connection.execute(
        """
        INSERT INTO core_original_structures VALUES
        ('s1','2026-01-02',5,'source_policy')
        """
    )
    connection.execute(
        """
        INSERT INTO core_selected_policy_rows VALUES
        ('s1','2026-01-10','2026-01-20')
        """
    )
    columns = engine.relation_columns(
        connection,
        "core_original_structures",
    )
    cursor = connection.execute(
        engine.structure_projection_sql(
            columns,
            economic_policy_id="economic_policy",
        )
    )
    row = cursor.fetchone()
    names = [description[0] for description in cursor.description]
    observed = dict(zip(names, row))
    connection.close()

    assert observed["holding_period_days"] == 8
    assert observed["lifecycle_policy_id"] == "economic_policy"
    assert observed["source_lifecycle_policy_id"] == "source_policy"
    assert str(observed["earliest_expiration"]) == "2026-01-20"
    assert str(observed["latest_expiration"]) == "2026-01-20"


def test_quote_relation_prefers_quotes_valid() -> None:
    connection = duckdb.connect()
    connection.execute("CREATE TABLE quotes_all(value INTEGER)")
    connection.execute("CREATE TABLE quotes_valid(value INTEGER)")
    assert engine.resolve_quote_relation(connection) == "quotes_valid"
    connection.close()


def test_drop_relation_handles_table_and_view() -> None:
    connection = duckdb.connect()
    connection.execute("CREATE TABLE alpha(value INTEGER)")
    engine.drop_relation_if_exists(connection, "alpha")
    connection.execute("CREATE VIEW beta AS SELECT 1 AS value")
    engine.drop_relation_if_exists(connection, "beta")
    remaining = connection.execute(
        """
        SELECT COUNT(*)
          FROM information_schema.tables
         WHERE table_name IN ('alpha','beta')
        """
    ).fetchone()[0]
    connection.close()
    assert remaining == 0


def test_outcome_comparison_sql_contains_all_fields() -> None:
    sql = stage._comparison_reason_sql(
        native_alias="n",
        shadow_alias="s",
    )
    for column in stage.STRING_COLUMNS + stage.NUMERIC_COLUMNS:
        assert column in sql


def test_lineage_comparison_sql_contains_all_fields() -> None:
    sql = stage._lineage_reason_sql(
        native_alias="n",
        shadow_alias="s",
    )
    for column in (
        stage.LINEAGE_STRING_COLUMNS
        + stage.LINEAGE_NUMERIC_COLUMNS
    ):
        assert column in sql


def test_shadow_summary_hash_is_pinned() -> None:
    assert (
        stage.EXPECTED_SHADOW_SUMMARY_SHA256
        == "7455a8eae391db5c81fb621517cf9eec9a0db518c67b2535bc7bce1ba8fc5c17"
    )


def test_merge_not_performed_by_parity_stage() -> None:
    source = stage.Path(stage.__file__).read_text(encoding="utf-8")
    assert '"outcome_merge_performed": False' in source
    assert '"expectancy_rebuilt": False' in source
    assert '"training_authorized": False' in source


def test_native_residual_classification_matches_shadow_contract() -> None:
    connection = duckdb.connect()
    connection.execute(
        """
        CREATE TABLE core_selected_policy_rows(
            structure_id VARCHAR,
            source_strategy_candidate_id VARCHAR,
            symbol VARCHAR,
            decision_date DATE,
            decision_year INTEGER,
            strategy VARCHAR,
            holding_period_days INTEGER,
            is_current_control BOOLEAN,
            close_source VARCHAR,
            selected_close_date DATE,
            earliest_expiration DATE,
            latest_expiration DATE
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE core_exact_date_layer_coverage(
            structure_id VARCHAR,
            exact_date_layer_state VARCHAR
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE native_initial_planning_outcomes(
            structure_id VARCHAR,
            selected_exit_date DATE,
            data_state VARCHAR
        )
        """
    )

    rows = [
        (
            "missing_cross",
            "exact_cross_layer_only",
            None,
            "partial_missing_target_through_forward_common_date",
        ),
        (
            "later_cross",
            "exact_cross_layer_only",
            "2026-01-11",
            "complete",
        ),
        (
            "exact_complete",
            "exact_same_layer_common",
            "2026-01-10",
            "complete",
        ),
        (
            "noncomplete_economic",
            "exact_same_layer_common",
            "2026-01-10",
            "partial_entry_midpoint_missing",
        ),
        (
            "exact_complete_missing_layer",
            "exact_date_missing_one_or_more_legs",
            "2026-01-10",
            "complete",
        ),
        (
            "other_complete",
            "exact_date_missing_one_or_more_legs",
            "2026-01-11",
            "complete",
        ),
    ]
    for structure_id, layer_state, exit_date, data_state in rows:
        connection.execute(
            """
            INSERT INTO core_selected_policy_rows VALUES
            (?, 'candidate', 'SPY', DATE '2026-01-02', 2026,
             'calendar', 8, FALSE, 'exact',
             DATE '2026-01-10', DATE '2026-01-20',
             DATE '2026-02-20')
            """,
            [structure_id],
        )
        connection.execute(
            "INSERT INTO core_exact_date_layer_coverage VALUES (?,?)",
            [structure_id, layer_state],
        )
        connection.execute(
            "INSERT INTO native_initial_planning_outcomes VALUES (?,?,?)",
            [structure_id, exit_date, data_state],
        )

    engine._create_residual_classification(
        connection,
        initial_prefix="native_initial",
    )
    observed = dict(
        connection.execute(
            """
            SELECT structure_id,prior_residual_class
              FROM core_residual_classification
            """
        ).fetchall()
    )
    connection.close()

    assert observed == {
        "missing_cross":
            "missing_same_layer_but_exact_cross_layer_available",
        "later_cross":
            "later_same_layer_after_exact_cross_layer",
        "exact_complete":
            "complete_exact_prespecified",
        "noncomplete_economic":
            "other_non_complete_execution_or_risk_state",
        "exact_complete_missing_layer":
            "complete_exact_prespecified",
        "other_complete":
            "other_complete_date_state",
    }


def test_native_residual_labels_match_pinned_shadow_vocabulary() -> None:
    source = Path(engine.__file__).read_text(encoding="utf-8")
    for value in (
        "missing_same_layer_but_exact_cross_layer_available",
        "missing_exact_quote_coverage_in_parity_source",
        "later_same_layer_after_exact_cross_layer",
        "parity_did_not_choose_available_exact_same_layer",
        "complete_exact_prespecified",
        "other_non_complete_execution_or_risk_state",
        "other_complete_date_state",
    ):
        assert value in source


def test_full_classification_delegates_to_residual_helper() -> None:
    source = Path(engine.__file__).read_text(encoding="utf-8")
    function_tail = source.split(
        "def _create_exact_date_classification(",
        1,
    )[1].split(
        "def _create_reference_cross_layer_quotes(",
        1,
    )[0]
    assert "_create_residual_classification(" in function_tail


def test_exact_selected_date_precedes_other_complete_fallback() -> None:
    source = Path(engine.__file__).read_text(encoding="utf-8")
    exact_branch = (
        "WHEN p.data_state='complete'\n"
        "                      AND p.selected_exit_date=r.selected_close_date\n"
        "                   THEN 'complete_exact_prespecified'"
    )
    fallback_branch = "ELSE 'other_complete_date_state'"
    assert exact_branch in source
    assert fallback_branch in source
    assert source.index(exact_branch) < source.index(fallback_branch)
