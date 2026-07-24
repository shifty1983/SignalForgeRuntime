from __future__ import annotations

from signalforge.backtesting import all_structure_prior_close_policy_economic_preflight as audit


def test_policy_contract() -> None:
    assert audit.POLICY_ID == "prior_close_c05_s2000"
    assert audit.MAX_PRIOR_CALENDAR_DAYS == 5
    assert audit.MAX_HOLDING_SHORTFALL_FRACTION == 0.20


def test_policy_eligibility() -> None:
    assert audit.policy_eligible(1, 0.20)
    assert audit.policy_eligible(5, 0.10)
    assert not audit.policy_eligible(6, 0.10)
    assert not audit.policy_eligible(5, 0.21)
    assert not audit.policy_eligible(0, 0.10)
    assert not audit.policy_eligible(None, 0.10)


def test_expected_counts() -> None:
    assert audit.EXPECTED_SELECTED_ROWS == 346_604
    assert audit.EXPECTED_SELECTED_CURRENT_CONTROLS == 6_755
    assert audit.EXPECTED_SELECTED_ALTERNATIVES == 339_849
    assert audit.EXPECTED_RESIDUAL_ROWS == 2_346_562


def test_policy_target_is_expressed_through_effective_holding_period() -> None:
    source = audit.Path(audit.__file__).read_text(encoding="utf-8")
    assert "AS holding_period_days" in source
    assert "AS target_exit_date" not in source.split("CREATE TEMP TABLE policy_structures AS", 1)[1].split(
        "connection.execute(\"DROP VIEW structures_all\")", 1
    )[0]


def test_no_unexpanded_policy_constants_in_plain_sql_strings() -> None:
    import ast

    source = audit.Path(audit.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    offenders = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "{MAX_PRIOR_CALENDAR_DAYS}" in node.value:
                offenders.append(node.lineno)
            if "{MAX_HOLDING_SHORTFALL_FRACTION}" in node.value:
                offenders.append(node.lineno)
    assert offenders == []
