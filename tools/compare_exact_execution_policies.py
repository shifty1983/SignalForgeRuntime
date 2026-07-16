from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


DEFAULT_LATEST = Path(
    "artifacts/exact_execution_capacity_replays/"
    "latest_exact_execution_capacity_replays.json"
)
DEFAULT_SCENARIOS = (
    "max_return_2",
    "max_return_3",
    "max_return_5",
    "max_return_10",
)
DEFAULT_POLICIES = (
    "strict_binary",
    "hybrid_balanced",
    "hybrid_permissive",
)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(encoding="utf-8-sig")
    )
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")
    return value


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue

            value = json.loads(stripped)
            if not isinstance(value, dict):
                raise RuntimeError(
                    f"Expected an object at {path}:{line_number}"
                )
            yield value


def resolve(repo_root: Path, value: str | Path) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = repo_root / path
    return path.resolve()


def text(value: Any) -> str:
    return str(value or "").strip()


def number(value: Any) -> float:
    if value in (None, ""):
        return 0.0
    parsed = float(value)
    if not math.isfinite(parsed):
        return 0.0
    return parsed


def optional_number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def row_identity(row: Mapping[str, Any]) -> str:
    trade_key = text(row.get("trade_key"))
    if trade_key:
        return f"trade_key:{trade_key}"

    sequence_id = text(row.get("sequence_id"))
    if sequence_id:
        return f"sequence_id:{sequence_id}"

    decision_date = text(
        row.get("decision_date")
        or row.get("quote_date")
        or row.get("date")
    )
    symbol = text(
        row.get("symbol")
        or row.get("underlying_symbol")
    ).upper()
    strategy = text(
        row.get("selected_strategy")
        or row.get("strategy")
        or row.get("strategy_name")
    ).lower()

    if decision_date and symbol and strategy:
        return f"fallback:{decision_date}|{symbol}|{strategy}"

    raise RuntimeError(
        "Unable to construct a stable identity: "
        + json.dumps(dict(row), sort_keys=True, default=str)[:1000]
    )


def replay_sort_key(row: Mapping[str, Any]) -> tuple[int, str, str]:
    replay_index = row.get("replay_index")
    try:
        numeric_index = int(replay_index)
    except (TypeError, ValueError):
        numeric_index = 999999999

    return (
        numeric_index,
        text(row.get("decision_date") or "9999-12-31"),
        row_identity(row),
    )


def sized_rows(
    repo_root: Path,
    result: Mapping[str, Any],
) -> list[dict[str, Any]]:
    summary_path = resolve(
        repo_root,
        str(result["sizing_summary_path"]),
    )
    summary = read_json(summary_path)
    paths = summary.get("paths")
    if not isinstance(paths, Mapping):
        raise RuntimeError(
            f"paths missing from sizing summary: {summary_path}"
        )

    rows_path = resolve(
        repo_root,
        str(paths["rows_path"]),
    )

    rows = [
        row
        for row in iter_jsonl(rows_path)
        if text(row.get("sizing_state")).lower() == "sized"
    ]
    return sorted(rows, key=replay_sort_key)


def trade_year(row: Mapping[str, Any]) -> str:
    decision_date = text(
        row.get("decision_date")
        or row.get("quote_date")
        or row.get("date")
    )
    return decision_date[:4] if len(decision_date) >= 4 else "unknown"


def strategy_name(row: Mapping[str, Any]) -> str:
    return text(
        row.get("selected_strategy")
        or row.get("strategy")
        or row.get("strategy_name")
    ).lower() or "unknown"


def symbol_name(row: Mapping[str, Any]) -> str:
    return text(
        row.get("symbol")
        or row.get("underlying_symbol")
    ).upper() or "UNKNOWN"


def summarize_trade_group(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    pnls = [
        number(row.get("realized_pnl_dollars"))
        for row in rows
    ]
    returns = [
        value
        for row in rows
        if (
            value := optional_number(row.get("realized_return"))
        )
        is not None
    ]
    risks = [
        number(row.get("position_risk_dollars"))
        for row in rows
    ]

    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]

    return {
        "trade_count": len(rows),
        "winner_count": len(wins),
        "loser_count": len(losses),
        "win_rate": len(wins) / len(rows) if rows else None,
        "net_pnl_dollars": sum(pnls),
        "gross_profit_dollars": sum(wins),
        "gross_loss_dollars": sum(losses),
        "profit_factor": (
            sum(wins) / abs(sum(losses))
            if losses
            else None
        ),
        "average_pnl_dollars": (
            sum(pnls) / len(rows)
            if rows
            else None
        ),
        "average_realized_return": (
            sum(returns) / len(returns)
            if returns
            else None
        ),
        "total_position_risk_dollars": sum(risks),
    }


