from __future__ import annotations

import ast
import json
import tempfile
from pathlib import Path
from typing import Any

from signalforge.engines.execution.translation_rulebook import (
    build_portfolio_execution_translation_rulebook,
)
from signalforge.engines.portfolio_construction.account_state import (
    build_account_state_contract,
)
from signalforge.engines.portfolio_construction.position_sizing import (
    build_portfolio_position_sizing_replay,
)
from signalforge.engines.portfolio_construction.selected_trade_sequence import (
    build_portfolio_selected_trade_sequence,
)
from signalforge.engines.strategy_selection.grouped_ranked_selection import (
    build_grouped_ranked_strategy_selection,
)
from signalforge.workflows.daily_core_decision import _coverage_artifact


EXPECTED_IMPORT_OWNERS = {
    "signalforge.engines.alignment.regime_asset_options_alignment",
    "signalforge.engines.behavior.historical_decision_rows_core",
    "signalforge.engines.execution.translation_rulebook",
    "signalforge.engines.options_behavior.option_behavior_state",
    "signalforge.engines.portfolio_construction.account_state",
    "signalforge.engines.portfolio_construction.position_sizing",
    "signalforge.engines.portfolio_construction.selected_trade_sequence",
    "signalforge.engines.strategy_selection.expectancy",
    "signalforge.engines.strategy_selection.grouped_ranked_selection",
    "signalforge.engines.strategy_selection.leg_selection",
    "signalforge.engines.strategy_selection.strategy_candidate_rows",
    "signalforge.engines.strategy_selection.strategy_family_eligibility",
    "signalforge.options_execution.current_execution_context",
}

FORBIDDEN_CALL_NAMES = {
    "place_order",
    "submit_order",
    "send_order",
    "create_order",
    "route_order",
    "cancel_order",
    "modify_order",
}


def _source_audit(workflow_path: Path) -> dict[str, Any]:
    source = workflow_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(workflow_path))

    imported_modules: set[str] = set()
    called_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)
        elif isinstance(node, ast.Call):
            target = node.func
            if isinstance(target, ast.Name):
                called_names.add(target.id)
            elif isinstance(target, ast.Attribute):
                called_names.add(target.attr)

    missing_import_owners = sorted(EXPECTED_IMPORT_OWNERS - imported_modules)
    forbidden_calls = sorted(FORBIDDEN_CALL_NAMES & called_names)

    required_boundary_literals = {
        '"requires_manual_approval": True',
        '"live_execution_supported": False',
        '"order_submission_allowed": False',
        '"automatic_order_creation"',
        '"automatic_maintenance_actions"',
        '"automatic_defense_actions"',
    }
    missing_boundary_literals = sorted(
        value for value in required_boundary_literals if value not in source
    )

    blockers = []
    if missing_import_owners:
        blockers.append("missing_core_owner_imports")
    if forbidden_calls:
        blockers.append("forbidden_order_submission_calls")
    if missing_boundary_literals:
        blockers.append("missing_manual_paper_boundary_literals")

    return {
        "is_ready": not blockers,
        "blockers": blockers,
        "missing_core_owner_imports": missing_import_owners,
        "forbidden_order_submission_calls": forbidden_calls,
        "missing_manual_paper_boundary_literals": missing_boundary_literals,
    }


