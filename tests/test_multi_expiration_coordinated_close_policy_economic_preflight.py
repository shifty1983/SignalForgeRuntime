from __future__ import annotations

from signalforge.backtesting import (
    multi_expiration_coordinated_close_policy_economic_preflight as preflight,
)


def test_expected_counts_balance() -> None:
    assert (
        preflight.EXPECTED_EXACT_TARGET
        + preflight.EXPECTED_FORWARD
        + preflight.EXPECTED_PRIOR
        == preflight.EXPECTED_SELECTED_ROWS
    )
    assert (
        preflight.EXPECTED_SELECTED_ROWS
        + preflight.EXPECTED_UNRECOVERED
        == preflight.EXPECTED_MULTI_EXPIRATION_UNIVERSE
    )


def test_policy_identifier() -> None:
    assert (
        preflight.POLICY_ID
        == "multi_expiration_coordinated_close_f10_p05_s2000"
    )


def test_structure_projection_forces_close_only_geometry() -> None:
    sql = preflight.policy_structure_projection_sql(
        {
            "structure_id",
            "decision_date",
            "holding_period_days",
            "earliest_expiration",
            "latest_expiration",
        }
    )
    assert "DATE_DIFF" in sql
    assert "AS holding_period_days" in sql
    assert "AS earliest_expiration" in sql
    assert "AS latest_expiration" in sql
    assert "AS lifecycle_policy_id" in sql
    assert "AS source_lifecycle_policy_id" in sql


def test_structure_projection_appends_missing_expiration_columns() -> None:
    sql = preflight.policy_structure_projection_sql(
        {
            "structure_id",
            "decision_date",
            "holding_period_days",
        }
    )
    assert "s.* REPLACE" in sql
    assert "AS holding_period_days" in sql
    assert "AS earliest_expiration" in sql
    assert "AS latest_expiration" in sql


def test_structure_projection_replaces_existing_expiration_columns() -> None:
    sql = preflight.policy_structure_projection_sql(
        {
            "structure_id",
            "decision_date",
            "holding_period_days",
            "earliest_expiration",
            "latest_expiration",
        }
    )
    assert "s.* REPLACE(" in sql
    assert "CAST(r.earliest_expiration AS DATE) AS earliest_expiration" in sql
    assert "CAST(r.earliest_expiration AS DATE) AS latest_expiration" in sql
    assert sql.count("AS earliest_expiration") == 1
    assert sql.count("AS latest_expiration") == 1


def test_structure_projection_requires_core_columns() -> None:
    try:
        preflight.policy_structure_projection_sql(
            {"holding_period_days"}
        )
    except ValueError as error:
        assert "structure_id" in str(error)
        assert "decision_date" in str(error)
    else:
        raise AssertionError("Expected missing core columns to fail.")


def test_leg_projection_modes() -> None:
    actual = preflight.policy_leg_projection_sql(
        force_common_expiration=False
    )
    forced = preflight.policy_leg_projection_sql(
        force_common_expiration=True
    )
    assert "REPLACE" not in actual
    assert "AS expiration" in forced


def test_no_merge_or_expectancy_authorization() -> None:
    source = preflight.Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert '"multi_expiration_outcome_merge_authorized": False' in source
    assert '"expectancy_rebuild_authorized": False' in source


def test_missing_expiration_projection_binds_in_duckdb() -> None:
    import duckdb

    connection = duckdb.connect()
    connection.execute(
        """
        CREATE TABLE original_structures_all(
            structure_id VARCHAR,
            decision_date DATE,
            holding_period_days INTEGER,
            strategy VARCHAR
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE selected_policy_rows(
            structure_id VARCHAR,
            selected_close_date DATE,
            earliest_expiration DATE
        )
        """
    )
    connection.execute(
        """
        INSERT INTO original_structures_all VALUES
        ('s1','2026-01-02',10,'calendar')
        """
    )
    connection.execute(
        """
        INSERT INTO selected_policy_rows VALUES
        ('s1','2026-01-12','2026-01-20')
        """
    )
    columns = {
        row[0]
        for row in connection.execute(
            "DESCRIBE original_structures_all"
        ).fetchall()
    }
    sql = preflight.policy_structure_projection_sql(columns)
    row = connection.execute(sql).fetchone()
    names = [
        description[0]
        for description in connection.description
    ]
    connection.close()

    observed = dict(zip(names, row))
    assert observed["holding_period_days"] == 10
    assert str(observed["earliest_expiration"]) == "2026-01-20"
    assert str(observed["latest_expiration"]) == "2026-01-20"


