from __future__ import annotations

from signalforge.backtesting import (
    multi_expiration_lifecycle_recoverability_audit as audit,
)


def test_target_relation_classification() -> None:
    assert (
        audit.classify_target_relation(
            "2026-01-10", "2026-01-15", "2026-02-15"
        )
        == "scheduled_before_earliest_expiration"
    )
    assert (
        audit.classify_target_relation(
            "2026-01-15", "2026-01-15", "2026-02-15"
        )
        == "scheduled_on_earliest_expiration"
    )
    assert (
        audit.classify_target_relation(
            "2026-01-20", "2026-01-15", "2026-02-15"
        )
        == "scheduled_between_expirations"
    )
    assert (
        audit.classify_target_relation(
            "2026-02-15", "2026-01-15", "2026-02-15"
        )
        == "scheduled_on_latest_expiration"
    )


def test_policy_constants() -> None:
    assert audit.STANDARD_FORWARD_DAYS == 10
    assert audit.BOUNDED_PRIOR_DAYS == 5
    assert audit.BOUNDED_PRIOR_SHORTFALL_FRACTION == 0.20


def test_expected_universe_contract() -> None:
    assert audit.EXPECTED_TOTAL_STRUCTURES == 6_023_199
    assert audit.EXPECTED_TOTAL_LEGS == 17_596_253
    assert audit.EXPECTED_MULTI_EXPIRATION_STRUCTURES == 1_087_756


def test_identifier_quoting() -> None:
    assert audit.quote_identifier("alpha") == '"alpha"'
    assert audit.quote_identifier('a"b') == '"a""b"'


def test_no_outcome_materialization_authorization_in_audit() -> None:
    source = audit.Path(audit.__file__).read_text(encoding="utf-8")
    assert '"multi_expiration_outcome_materialization_authorized": False' in source
    assert '"expectancy_rebuild_authorized": False' in source
