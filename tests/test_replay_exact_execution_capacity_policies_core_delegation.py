from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "replay_exact_execution_capacity_policies.py"
)

SPEC = importlib.util.spec_from_file_location(
    "replay_exact_execution_capacity_policies_core_delegation",
    MODULE_PATH,
)

assert SPEC is not None
assert SPEC.loader is not None

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload),
        encoding="utf-8",
    )


def test_run_delegates_policy_replays_to_position_sizing_core(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = tmp_path
    canonical_root = repo_root / "canonical"

    config_path = repo_root / "config" / "daily.json"
    base_map_path = repo_root / "config" / "base_map.json"

    resolved_rules_path = (
        canonical_root
        / "10_resolved_execution_rules_v21"
        / "signalforge_resolved_strategy_execution_rules_v21.jsonl"
    )

    selected_rows_path = (
        canonical_root
        / "23_selected_trade_sequence_pruned"
        / "signalforge_portfolio_selected_trade_sequence.jsonl"
    )

    selected_summary_path = (
        canonical_root
        / "23_selected_trade_sequence_pruned"
        / "signalforge_portfolio_selected_trade_sequence_summary.json"
    )

    manifest_path = (
        canonical_root
        / "24_position_sizing_return_bound_sensitivity"
        / "stage24_promotion_manifest.json"
    )

    write_json(
        config_path,
        {
            "input_paths": {
                "base_strategy_map": str(
                    base_map_path.relative_to(repo_root)
                )
            }
        },
    )

    write_json(base_map_path, {"strategies": {}})

    resolved_rules_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    resolved_rules_path.write_text("", encoding="utf-8")

    selected_rows_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    selected_rows_path.write_text(
        json.dumps(
            {
                "sequence_id": "sequence_1",
                "sequence_index": 1,
                "decision_date": "2021-01-01",
                "symbol": "SPY",
                "selected_strategy": "long_call",
                "portfolio_usable": True,
                "realized_return": 1.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    write_json(
        selected_summary_path,
        {
            "is_ready": True,
            "selected_trade_sequence_row_count": 1,
        },
    )

    write_json(
        manifest_path,
        {
            "is_ready": True,
            "starting_equity": 100000,
            "risk_per_trade_pct": 0.01,
            "max_trade_risk_dollars": 1000,
            "min_realized_return": -1,
        },
    )

    core_calls: list[dict[str, object]] = []

    def fake_build_from_paths(**kwargs: object) -> SimpleNamespace:
        core_calls.append(dict(kwargs))

        policy = str(kwargs["execution_capacity_policy"])
        output_dir = Path(str(kwargs["output_dir"]))
        output_dir.mkdir(parents=True, exist_ok=True)

        ending_equity = (
            300275.34
            if policy == "hybrid_balanced"
            else 275959.96
        )

        recovered_count = (
            418
            if policy == "hybrid_balanced"
            else 0
        )

        rows_path = (
            output_dir
            / "signalforge_portfolio_position_sizing_replay.jsonl"
        )

        summary_path = (
            output_dir
            / "signalforge_portfolio_position_sizing_replay_summary.json"
        )

        rows = [
            {
                "sizing_state": "sized",
                "decision_date": "2021-01-01",
                "portfolio_realization_date": "2021-01-02",
                "symbol": "SPY",
                "realized_pnl_dollars": ending_equity - 100000,
                "equity_after_trade": ending_equity,
            }
        ]

        summary = {
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "execution_capacity_policy": policy,
            "sized_trade_count": 1,
            "skipped_sequence_row_count": 0,
            "execution_capacity_recovered_trade_count": (
                recovered_count
            ),
            "capital_model": {
                "starting_equity": 100000,
                "ending_equity": ending_equity,
            },
            "paths": {
                "rows_path": str(rows_path),
                "summary_path": str(summary_path),
            },
        }

        rows_path.write_text(
            "\n".join(
                json.dumps(row)
                for row in rows
            )
            + "\n",
            encoding="utf-8",
        )

        write_json(summary_path, summary)

        return SimpleNamespace(
            rows=rows,
            summary=summary,
        )

    def legacy_replay_must_not_run(**_: object) -> object:
        raise AssertionError(
            "CLI invoked legacy run_sequential_policy_replay."
        )

    def fake_equity_builder(
        *,
        position_sizing_rows: list[dict[str, object]],
        position_sizing_summary: dict[str, object],
        output_dir: Path,
    ) -> SimpleNamespace:
        output_dir.mkdir(parents=True, exist_ok=True)

        ending_equity = float(
            position_sizing_summary["capital_model"][
                "ending_equity"
            ]
        )

        summary_path = output_dir / "equity_summary.json"

        summary = {
            "is_ready": True,
            "ending_equity": ending_equity,
            "total_return_pct": (
                ending_equity - 100000
            ) / 100000,
            "max_drawdown_pct": 0.0,
            "paths": {
                "summary_path": str(summary_path)
            },
        }

        write_json(summary_path, summary)

        return SimpleNamespace(
            rows=position_sizing_rows,
            summary=summary,
        )

    def fake_metrics_builder(
        *,
        output_dir: Path,
        **_: object,
    ) -> SimpleNamespace:
        output_dir.mkdir(parents=True, exist_ok=True)
        report_path = output_dir / "metrics.json"

        report = {
            "is_ready": True,
            "annualized_sharpe": 1.0,
            "annualized_sortino": 1.2,
            "paths": {
                "report_path": str(report_path)
            },
        }

        write_json(report_path, report)

        return SimpleNamespace(report=report)

    fake_position_sizing = SimpleNamespace(
        HISTORICAL_REPLAY_MODE="historical_replay",
        build_from_paths=fake_build_from_paths,
    )

    fake_equity = SimpleNamespace(
        build_portfolio_equity_reconstruction=(
            fake_equity_builder
        )
    )

    fake_metrics = SimpleNamespace(
        build_portfolio_metrics_report=(
            fake_metrics_builder
        )
    )

    monkeypatch.setattr(
        MODULE,
        "load_project_engines",
        lambda: (
            SimpleNamespace(),
            fake_equity,
            fake_metrics,
            fake_position_sizing,
        ),
    )

    monkeypatch.setattr(
        MODULE,
        "run_sequential_policy_replay",
        legacy_replay_must_not_run,
    )

    monkeypatch.setattr(
        MODULE,
        "compact_metrics",
        lambda report: {
            "annualized_sharpe": report.get(
                "annualized_sharpe"
            ),
            "annualized_sortino": report.get(
                "annualized_sortino"
            ),
        },
    )

    monkeypatch.setattr(
        MODULE,
        "locate_original_equity_summary",
        lambda *_: None,
    )

    args = argparse.Namespace(
        repo_root=repo_root,
        canonical_root=Path("canonical"),
        config=Path("config/daily.json"),
        output_root=Path("artifacts/replays"),
        run_dir=Path("artifacts/replays/test_run"),
        scenarios=[10],
        policies=[
            "strict_binary",
            "hybrid_balanced",
        ],
    )

    report = MODULE.run(args)

    assert report["is_ready"] is True
    assert report["promotion_performed"] is False
    assert (
        report["method"]["position_sizing_owner"]
        == (
            "signalforge.engines.portfolio_construction."
            "position_sizing.build_from_paths"
        )
    )
    assert (
        report["method"]["execution_aware_historical_replay"]
        is True
    )

    assert len(core_calls) == 2

    calls_by_policy = {
        str(call["execution_capacity_policy"]): call
        for call in core_calls
    }

    assert set(calls_by_policy) == {
        "strict_binary",
        "hybrid_balanced",
    }

    for policy, call in calls_by_policy.items():
        assert (
            call["execution_aware_historical_replay"]
            is True
        )
        assert call["mode"] == "historical_replay"
        assert call["max_realized_return"] == 10.0
        assert (
            Path(str(call["selected_trade_sequence_rows_path"]))
            == selected_rows_path
        )
        assert (
            Path(str(call["selected_trade_sequence_summary_path"]))
            == selected_summary_path
        )
        assert (
            Path(str(call["base_strategy_map_path"]))
            == base_map_path
        )
        assert (
            Path(str(call["resolved_execution_rule_rows_path"]))
            == resolved_rules_path
        )

    strict = report["matrix"]["max_return_10"][
        "strict_binary"
    ]

    hybrid = report["matrix"]["max_return_10"][
        "hybrid_balanced"
    ]

    assert strict["ending_equity"] == 275959.96
    assert strict["recovered_trade_count"] == 0

    assert hybrid["ending_equity"] == 300275.34
    assert hybrid["recovered_trade_count"] == 418