def annual_summary(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)

    for row in rows:
        groups[trade_year(row)].append(row)

    results: list[dict[str, Any]] = []

    for year, year_rows in sorted(groups.items()):
        ordered = sorted(year_rows, key=replay_sort_key)
        start_equity = number(
            ordered[0].get("equity_before_trade")
        )
        end_equity = number(
            ordered[-1].get("equity_after_trade")
        )

        peak = start_equity
        max_drawdown = 0.0

        for row in ordered:
            equity_after = number(
                row.get("equity_after_trade")
            )
            peak = max(peak, equity_after)

            if peak > 0:
                drawdown = (
                    equity_after - peak
                ) / peak
                max_drawdown = min(
                    max_drawdown,
                    drawdown,
                )

        trade_stats = summarize_trade_group(ordered)

        results.append(
            {
                "year": year,
                "starting_equity": start_equity,
                "ending_equity": end_equity,
                "annual_pnl_dollars": (
                    end_equity - start_equity
                ),
                "annual_return_pct": (
                    (end_equity / start_equity) - 1.0
                    if start_equity > 0
                    else None
                ),
                "max_drawdown_pct": max_drawdown,
                **trade_stats,
            }
        )

    return results


def grouped_summary(
    rows: Sequence[Mapping[str, Any]],
    key_function,
) -> list[dict[str, Any]]:
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)

    for row in rows:
        groups[key_function(row)].append(row)

    results = []

    for key, group_rows in groups.items():
        results.append(
            {
                "key": key,
                **summarize_trade_group(group_rows),
            }
        )

    return sorted(
        results,
        key=lambda row: (
            -number(row["net_pnl_dollars"]),
            -int(row["trade_count"]),
            str(row["key"]),
        ),
    )


