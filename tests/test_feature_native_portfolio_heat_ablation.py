from __future__ import annotations

from pathlib import Path

from signalforge.backtesting.feature_native_portfolio_heat_ablation import (
    _aggregate_scenario_id,
    _all_policy_caps_respected,
    _discover_cli_imported_builder_names,
    _evaluate_candidate,
    _invoke_trade_risk_builder,
    _load_transformed_module,
    transform_trade_risk_source,
)


def _scenario(*, equity: float, total_return: float, drawdown: float, pf: float, admissions: int, heat: float) -> dict:
    return {
        "is_ready": True,
        "blocker_count": 0,
        "candidate_trade_count": 100,
        "admitted_trade_count": admissions,
        "rejected_trade_count": 100 - admissions,
        "admitted_strategy_counts": {f"s{i}": 1 for i in range(5)},
        "admitted_holding_period_counts": {"5": 1, "10": 1, "21": 1},
        "capital": {"ending_equity": equity, "total_return": total_return},
        "performance": {"profit_factor": pf},
        "risk": {
            "max_drawdown_pct": drawdown,
            "maximum_active_position_count": 15,
            "maximum_open_positions_per_symbol": 1,
            "maximum_portfolio_heat": heat,
        },
        "contracts": {"maximum_contracts_per_trade": 25},
        "rejection_reason_counts": {},
    }


def test_transform_changes_heat_anchors_only() -> None:
    source = '''
HEAT_CAP = 0.15
TRADE_RISK = 0.015
MAX_DRAWDOWN = 0.15

def build():
    return allocator(heat_cap=0.15, risk_per_trade_pct=0.015, policy={"heat_cap": 0.15, "maximum_absolute_development_drawdown": 0.15})
'''
    transformed, count = transform_trade_risk_source(source, 0.175)
    assert count == 2
    assert "HEAT_CAP = 0.175" in transformed
    assert "heat_cap=0.175" in transformed
    assert "'heat_cap': 0.15" in transformed
    assert "TRADE_RISK = 0.015" in transformed
    assert "MAX_DRAWDOWN = 0.15" in transformed
    assert "'maximum_absolute_development_drawdown': 0.15" in transformed


def test_policy_cap_validation() -> None:
    scenario = _scenario(equity=20000, total_return=0.3, drawdown=-0.05, pf=1.5, admissions=90, heat=0.174)
    assert _all_policy_caps_respected(scenario, 0.175)
    scenario["risk"]["maximum_portfolio_heat"] = 0.176
    assert not _all_policy_caps_respected(scenario, 0.175)


def test_candidate_qualification_across_both_capitals() -> None:
    index = {}
    for capital in (15000.0, 20000.0):
        index[_aggregate_scenario_id(0.15, capital, "development_2021_2024")] = _scenario(
            equity=50000, total_return=2.0, drawdown=-0.10, pf=1.8, admissions=100, heat=0.149
        )
        index[_aggregate_scenario_id(0.175, capital, "development_2021_2024")] = _scenario(
            equity=56000, total_return=2.4, drawdown=-0.11, pf=1.75, admissions=95, heat=0.174
        )
        for year_index, segment in enumerate(("year_2021", "year_2022", "year_2023", "year_2024")):
            index[_aggregate_scenario_id(0.15, capital, segment)] = _scenario(
                equity=capital + 1000 + year_index, total_return=0.1, drawdown=-0.04, pf=1.4, admissions=20, heat=0.14
            )
            index[_aggregate_scenario_id(0.175, capital, segment)] = _scenario(
                equity=capital + 2000 + year_index, total_return=0.12, drawdown=-0.05, pf=1.5, admissions=19, heat=0.17
            )
    result = _evaluate_candidate(index, candidate_heat=0.175)
    assert result["qualifies_across_both_capital_levels"] is True
    assert result["capital_evaluations"]["15000"]["year_beat_count"] == 4


def test_scenario_id_is_stable() -> None:
    assert _aggregate_scenario_id(0.125, 15000, "full") == "heat_1250bp__15000__full"
    assert _aggregate_scenario_id(0.175, 20000, "year_2024") == "heat_1750bp__20000__year_2024"


