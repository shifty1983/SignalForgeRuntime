from __future__ import annotations

import argparse
import ast
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable


DEFAULT_SOURCE_ROOT = Path("src")
DEFAULT_OUTPUT_ROOT = Path(
    "artifacts/hybrid_balanced_core_integration_audit"
)

SEARCH_TERMS = (
    "translation_blockers",
    "volume_below_minimum",
    "open_interest_below_minimum",
    "spread_above_limit",
    "contract_quantity",
    "risk_budget_dollars",
    "position_risk_dollars",
    "strategy_position_size_multiplier",
    "max_loss_per_contract",
    "estimated_total_max_loss_dollars",
    "defined_risk_width",
    "initial_limit_price",
    "entry_mid_debit_above_max_pct_of_width",
    "build_portfolio_position_sizing",
    "build_execution_translation",
    "_translate_row",
)

PRIORITY_PATH_FRAGMENTS = (
    "engines/execution",
    "engines/portfolio_construction",
    "backtesting/portfolio_position_sizing",
    "daily_core",
)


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


def text_lines(path: Path) -> list[str]:
    return path.read_text(
        encoding="utf-8-sig",
        errors="replace",
    ).splitlines()


def relative_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def ast_functions(path: Path) -> list[dict[str, Any]]:
    source = path.read_text(
        encoding="utf-8-sig",
        errors="replace",
    )
    tree = ast.parse(source, filename=str(path))
    rows: list[dict[str, Any]] = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            continue

        arguments = []

        for argument in (
            list(node.args.posonlyargs)
            + list(node.args.args)
            + list(node.args.kwonlyargs)
        ):
            arguments.append(argument.arg)

        if node.args.vararg is not None:
            arguments.append("*" + node.args.vararg.arg)

        if node.args.kwarg is not None:
            arguments.append("**" + node.args.kwarg.arg)

        rows.append(
            {
                "name": node.name,
                "lineno": node.lineno,
                "end_lineno": getattr(
                    node,
                    "end_lineno",
                    node.lineno,
                ),
                "arguments": arguments,
                "is_async": isinstance(
                    node,
                    ast.AsyncFunctionDef,
                ),
            }
        )

    return sorted(
        rows,
        key=lambda row: (
            row["lineno"],
            row["name"],
        ),
    )


def scan_file(
    path: Path,
    source_root: Path,
) -> dict[str, Any] | None:
    lines = text_lines(path)
    hits: list[dict[str, Any]] = []

    for line_number, line in enumerate(
        lines,
        start=1,
    ):
        matched_terms = [
            term
            for term in SEARCH_TERMS
            if term in line
        ]

        if not matched_terms:
            continue

        hits.append(
            {
                "line_number": line_number,
                "terms": matched_terms,
                "text": line.strip(),
            }
        )

    relative = relative_posix(
        path,
        source_root.parent,
    )

    priority = any(
        fragment in relative
        for fragment in PRIORITY_PATH_FRAGMENTS
    )

    if not hits and not priority:
        return None

    try:
        functions = ast_functions(path)
        parse_error = None
    except SyntaxError as error:
        functions = []
        parse_error = str(error)

    return {
        "path": relative,
        "priority": priority,
        "hit_count": len(hits),
        "hits": hits,
        "functions": functions,
        "parse_error": parse_error,
    }


def containing_function(
    functions: Iterable[dict[str, Any]],
    line_number: int,
) -> str | None:
    candidates = [
        function
        for function in functions
        if (
            function["lineno"]
            <= line_number
            <= function["end_lineno"]
        )
    ]

    if not candidates:
        return None

    return min(
        candidates,
        key=lambda function: (
            function["end_lineno"]
            - function["lineno"]
        ),
    )["name"]