def _valid_no_trade_chain(base_strategy_map_path: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as raw_tmp:
        root = Path(raw_tmp)

        selection_rows, selection_summary = build_grouped_ranked_strategy_selection(
            expectancy_rows=[],
            decision_groups=[
                {
                    "decision_date": "2026-07-10",
                    "symbol": "SPY",
                    "decision_row_id": "2026-07-10_SPY",
                }
            ],
        )
        sequence = build_portfolio_selected_trade_sequence(
            strategy_selection_rows=selection_rows,
            strategy_selection_summary=selection_summary,
            output_dir=root / "sequence",
            mode="current_decision",
        )
        account = build_account_state_contract(
            payload={
                "account_state_id": "paper_20260710",
                "as_of_utc": "2026-07-10T21:00:00Z",
                "source": {
                    "source_type": "manual_paper",
                    "account_id": "paper",
                },
                "currency": "USD",
                "account_metrics": {
                    "net_liquidation_value": 100000.0,
                    "buying_power": 100000.0,
                    "available_funds": 100000.0,
                },
                "open_positions": [],
                "pending_orders": [],
            },
            output_dir=root / "account",
        )
        sizing = build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=sequence.rows,
            selected_trade_sequence_summary=sequence.summary,
            output_dir=root / "sizing",
            mode="current_decision",
            account_state=account.account_state,
            risk_per_trade_pct=0.01,
            max_trade_risk_dollars=1000.0,
            max_portfolio_heat_pct=0.10,
            max_new_positions=10,
        )
        translation = build_portfolio_execution_translation_rulebook(
            position_sizing_rows=sizing.rows,
            position_sizing_summary=sizing.summary,
            resolved_execution_rule_rows=[],
            base_strategy_map=json.loads(
                base_strategy_map_path.read_text(encoding="utf-8-sig")
            ),
            output_dir=root / "translation",
            mode="current_decision",
        )

    states = {
        "selection": selection_summary.get("decision_state"),
        "selected_trade_sequence": sequence.summary.get("decision_state"),
        "position_sizing": sizing.summary.get("decision_state"),
        "execution_translation": translation.summary.get("decision_state"),
    }
    expected = {name: "valid_no_trade" for name in states}
    blockers = []
    if states != expected:
        blockers.append("valid_no_trade_state_not_preserved")
    if not all(
        summary.get("is_ready") is True
        for summary in (
            selection_summary,
            sequence.summary,
            sizing.summary,
            translation.summary,
        )
    ):
        blockers.append("valid_no_trade_chain_not_ready")

    return {
        "is_ready": not blockers,
        "blockers": blockers,
        "decision_states": states,
    }


def _coverage_audit() -> dict[str, Any]:
    coverage, skips = _coverage_artifact(
        decision_date="2026-07-10",
        configured_symbols=["SPY", "ITOT", "AGG"],
        groups_by_symbol={
            "SPY": ["etf_core"],
            "ITOT": ["etf_core"],
            "AGG": ["bonds_rates"],
        },
        option_symbols={"SPY"},
        asset_symbols={"SPY", "ITOT", "AGG"},
    )
    blockers = []
    if coverage.get("decision_state") != "partial_ready":
        blockers.append("partial_option_coverage_not_ready")
    if len(skips) != 2:
        blockers.append("option_unavailable_skip_count_mismatch")
    if {
        row.get("skip_reason") for row in skips
    } != {"no_exact_date_option_contract_features"}:
        blockers.append("option_unavailable_skip_reason_mismatch")
    return {
        "is_ready": not blockers,
        "blockers": blockers,
        "coverage": coverage,
        "skip_count": len(skips),
    }


def main() -> int:
    repository_root = Path.cwd()
    workflow_path = (
        repository_root
        / "src"
        / "signalforge"
        / "workflows"
        / "daily_core_decision.py"
    )
    base_strategy_map_path = (
        repository_root
        / "config"
        / "options_execution"
        / "base_strategy_execution_map_v1.json"
    )

    for required in (workflow_path, base_strategy_map_path):
        if not required.is_file():
            raise FileNotFoundError(required)

    checks = {
        "source_ownership_and_safety": _source_audit(workflow_path),
        "valid_no_trade_current_core_chain": _valid_no_trade_chain(
            base_strategy_map_path
        ),
        "dynamic_exact_date_option_coverage": _coverage_audit(),
    }
    blockers = sorted(
        f"{name}:{reason}"
        for name, result in checks.items()
        for reason in result.get("blockers", [])
    )
    report = {
        "artifact_type": "signalforge_daily_core_decision_orchestrator_audit",
        "contract": "daily_core_decision_orchestrator_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "check_count": len(checks),
        "ready_check_count": sum(
            1 for result in checks.values() if result.get("is_ready") is True
        ),
        "checks": checks,
        "requires_manual_approval": True,
        "live_execution_supported": False,
        "order_submission_allowed": False,
    }

    print()
    print("--- daily core decision orchestrator audit ---")
    print("is_ready:", report["is_ready"])
    print("blocker_count:", report["blocker_count"])
    print("ready_check_count:", report["ready_check_count"])
    print("check_count:", report["check_count"])
    print()
    for name, result in checks.items():
        print(f"{name}: {result.get('is_ready')}")
    if blockers:
        print()
        print("--- blockers ---")
        for blocker in blockers:
            print(blocker)

    output_path = (
        repository_root
        / "artifacts"
        / "daily_core_decision_orchestrator_audit"
        / "signalforge_daily_core_decision_orchestrator_audit.json"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print()
    print("report:", output_path)
    return 0 if report["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
