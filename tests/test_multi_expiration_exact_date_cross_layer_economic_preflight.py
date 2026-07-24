from __future__ import annotations

from signalforge.backtesting import (
    multi_expiration_exact_date_cross_layer_economic_preflight as stage,
)


def test_expected_universe_balance() -> None:
    assert (
        stage.EXPECTED_EXACT_SAME_LAYER_ROWS
        + stage.EXPECTED_EXACT_CROSS_LAYER_ROWS
        == stage.EXPECTED_SELECTED_ROWS
    )
    assert (
        stage.EXPECTED_EXACT_CROSS_LAYER_ROWS * 2
        == stage.EXPECTED_CROSS_LAYER_LEG_ROWS
    )


def test_reference_policy_identifiers() -> None:
    assert (
        stage.REFERENCE_PROVENANCE_POLICY_ID
        == "per_leg_layer_id_priority_exact_date"
    )
    assert stage.SYNTHETIC_LAYER_ID.startswith("ZZ_")


def test_allowed_non_complete_states_are_bounded() -> None:
    assert stage.ALLOWED_NON_COMPLETE_STATES == {
        "partial_entry_midpoint_missing",
        "partial_execution_price_kind_flip",
        "partial_executable_risk_capital_missing",
    }


def test_source_hashes_are_pinned() -> None:
    assert (
        stage.EXPECTED_PROVENANCE_SUMMARY_SHA256
        == "3d2ea8f8c83e1dc2f324314eb6c0266aaa62140e28ddb411e12fa6d4d45a4467"
    )
    assert (
        stage.EXPECTED_PROVENANCE_SOURCE_SHA256
        == "6c7f19d46e10e61987e9a5453a32bebb01e063e6efe99496a078dc99a66a7598"
    )


def test_synthetic_source_is_audit_only() -> None:
    source = stage.Path(stage.__file__).read_text(encoding="utf-8")
    assert '"outcome_merge_authorized": False' in source
    assert '"expectancy_rebuild_authorized": False' in source
    assert '"profitability_used_to_select_policy": False' in source


def test_quote_schema_contract() -> None:
    source = stage.Path(stage.__file__).read_text(encoding="utf-8")
    for column in (
        "option_symbol_norm",
        "quote_date",
        "layer_id",
        "layer_type",
        "source_path",
        "bid",
        "ask",
        "mid",
    ):
        assert f'"{column}"' in source


def test_resolve_installed_quotes_valid_relation() -> None:
    import duckdb

    connection = duckdb.connect()
    connection.execute(
        """
        CREATE TABLE quotes_valid(
            option_symbol_norm VARCHAR,
            quote_date DATE,
            layer_id VARCHAR,
            layer_type VARCHAR,
            source_path VARCHAR,
            bid DOUBLE,
            ask DOUBLE,
            mid DOUBLE
        )
        """
    )
    assert stage._resolve_quotes_relation(connection) == "quotes_valid"
    assert stage._validate_quotes_schema(connection) == "quotes_valid"
    connection.close()


def test_quotes_valid_is_preferred_over_legacy_alias() -> None:
    import duckdb

    connection = duckdb.connect()
    for relation in ("quotes_all", "quotes_valid"):
        connection.execute(
            f"""
            CREATE TABLE {relation}(
                option_symbol_norm VARCHAR,
                quote_date DATE,
                layer_id VARCHAR,
                layer_type VARCHAR,
                source_path VARCHAR,
                bid DOUBLE,
                ask DOUBLE,
                mid DOUBLE
            )
            """
        )
    assert stage._resolve_quotes_relation(connection) == "quotes_valid"
    connection.close()


def test_missing_quote_relation_fails_closed() -> None:
    import duckdb

    connection = duckdb.connect()
    try:
        stage._resolve_quotes_relation(connection)
    except ValueError as error:
        assert "quotes_valid" in str(error)
        assert "quotes_all" in str(error)
    else:
        raise AssertionError("Expected missing quote source to fail.")
    finally:
        connection.close()


def test_active_quote_relation_can_be_replaced_as_view() -> None:
    import duckdb

    connection = duckdb.connect()
    connection.execute(
        """
        CREATE VIEW quotes_valid AS
        SELECT
            'ABC'::VARCHAR AS option_symbol_norm,
            DATE '2026-01-02' AS quote_date,
            'L01'::VARCHAR AS layer_id,
            'raw_or_source_raw'::VARCHAR AS layer_type,
            'source'::VARCHAR AS source_path,
            1.0::DOUBLE AS bid,
            1.2::DOUBLE AS ask,
            1.1::DOUBLE AS mid
        """
    )
    connection.execute(
        "CREATE TEMP TABLE original_quotes_materialized AS "
        "SELECT * FROM quotes_valid"
    )
    connection.execute(
        "CREATE TEMP TABLE synthetic_reference_quotes AS "
        "SELECT * REPLACE('ZZ' AS layer_id) "
        "FROM original_quotes_materialized"
    )
    stage.preflight._drop_relation_if_exists(connection, "quotes_valid")
    connection.execute(
        """
        CREATE TEMP VIEW quotes_valid AS
        SELECT * FROM original_quotes_materialized
        UNION ALL
        SELECT * FROM synthetic_reference_quotes
        """
    )
    assert connection.execute(
        "SELECT COUNT(*) FROM quotes_valid"
    ).fetchone()[0] == 2
    connection.close()