def exact_uplift_attribution(
    strict_rows: Sequence[Mapping[str, Any]],
    hybrid_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    strict_index = {
        row_identity(row): row
        for row in strict_rows
    }
    hybrid_index = {
        row_identity(row): row
        for row in hybrid_rows
    }

    strict_ids = set(strict_index)
    hybrid_ids = set(hybrid_index)

    common_ids = sorted(strict_ids & hybrid_ids)
    recovered_ids = sorted(hybrid_ids - strict_ids)
    strict_only_ids = sorted(strict_ids - hybrid_ids)

    recovered_pnl = sum(
        number(
            hybrid_index[identity].get(
                "realized_pnl_dollars"
            )
        )
        for identity in recovered_ids
    )

    common_pnl_delta = sum(
        number(
            hybrid_index[identity].get(
                "realized_pnl_dollars"
            )
        )
        - number(
            strict_index[identity].get(
                "realized_pnl_dollars"
            )
        )
        for identity in common_ids
    )

    strict_only_removal_effect = -sum(
        number(
            strict_index[identity].get(
                "realized_pnl_dollars"
            )
        )
        for identity in strict_only_ids
    )

    total_uplift = (
        recovered_pnl
        + common_pnl_delta
        + strict_only_removal_effect
    )

    strict_total = sum(
        number(row.get("realized_pnl_dollars"))
        for row in strict_rows
    )
    hybrid_total = sum(
        number(row.get("realized_pnl_dollars"))
        for row in hybrid_rows
    )

    return {
        "strict_trade_count": len(strict_rows),
        "hybrid_trade_count": len(hybrid_rows),
        "common_trade_count": len(common_ids),
        "recovered_trade_count": len(recovered_ids),
        "strict_only_trade_count": len(strict_only_ids),
        "recovered_trade_pnl_dollars": recovered_pnl,
        "common_trade_pnl_delta_dollars": common_pnl_delta,
        "strict_only_removal_effect_dollars": (
            strict_only_removal_effect
        ),
        "total_uplift_dollars": total_uplift,
        "actual_total_pnl_difference_dollars": (
            hybrid_total - strict_total
        ),
        "reconciliation_error_dollars": (
            hybrid_total
            - strict_total
            - total_uplift
        ),
        "common_ids": common_ids,
        "recovered_ids": recovered_ids,
        "strict_only_ids": strict_only_ids,
        "strict_index": strict_index,
        "hybrid_index": hybrid_index,
    }


def attribution_by_dimension(
    attribution: Mapping[str, Any],
    key_function,
) -> list[dict[str, Any]]:
    strict_index = attribution["strict_index"]
    hybrid_index = attribution["hybrid_index"]

    groups: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {
            "recovered_trade_count": 0,
            "recovered_trade_pnl_dollars": 0.0,
            "common_trade_count": 0,
            "common_trade_pnl_delta_dollars": 0.0,
            "strict_only_trade_count": 0,
            "strict_only_removal_effect_dollars": 0.0,
        }
    )

    for identity in attribution["recovered_ids"]:
        row = hybrid_index[identity]
        key = key_function(row)
        groups[key]["recovered_trade_count"] += 1
        groups[key]["recovered_trade_pnl_dollars"] += number(
            row.get("realized_pnl_dollars")
        )

    for identity in attribution["common_ids"]:
        strict_row = strict_index[identity]
        hybrid_row = hybrid_index[identity]
        key = key_function(hybrid_row)
        groups[key]["common_trade_count"] += 1
        groups[key]["common_trade_pnl_delta_dollars"] += (
            number(hybrid_row.get("realized_pnl_dollars"))
            - number(strict_row.get("realized_pnl_dollars"))
        )

    for identity in attribution["strict_only_ids"]:
        row = strict_index[identity]
        key = key_function(row)
        groups[key]["strict_only_trade_count"] += 1
        groups[key]["strict_only_removal_effect_dollars"] += -number(
            row.get("realized_pnl_dollars")
        )

    results = []

    for key, values in groups.items():
        component_total = (
            number(values["recovered_trade_pnl_dollars"])
            + number(values["common_trade_pnl_delta_dollars"])
            + number(
                values[
                    "strict_only_removal_effect_dollars"
                ]
            )
        )

        results.append(
            {
                "key": key,
                **values,
                "total_uplift_component_dollars": (
                    component_total
                ),
            }
        )

    return sorted(
        results,
        key=lambda row: (
            -number(
                row["total_uplift_component_dollars"]
            ),
            str(row["key"]),
        ),
    )


def write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    if not rows:
        path.write_text("", encoding="utf-8")
        return

    fieldnames: list[str] = []
    seen: set[str] = set()

    for row in rows:
        for field in row:
            if field not in seen:
                seen.add(field)
                fieldnames.append(field)

    with path.open(
        "w",
        newline="",
        encoding="utf-8",
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fieldnames,
        )
        writer.writeheader()
        writer.writerows(rows)


def fmt_money(value: Any) -> str:
    parsed = optional_number(value)
    return f"${parsed:,.2f}" if parsed is not None else "n/a"


def fmt_pct(value: Any) -> str:
    parsed = optional_number(value)
    return f"{parsed:.2%}" if parsed is not None else "n/a"


def fmt_ratio(value: Any) -> str:
    parsed = optional_number(value)
    return f"{parsed:.3f}" if parsed is not None else "n/a"