def source_excerpt(
    path: Path,
    start: int,
    end: int,
) -> list[dict[str, Any]]:
    lines = text_lines(path)
    lower = max(start, 1)
    upper = min(end, len(lines))

    return [
        {
            "line_number": index,
            "text": lines[index - 1],
        }
        for index in range(lower, upper + 1)
    ]


def classify_role(relative_path: str) -> list[str]:
    roles: list[str] = []

    if "engines/execution" in relative_path:
        roles.append("core_execution")

    if "engines/portfolio_construction" in relative_path:
        roles.append("core_position_sizing_or_portfolio_construction")

    if "backtesting" in relative_path:
        roles.append("historical_adapter_or_replay")

    if "daily_core" in relative_path:
        roles.append("daily_runtime_orchestrator")

    if relative_path.endswith("_cli.py"):
        roles.append("cli_adapter")

    return roles


def run(args: argparse.Namespace) -> dict[str, Any]:
    repo_root = args.repo_root.resolve()
    source_root = (
        args.source_root
        if args.source_root.is_absolute()
        else repo_root / args.source_root
    ).resolve()

    if not source_root.is_dir():
        raise FileNotFoundError(
            f"Source root not found: {source_root}"
        )

    output_root = (
        args.output_root
        if args.output_root.is_absolute()
        else repo_root / args.output_root
    ).resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    scanned: list[dict[str, Any]] = []

    for path in sorted(source_root.rglob("*.py")):
        row = scan_file(
            path,
            source_root,
        )
        if row is not None:
            row["roles"] = classify_role(
                row["path"]
            )
            scanned.append(row)

    exact_files = {
        row["path"]: row
        for row in scanned
    }

    candidate_files = [
        row
        for row in scanned
        if (
            row["priority"]
            or row["hit_count"] >= 3
        )
    ]

    function_term_map: dict[
        str,
        dict[str, set[str]],
    ] = defaultdict(
        lambda: defaultdict(set)
    )

    for row in scanned:
        for hit in row["hits"]:
            function_name = containing_function(
                row["functions"],
                hit["line_number"],
            ) or "<module>"

            for term in hit["terms"]:
                function_term_map[
                    row["path"]
                ][function_name].add(term)

    ownership_candidates: list[
        dict[str, Any]
    ] = []

    for path_name, functions in (
        function_term_map.items()
    ):
        row = exact_files[path_name]

        for function_name, terms in (
            functions.items()
        ):
            score = 0

            if path_name.endswith(
                "translation_rulebook.py"
            ):
                score += 10

            if "engines/execution" in path_name:
                score += 7

            if (
                "engines/portfolio_construction"
                in path_name
            ):
                score += 7

            if (
                "position_sizing"
                in path_name
            ):
                score += 5

            if (
                "_translate_row"
                == function_name
            ):
                score += 6

            if (
                "contract_quantity"
                in terms
            ):
                score += 3

            if (
                "translation_blockers"
                in terms
            ):
                score += 3

            if (
                "risk_budget_dollars"
                in terms
            ):
                score += 3

            ownership_candidates.append(
                {
                    "path": path_name,
                    "function": function_name,
                    "terms": sorted(terms),
                    "score": score,
                    "roles": row["roles"],
                }
            )

    ownership_candidates.sort(
        key=lambda row: (
            -row["score"],
            row["path"],
            row["function"],
        )
    )

    excerpts: list[dict[str, Any]] = []

    for candidate in ownership_candidates[:20]:
        path = repo_root / candidate["path"]
        file_row = exact_files[
            candidate["path"]
        ]

        if candidate["function"] == "<module>":
            matching_hits = [
                hit
                for hit in file_row["hits"]
                if containing_function(
                    file_row["functions"],
                    hit["line_number"],
                )
                is None
            ]

            if not matching_hits:
                continue

            center = matching_hits[0][
                "line_number"
            ]
            start = center - 8
            end = center + 15
        else:
            function = next(
                function
                for function in file_row[
                    "functions"
                ]
                if function["name"]
                == candidate["function"]
            )
            start = function["lineno"]
            end = min(
                function["end_lineno"],
                function["lineno"] + 90,
            )

        excerpts.append(
            {
                **candidate,
                "excerpt": source_excerpt(
                    path,
                    start,
                    end,
                ),
            }
        )

    report = {
        "artifact_type": (
            "signalforge_hybrid_balanced_core_integration_audit"
        ),
        "is_ready": bool(
            ownership_candidates
        ),
        "repo_root": str(repo_root),
        "source_root": str(source_root),
        "search_terms": list(
            SEARCH_TERMS
        ),
        "scanned_python_file_count": len(
            list(source_root.rglob("*.py"))
        ),
        "matched_python_file_count": len(
            scanned
        ),
        "candidate_file_count": len(
            candidate_files
        ),
        "ownership_candidates": (
            ownership_candidates
        ),
        "candidate_files": candidate_files,
        "excerpts": excerpts,
        "required_policy_contract": {
            "policy_name": "hybrid_balanced",
            "clean_trade_behavior": (
                "execution-approved trades retain normal "
                "risk-based sizing"
            ),
            "recoverable_blockers": [
                "leg_*_volume_below_minimum",
                "leg_*_open_interest_below_minimum",
                "leg_*_spread_above_limit",
            ],
            "hard_blocker_behavior": (
                "all other execution blockers remain "
                "non-recoverable"
            ),
            "recovered_trade_capacity": {
                "max_contracts": 50,
                "minimum_leg_volume_fraction": 0.50,
                "minimum_leg_open_interest_fraction": 0.25,
            },
            "entry_price": (
                "configured initial_limit_price"
            ),
            "required_shared_ownership": [
                "core execution classification",
                "core capacity-aware position sizing",
                "daily runtime adapter",
                "historical replay adapter",
            ],
        },
    }

    report_path = (
        output_root
        / "signalforge_hybrid_balanced_core_integration_audit.json"
    )
    report["report_path"] = str(
        report_path
    )
    write_json(
        report_path,
        report,
    )

    print(
        "\n=== Hybrid-balanced core integration audit ==="
    )
    print(
        "matched files:",
        report["matched_python_file_count"],
    )
    print(
        "ownership candidates:",
        len(ownership_candidates),
    )

    print(
        "\n--- Highest-scoring ownership candidates ---"
    )

    for candidate in ownership_candidates[:25]:
        print(
            f"score={candidate['score']:2} "
            f"{candidate['path']}::"
            f"{candidate['function']}"
        )
        print(
            "  terms:",
            ", ".join(candidate["terms"]),
        )

    print(
        "\n--- Priority files and relevant functions ---"
    )

    for row in candidate_files:
        relevant_functions = sorted(
            {
                containing_function(
                    row["functions"],
                    hit["line_number"],
                )
                or "<module>"
                for hit in row["hits"]
            }
        )

        print(row["path"])
        print(
            "  roles:",
            ", ".join(row["roles"]) or "unclassified",
        )
        print(
            "  functions:",
            ", ".join(
                relevant_functions
            ),
        )
        print(
            "  hits:",
            row["hit_count"],
        )

    print(
        "\n--- Expected implementation ownership ---"
    )
    print(
        "1. Core execution: classify recoverable "
        "versus hard blockers."
    )
    print(
        "2. Core sizing: preserve clean-trade size; "
        "capacity-cap only recovered trades."
    )
    print(
        "3. Daily and historical paths: call the "
        "same core policy."
    )

    print("\nreport:")
    print(report_path)

    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Audit SignalForge execution and position-sizing "
            "ownership before implementing the hybrid-balanced "
            "core policy."
        )
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
    )
    parser.add_argument(
        "--source-root",
        type=Path,
        default=DEFAULT_SOURCE_ROOT,
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT,
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    report = run(args)
    return (
        0
        if report.get("is_ready") is True
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