def test_transform_supports_policy_summary_lookup_without_literal_anchor() -> None:
    source = '''
def build(position_count_summary):
    policy = position_count_summary["selected_candidate"]["policy"]
    cap = policy.get("heat_cap")
    return allocator(max_portfolio_heat_pct=cap)
'''
    transformed, count = transform_trade_risk_source(source, 0.125)
    assert count >= 1
    assert "0.125" in transformed
    namespace: dict = {"allocator": lambda **kwargs: kwargs}
    exec(compile(transformed, "<synthetic_trade_risk>", "exec"), namespace)
    result = namespace["build"]({"selected_candidate": {"policy": {"heat_cap": 0.15}}})
    assert result["max_portfolio_heat_pct"] == 0.125


def test_transform_supports_function_default_contract() -> None:
    source = '''
def build(*, max_portfolio_heat_pct=15 / 100):
    return max_portfolio_heat_pct
'''
    transformed, count = transform_trade_risk_source(source, 0.175)
    assert count == 1
    namespace: dict = {}
    exec(compile(transformed, "<synthetic_trade_risk_default>", "exec"), namespace)
    assert namespace["build"]() == 0.175


def test_transform_preserves_rejection_count_dictionary() -> None:
    source = '''
def build():
    rejection_reason_counts = {"portfolio_heat_cap": 17}
    return rejection_reason_counts["portfolio_heat_cap"]
'''
    transformed, _ = transform_trade_risk_source(source, 0.175)
    namespace: dict = {}
    exec(compile(transformed, "<synthetic_rejection_counts>", "exec"), namespace)
    assert namespace["build"]() == 17


def test_isolated_override_paths_stay_below_legacy_windows_limit(tmp_path: Path) -> None:
    # Representative repository/run prefix from the production Windows workflow.
    base = Path(r"C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\feature_native_portfolio_heat_ablation\20260718T091803Z\ablation")
    longest = base / "runs" / "heat_1250bp" / "ovr" / "ex.json"
    assert len(str(longest)) < 240


def test_discovers_exact_builder_imported_by_installed_cli(tmp_path: Path) -> None:
    source_path = tmp_path / "feature_native_trade_risk_ablation.py"
    cli_path = tmp_path / "feature_native_trade_risk_ablation_cli.py"
    source_path.write_text(
        """
def execute_feature_native_trade_risk_matrix(*, sizing_rows_path, output_dir, heat_cap=0.15):
    return {
        "scenario_index": {"synthetic": {"heat_cap": heat_cap}},
        "is_ready": True,
        "blocker_count": 0,
    }
""",
        encoding="utf-8",
    )
    cli_path.write_text(
        """
from signalforge.backtesting.feature_native_trade_risk_ablation import (
    execute_feature_native_trade_risk_matrix,
)
""",
        encoding="utf-8",
    )

    assert _discover_cli_imported_builder_names(source_path) == [
        "execute_feature_native_trade_risk_matrix"
    ]

    module, _ = _load_transformed_module(source_path, 0.175)
    output_dir = tmp_path / "out"
    supplied = {
        "sizing_rows_path": tmp_path / "rows.jsonl",
        "output_dir": output_dir,
        "heat_cap": 0.175,
    }
    summary, summary_path, invoked_name, prior_errors = _invoke_trade_risk_builder(
        module, supplied, source_path
    )
    assert invoked_name == "execute_feature_native_trade_risk_matrix"
    assert prior_errors == []
    assert summary["scenario_index"]["synthetic"]["heat_cap"] == 0.175
    assert summary_path.is_file()


def test_cli_discovery_ignores_unrelated_imports(tmp_path: Path) -> None:
    source_path = tmp_path / "feature_native_trade_risk_ablation.py"
    source_path.write_text("def actual_builder(): pass\n", encoding="utf-8")
    source_path.with_name("feature_native_trade_risk_ablation_cli.py").write_text(
        """
from pathlib import Path
from signalforge.backtesting.feature_native_trade_risk_ablation import actual_builder
from signalforge.backtesting.other_module import unrelated_builder
""",
        encoding="utf-8",
    )
    assert _discover_cli_imported_builder_names(source_path) == ["actual_builder"]
