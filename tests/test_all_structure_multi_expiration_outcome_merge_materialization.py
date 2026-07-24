from __future__ import annotations

import duckdb

from signalforge.backtesting import (
    all_structure_multi_expiration_outcome_merge_materialization as stage,
)


def test_final_state_counts_balance() -> None:
    states = stage.final_state_counts()
    assert sum(states.values()) == stage.EXPECTED_TOTAL_ROWS
    assert states == {
        "complete": 3_673_743,
        "multi_expiration_contract_only": 348_473,
        "partial_entry_midpoint_missing": 349,
        "partial_executable_risk_capital_missing": 342,
        "partial_execution_price_kind_flip": 334,
        "partial_missing_target_through_forward_common_date": 1_999_958,
    }


def test_label_source_counts_balance() -> None:
    assert (
        stage.EXPECTED_PRIOR_CLOSE_LABEL_ROWS
        + stage.EXPECTED_MULTI_EXPIRATION_LABEL_ROWS
        + stage.EXPECTED_SCHEDULED_LABEL_ROWS
        == stage.EXPECTED_TOTAL_ROWS
    )


def test_native_state_counts_balance() -> None:
    assert (
        stage.EXPECTED_NATIVE_COMPLETE
        + stage.EXPECTED_NATIVE_ENTRY_MIDPOINT_MISSING
        + stage.EXPECTED_NATIVE_RISK_MISSING
        + stage.EXPECTED_NATIVE_PRICE_KIND_FLIP
        == stage.EXPECTED_NATIVE_ROWS
    )


def test_merge_union_replaces_only_matching_ids() -> None:
    connection = duckdb.connect()
    connection.execute(
        """
        CREATE TABLE lifecycle_outcomes(
            structure_id VARCHAR,
            decision_year INTEGER,
            data_state VARCHAR,
            outcome_label_source VARCHAR,
            value INTEGER
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE native_multi_expiration_outcomes(
            structure_id VARCHAR,
            decision_year INTEGER,
            data_state VARCHAR,
            value INTEGER,
            native_field VARCHAR
        )
        """
    )
    connection.execute(
        """
        INSERT INTO lifecycle_outcomes VALUES
        ('a',2025,'complete','scheduled_close_common_date',1),
        ('b',2025,'multi_expiration_contract_only',
             'scheduled_close_common_date',2)
        """
    )
    connection.execute(
        """
        INSERT INTO native_multi_expiration_outcomes VALUES
        ('b',2025,'complete',20,'native')
        """
    )
    native_columns = stage._relation_columns(
        connection,
        "native_multi_expiration_outcomes",
    )
    rows = connection.execute(
        stage.merge_union_sql(
            native_columns=native_columns,
            decision_year=2025,
        )
        + " ORDER BY structure_id"
    ).fetchall()
    names = [
        description[0]
        for description in connection.description
    ]
    observed = [
        dict(zip(names, row))
        for row in rows
    ]
    connection.close()

    assert [row["structure_id"] for row in observed] == ["a", "b"]
    assert observed[0]["value"] == 1
    assert observed[0]["outcome_label_source"] == (
        "scheduled_close_common_date"
    )
    assert observed[1]["value"] == 20
    assert observed[1]["native_field"] == "native"
    assert observed[1]["outcome_label_source"] == (
        stage.MULTI_EXPIRATION_LABEL_SOURCE
    )


def test_native_projection_replaces_existing_label_source() -> None:
    projection = stage.native_merge_projection(
        [
            "structure_id",
            "decision_year",
            "outcome_label_source",
        ]
    )
    assert "REPLACE" in projection
    assert stage.MULTI_EXPIRATION_LABEL_SOURCE in projection


def test_summary_hashes_are_pinned() -> None:
    assert stage.EXPECTED_LIFECYCLE_SUMMARY_SHA256 == (
        "c0828f3a390d8280d81b5ea7edebd08e8e200668c05ea19245f6ec8cef004b50"
    )
    assert stage.EXPECTED_NATIVE_PARITY_SUMMARY_SHA256 == (
        "e18ae66f0be78198895582526248e056e4b1241920011bfde16890d236254cc1"
    )


def test_no_feature_or_selection_execution() -> None:
    source = stage.Path(stage.__file__).read_text(encoding="utf-8")
    assert '"expectancy_rebuilt": False' in source
    assert '"grouped_selection_run": False' in source
    assert '"canonical_mutation_policy": "none"' in source