def test_existing_expiration_projection_binds_in_duckdb() -> None:
    import duckdb

    connection = duckdb.connect()
    connection.execute(
        """
        CREATE TABLE original_structures_all(
            structure_id VARCHAR,
            decision_date DATE,
            holding_period_days INTEGER,
            earliest_expiration DATE,
            latest_expiration DATE,
            strategy VARCHAR
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE selected_policy_rows(
            structure_id VARCHAR,
            selected_close_date DATE,
            earliest_expiration DATE
        )
        """
    )
    connection.execute(
        """
        INSERT INTO original_structures_all VALUES
        ('s1','2026-01-02',10,'2026-01-20','2026-02-20','calendar')
        """
    )
    connection.execute(
        """
        INSERT INTO selected_policy_rows VALUES
        ('s1','2026-01-12','2026-01-20')
        """
    )
    columns = {
        row[0]
        for row in connection.execute(
            "DESCRIBE original_structures_all"
        ).fetchall()
    }
    sql = preflight.policy_structure_projection_sql(columns)
    cursor = connection.execute(sql)
    row = cursor.fetchone()
    names = [description[0] for description in cursor.description]
    connection.close()

    observed = dict(zip(names, row))
    assert observed["holding_period_days"] == 10
    assert str(observed["earliest_expiration"]) == "2026-01-20"
    assert str(observed["latest_expiration"]) == "2026-01-20"


def test_drop_relation_if_exists_handles_table_and_view_types() -> None:
    import duckdb

    connection = duckdb.connect()
    connection.execute("CREATE TEMP TABLE scope_table(value INTEGER)")
    connection.execute(
        "CREATE TEMP VIEW scope_view AS SELECT * FROM scope_table"
    )

    preflight._drop_relation_if_exists(connection, "scope_view")
    preflight._drop_relation_if_exists(connection, "scope_table")
    preflight._drop_relation_if_exists(connection, "missing_relation")

    remaining = connection.execute(
        """
        SELECT COUNT(*)
          FROM information_schema.tables
         WHERE table_name IN ('scope_table','scope_view')
        """
    ).fetchone()[0]
    connection.close()
    assert remaining == 0


def test_source_projection_names_do_not_collide_with_scope_prefix() -> None:
    source = preflight.Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "coordinated_source_structures" in source
    assert "coordinated_source_legs_actual" in source
    assert "coordinated_source_legs_forced" in source
    assert (
        'CREATE TEMP TABLE policy_structures AS '
        not in source
    )


def test_source_views_can_switch_after_scope_cleanup() -> None:
    import duckdb

    connection = duckdb.connect()
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_structures("
        "structure_id VARCHAR)"
    )
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_legs_actual("
        "structure_id VARCHAR)"
    )
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_legs_forced("
        "structure_id VARCHAR)"
    )
    connection.execute(
        "CREATE TEMP TABLE policy_structures(structure_id VARCHAR)"
    )
    connection.execute(
        "CREATE TEMP VIEW policy_legs AS "
        "SELECT * FROM coordinated_source_legs_actual"
    )

    preflight._replace_source_views(
        connection,
        force_common_leg_expiration=False,
    )
    connection.execute("DROP VIEW structures_all")
    connection.execute("DROP VIEW legs_all")
    preflight._drop_scope(connection, "policy")
    preflight._replace_source_views(
        connection,
        force_common_leg_expiration=True,
    )

    structure_count = connection.execute(
        "SELECT COUNT(*) FROM structures_all"
    ).fetchone()[0]
    leg_count = connection.execute(
        "SELECT COUNT(*) FROM legs_all"
    ).fetchone()[0]
    connection.close()

    assert structure_count == 0
    assert leg_count == 0


def test_projection_maps_only_parity_eligibility_policy() -> None:
    sql = preflight.policy_structure_projection_sql(
        {
            "structure_id",
            "decision_date",
            "holding_period_days",
            "lifecycle_policy_id",
        }
    )
    assert preflight.parity.POLICY_ID in sql
    assert "s.lifecycle_policy_id AS source_lifecycle_policy_id" in sql
    assert "AS lifecycle_policy_id" in sql


def test_projection_appends_policy_columns_when_source_policy_missing() -> None:
    sql = preflight.policy_structure_projection_sql(
        {
            "structure_id",
            "decision_date",
            "holding_period_days",
        }
    )
    assert preflight.parity.POLICY_ID in sql
    assert "CAST(NULL AS VARCHAR) AS source_lifecycle_policy_id" in sql


def test_diagnostic_summary_hash_is_pinned() -> None:
    assert (
        preflight.EXPECTED_DIAGNOSTIC_SUMMARY_SHA256
        == "1c2b668429a9f92e8f5f2efd97ae357a4c9fca88052e7f6b078f958f08e25877"
    )


def test_economic_validation_metrics_sql_is_formatted() -> None:
    source = preflight.Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    tail = source.split(
        "metrics_row = connection.execute(",
        1,
    )[1].lstrip()
    assert tail.startswith('f"""')
    metrics_block = tail.split('"""', 2)[1]
    assert "{sql_literal(parity.POLICY_ID)}" in metrics_block


def test_no_unexpanded_policy_placeholder_in_executable_metrics_sql() -> None:
    rendered = f"""
    SELECT COUNT(*)
      FROM policy_outcomes_enriched
     WHERE parity_eligibility_policy_id<>
           {preflight.sql_literal(preflight.parity.POLICY_ID)}
    """
    assert "{sql_literal(" not in rendered
    assert preflight.parity.POLICY_ID in rendered