def run(args: argparse.Namespace) -> dict[str, Any]:
    repo_root = args.repo_root.resolve()
    latest_path = resolve(repo_root, args.latest)

    latest = read_json(latest_path)
    summary_path = resolve(
        repo_root,
        str(latest["summary_path"]),
    )
    summary = read_json(summary_path)

    matrix = summary.get("matrix")
    if not isinstance(matrix, Mapping):
        raise RuntimeError(
            f"matrix missing from replay summary: {summary_path}"
        )

    output_dir = (
        resolve(repo_root, args.output_dir)
        if args.output_dir is not None
        else summary_path.parent / "policy_comparison"
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    scenario_names = list(args.scenarios)
    policy_names = list(args.policies)

    for scenario_name in scenario_names:
        scenario_matrix = matrix.get(scenario_name)
        if not isinstance(scenario_matrix, Mapping):
            raise RuntimeError(
                f"Scenario missing from replay matrix: {scenario_name}"
            )

        for policy_name in policy_names:
            if policy_name not in scenario_matrix:
                raise RuntimeError(
                    f"Policy {policy_name} missing from {scenario_name}. "
                    "Run the exact replay with all requested policies first."
                )

    loaded_rows: dict[
        str,
        dict[str, list[dict[str, Any]]],
    ] = {}
    overall_rows: list[dict[str, Any]] = []
    annual_rows: list[dict[str, Any]] = []
    strategy_rows: list[dict[str, Any]] = []
    attribution_rows: list[dict[str, Any]] = []
    attribution_detail: dict[str, Any] = {}

    for scenario_name in scenario_names:
        loaded_rows[scenario_name] = {}

        for policy_name in policy_names:
            result = matrix[scenario_name][policy_name]
            rows = sized_rows(repo_root, result)
            loaded_rows[scenario_name][policy_name] = rows

            metrics = result.get("metrics")
            metrics = (
                metrics
                if isinstance(metrics, Mapping)
                else {}
            )

            overall_rows.append(
                {
                    "scenario": scenario_name,
                    "policy": policy_name,
                    "trade_count": len(rows),
                    "ending_equity": result.get(
                        "ending_equity"
                    ),
                    "total_return_pct": result.get(
                        "total_return_pct"
                    ),
                    "max_drawdown_pct": result.get(
                        "max_drawdown_pct"
                    ),
                    "annualized_sharpe": metrics.get(
                        "annualized_sharpe"
                    ),
                    "annualized_sortino": metrics.get(
                        "annualized_sortino"
                    ),
                    "profit_factor": metrics.get(
                        "profit_factor"
                    ),
                    "win_rate": metrics.get("win_rate"),
                }
            )

            for annual in annual_summary(rows):
                annual_rows.append(
                    {
                        "scenario": scenario_name,
                        "policy": policy_name,
                        **annual,
                    }
                )

            for strategy in grouped_summary(
                rows,
                strategy_name,
            ):
                strategy_rows.append(
                    {
                        "scenario": scenario_name,
                        "policy": policy_name,
                        "strategy": strategy.pop("key"),
                        **strategy,
                    }
                )

        strict_rows = loaded_rows[scenario_name][
            "strict_binary"
        ]

        for hybrid_policy in (
            "hybrid_balanced",
            "hybrid_permissive",
        ):
            if hybrid_policy not in loaded_rows[
                scenario_name
            ]:
                continue

            attribution = exact_uplift_attribution(
                strict_rows,
                loaded_rows[scenario_name][
                    hybrid_policy
                ],
            )

            public_attribution = {
                field: value
                for field, value in attribution.items()
                if field
                not in {
                    "common_ids",
                    "recovered_ids",
                    "strict_only_ids",
                    "strict_index",
                    "hybrid_index",
                }
            }

            attribution_detail.setdefault(
                scenario_name,
                {},
            )[hybrid_policy] = {
                "overall": public_attribution,
                "by_year": attribution_by_dimension(
                    attribution,
                    trade_year,
                ),
                "by_strategy": attribution_by_dimension(
                    attribution,
                    strategy_name,
                ),
                "by_symbol": attribution_by_dimension(
                    attribution,
                    symbol_name,
                ),
            }

            attribution_rows.append(
                {
                    "scenario": scenario_name,
                    "hybrid_policy": hybrid_policy,
                    **public_attribution,
                }
            )

    detailed_scenario = args.detailed_scenario

    print(
        "\n=== Strict versus hybrid policy comparison ==="
    )
    print(
        "scenario       strict equity   balanced equity   "
        "balanced uplift   permissive equity   permissive uplift"
    )

    overall_index = {
        (row["scenario"], row["policy"]): row
        for row in overall_rows
    }

    for scenario_name in scenario_names:
        strict = overall_index[
            (scenario_name, "strict_binary")
        ]
        balanced = overall_index[
            (scenario_name, "hybrid_balanced")
        ]
        permissive = overall_index[
            (scenario_name, "hybrid_permissive")
        ]

        strict_equity = number(
            strict["ending_equity"]
        )
        balanced_equity = number(
            balanced["ending_equity"]
        )
        permissive_equity = number(
            permissive["ending_equity"]
        )

        print(
            f"{scenario_name:14} "
            f"{fmt_money(strict_equity):>14} "
            f"{fmt_money(balanced_equity):>17} "
            f"{fmt_money(balanced_equity - strict_equity):>17} "
            f"{fmt_money(permissive_equity):>19} "
            f"{fmt_money(permissive_equity - strict_equity):>19}"
        )

    print(
        f"\n=== Exact uplift attribution: "
        f"{detailed_scenario} ==="
    )
    print(
        "policy                 recovered trades   recovered P&L   "
        "common-trade delta   strict-only effect   total uplift"
    )

    for hybrid_policy in (
        "hybrid_balanced",
        "hybrid_permissive",
    ):
        detail = attribution_detail[
            detailed_scenario
        ][hybrid_policy]["overall"]

        print(
            f"{hybrid_policy:22} "
            f"{detail['recovered_trade_count']:16} "
            f"{fmt_money(detail['recovered_trade_pnl_dollars']):>15} "
            f"{fmt_money(detail['common_trade_pnl_delta_dollars']):>20} "
            f"{fmt_money(detail['strict_only_removal_effect_dollars']):>20} "
            f"{fmt_money(detail['total_uplift_dollars']):>14}"
        )

    print(
        f"\n=== Year-by-year policy comparison: "
        f"{detailed_scenario} ==="
    )
    print(
        "year   policy                 trades   annual P&L   "
        "annual return   max DD   ending equity"
    )

    for row in sorted(
        (
            row
            for row in annual_rows
            if row["scenario"] == detailed_scenario
        ),
        key=lambda item: (
            item["year"],
            policy_names.index(item["policy"]),
        ),
    ):
        print(
            f"{row['year']:6} "
            f"{row['policy']:22} "
            f"{row['trade_count']:6} "
            f"{fmt_money(row['annual_pnl_dollars']):>12} "
            f"{fmt_pct(row['annual_return_pct']):>13} "
            f"{fmt_pct(row['max_drawdown_pct']):>8} "
            f"{fmt_money(row['ending_equity']):>14}"
        )

    for hybrid_policy in (
        "hybrid_balanced",
        "hybrid_permissive",
    ):
        print(
            f"\n--- Annual uplift attribution: "
            f"{hybrid_policy} ---"
        )
        print(
            "year   recovered trades   recovered P&L   "
            "common delta   total uplift"
        )

        for row in sorted(
            attribution_detail[
                detailed_scenario
            ][hybrid_policy]["by_year"],
            key=lambda item: item["key"],
        ):
            print(
                f"{row['key']:6} "
                f"{row['recovered_trade_count']:16} "
                f"{fmt_money(row['recovered_trade_pnl_dollars']):>15} "
                f"{fmt_money(row['common_trade_pnl_delta_dollars']):>14} "
                f"{fmt_money(row['total_uplift_component_dollars']):>14}"
            )

    print(
        f"\n=== Strategy comparison: "
        f"{detailed_scenario} ==="
    )
    print(
        "strategy                       policy                 "
        "trades      net P&L   win rate   profit factor"
    )

    relevant_strategy_rows = [
        row
        for row in strategy_rows
        if row["scenario"] == detailed_scenario
    ]

    strategy_names = sorted(
        {
            row["strategy"]
            for row in relevant_strategy_rows
        },
        key=lambda strategy: -max(
            number(row["net_pnl_dollars"])
            for row in relevant_strategy_rows
            if row["strategy"] == strategy
        ),
    )

    strategy_index = {
        (row["strategy"], row["policy"]): row
        for row in relevant_strategy_rows
    }

    for strategy in strategy_names:
        for policy in policy_names:
            row = strategy_index.get(
                (strategy, policy)
            )
            if row is None:
                continue

            print(
                f"{strategy:30} "
                f"{policy:22} "
                f"{row['trade_count']:6} "
                f"{fmt_money(row['net_pnl_dollars']):>12} "
                f"{fmt_pct(row['win_rate']):>10} "
                f"{fmt_ratio(row['profit_factor']):>15}"
            )

    for hybrid_policy in (
        "hybrid_balanced",
        "hybrid_permissive",
    ):
        print(
            f"\n--- Strategy uplift attribution: "
            f"{hybrid_policy} ---"
        )
        print(
            "strategy                       recovered   "
            "recovered P&L   common delta   total uplift"
        )

        for row in attribution_detail[
            detailed_scenario
        ][hybrid_policy]["by_strategy"]:
            print(
                f"{row['key']:30} "
                f"{row['recovered_trade_count']:9} "
                f"{fmt_money(row['recovered_trade_pnl_dollars']):>15} "
                f"{fmt_money(row['common_trade_pnl_delta_dollars']):>14} "
                f"{fmt_money(row['total_uplift_component_dollars']):>14}"
            )

    print(
        f"\n=== Recovered-trade symbol concentration: "
        f"{detailed_scenario} ==="
    )

    for hybrid_policy in (
        "hybrid_balanced",
        "hybrid_permissive",
    ):
        print(f"\n{hybrid_policy}")

        symbol_rows = attribution_detail[
            detailed_scenario
        ][hybrid_policy]["by_symbol"]

        positive_recovered_total = sum(
            max(
                number(
                    row[
                        "recovered_trade_pnl_dollars"
                    ]
                ),
                0.0,
            )
            for row in symbol_rows
        )

        top_rows = sorted(
            symbol_rows,
            key=lambda row: -number(
                row[
                    "recovered_trade_pnl_dollars"
                ]
            ),
        )[:15]

        top_five_pnl = sum(
            max(
                number(
                    row[
                        "recovered_trade_pnl_dollars"
                    ]
                ),
                0.0,
            )
            for row in top_rows[:5]
        )

        print(
            "top-five positive recovered-P&L share:",
            (
                f"{top_five_pnl / positive_recovered_total:.2%}"
                if positive_recovered_total > 0
                else "n/a"
            ),
        )

        for row in top_rows:
            print(
                f"{row['key']:7} "
                f"recovered={row['recovered_trade_count']:4} "
                f"recovered_pnl={fmt_money(row['recovered_trade_pnl_dollars']):>12} "
                f"common_delta={fmt_money(row['common_trade_pnl_delta_dollars']):>12} "
                f"total={fmt_money(row['total_uplift_component_dollars']):>12}"
            )

    write_csv(
        output_dir / "policy_overall_comparison.csv",
        overall_rows,
    )
    write_csv(
        output_dir / "policy_year_comparison.csv",
        annual_rows,
    )
    write_csv(
        output_dir / "policy_strategy_comparison.csv",
        strategy_rows,
    )
    write_csv(
        output_dir / "policy_exact_uplift_attribution.csv",
        attribution_rows,
    )

    report = {
        "artifact_type": (
            "signalforge_exact_execution_policy_comparison"
        ),
        "source_replay_summary": str(summary_path),
        "output_dir": str(output_dir),
        "scenarios": scenario_names,
        "policies": policy_names,
        "detailed_scenario": detailed_scenario,
        "overall_comparison": overall_rows,
        "annual_comparison": annual_rows,
        "strategy_comparison": strategy_rows,
        "uplift_attribution": attribution_detail,
        "conclusions_supported_by_report": [
            (
                "Whether hybrid uplift is direct recovered-trade P&L "
                "or indirect compounding on common trades."
            ),
            (
                "Whether improvement persists year by year."
            ),
            (
                "Which strategy families generate the improvement."
            ),
            (
                "Whether recovered P&L is concentrated in a small "
                "set of symbols."
            ),
        ],
    }

    report_path = (
        output_dir
        / "signalforge_exact_execution_policy_comparison.json"
    )
    report["report_path"] = str(report_path)
    write_json(report_path, report)

    print("\nreport:")
    print(report_path.resolve())
    print("\nCSV directory:")
    print(output_dir.resolve())

    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Compare strict binary, hybrid balanced, and hybrid "
            "permissive exact execution replays by year, strategy, "
            "symbol, and exact uplift source."
        )
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
    )
    parser.add_argument(
        "--latest",
        type=Path,
        default=DEFAULT_LATEST,
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
    )
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=list(DEFAULT_SCENARIOS),
    )
    parser.add_argument(
        "--policies",
        nargs="+",
        default=list(DEFAULT_POLICIES),
    )
    parser.add_argument(
        "--detailed-scenario",
        default="max_return_10",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
