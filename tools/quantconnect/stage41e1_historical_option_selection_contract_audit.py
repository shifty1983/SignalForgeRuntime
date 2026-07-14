from __future__ import annotations

import argparse
import ast
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


DEFAULT_CANONICAL = Path(
    "data/canonical/signalforge_pipeline/"
    "00_qc_source_root/source_raw/options_data/"
    "signalforge_option_contract_execution_features_v21.jsonl"
)

DEFAULT_OUTPUT_DIR = Path(
    "artifacts/stage41e1_historical_option_selection_contract_audit"
)

HISTORICAL_END_DATE = "2026-05-31"
SMOKE_DATE = "2026-07-09"

POLICY_SOURCE_PATHS = [
    Path(
        "tools/quantconnect/"
        "signalforge_option_quote_backfill_algorithm_template.py"
    ),
    Path(
        "src/signalforge/data/"
        "qc_option_quote_backfill_batch_cli.py"
    ),
    Path(
        "src/signalforge/data/"
        "qc_canonical_backfill_code_safe_batch_cli.py"
    ),
    Path(
        "src/signalforge/data/"
        "qc_canonical_backfill_rest_runner_cli.py"
    ),
    Path(
        "tools/quantconnect/"
        "signalforge_canonical_options_backfill_"
        "multi_research_export_bridge.py"
    ),
    Path(
        "tools/quantconnect/"
        "signalforge_canonical_options_backfill_"
        "research_export_bridge.py"
    ),
    Path(
        "tools/quantconnect/"
        "signalforge_daily_eod_delta_export_algorithm_template.py"
    ),
    Path(
        "src/signalforge/options_execution/"
        "option_contract_execution_features_v21.py"
    ),
]

POLICY_PATTERN = re.compile(
    r"max[_-]?contracts|"
    r"max[_-]?symbol[_-]?date[_-]?requests|"
    r"contract.{0,30}limit|"
    r"limit.{0,30}contract|"
    r"option.{0,20}history|"
    r"history\(|"
    r"strike|"
    r"expiration|"
    r"\bdte\b|"
    r"delta|"
    r"moneyness|"
    r"nearest|"
    r"rank|"
    r"select|"
    r"request|"
    r"candidate|"
    r"option_symbol",
    re.IGNORECASE,
)


def percentile(
    sorted_values: list[int],
    percentile_value: float,
) -> float | None:
    if not sorted_values:
        return None

    if len(sorted_values) == 1:
        return float(sorted_values[0])

    position = (
        len(sorted_values) - 1
    ) * percentile_value

    lower_index = math.floor(position)
    upper_index = math.ceil(position)

    if lower_index == upper_index:
        return float(
            sorted_values[lower_index]
        )

    lower_value = sorted_values[
        lower_index
    ]

    upper_value = sorted_values[
        upper_index
    ]

    fraction = position - lower_index

    return (
        lower_value
        + (
            upper_value
            - lower_value
        )
        * fraction
    )


def distribution(
    values,
) -> dict[str, Any]:
    values = sorted(
        int(value)
        for value in values
    )

    if not values:
        return {
            "count": 0,
            "minimum": None,
            "p25": None,
            "median": None,
            "p75": None,
            "p90": None,
            "p95": None,
            "p99": None,
            "maximum": None,
            "mean": None,
        }

    return {
        "count": len(values),
        "minimum": values[0],
        "p25": percentile(
            values,
            0.25,
        ),
        "median": percentile(
            values,
            0.50,
        ),
        "p75": percentile(
            values,
            0.75,
        ),
        "p90": percentile(
            values,
            0.90,
        ),
        "p95": percentile(
            values,
            0.95,
        ),
        "p99": percentile(
            values,
            0.99,
        ),
        "maximum": values[-1],
        "mean": (
            sum(values) / len(values)
        ),
    }


def dte_bucket(
    value: Any,
) -> str:
    try:
        dte = int(value)
    except (TypeError, ValueError):
        return "unknown"

    if dte <= 0:
        return "000"
    if dte <= 7:
        return "001_007"
    if dte <= 21:
        return "008_021"
    if dte <= 45:
        return "022_045"
    if dte <= 75:
        return "046_075"
    if dte <= 120:
        return "076_120"
    return "121_plus"


def delta_bucket(
    value: Any,
) -> str:
    try:
        delta = abs(float(value))
    except (TypeError, ValueError):
        return "unknown"

    if delta < 0.10:
        return "000_009"
    if delta < 0.20:
        return "010_019"
    if delta < 0.30:
        return "020_029"
    if delta < 0.40:
        return "030_039"
    if delta < 0.50:
        return "040_049"
    if delta < 0.60:
        return "050_059"
    if delta < 0.70:
        return "060_069"
    if delta < 0.80:
        return "070_079"
    if delta < 0.90:
        return "080_089"
    return "090_100"


def safe_ratio(
    numerator: float | int,
    denominator: float | int | None,
) -> float | None:
    if denominator in (
        None,
        0,
        0.0,
    ):
        return None

    return (
        float(numerator)
        / float(denominator)
    )


def get_argparse_arguments(
    tree: ast.AST,
) -> list[str]:
    arguments = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            ast.Call,
        ):
            continue

        function = node.func

        if not isinstance(
            function,
            ast.Attribute,
        ):
            continue

        if function.attr != "add_argument":
            continue

        for argument in node.args:
            if (
                isinstance(
                    argument,
                    ast.Constant,
                )
                and isinstance(
                    argument.value,
                    str,
                )
            ):
                arguments.append(
                    argument.value
                )

    return sorted(
        set(arguments)
    )


def inspect_policy_sources() -> list[
    dict[str, Any]
]:
    reports = []

    for path in POLICY_SOURCE_PATHS:
        if not path.exists():
            reports.append({
                "path": str(path),
                "exists": False,
                "functions": [],
                "argparse_arguments": [],
                "policy_hits": [],
            })
            continue

        try:
            text = path.read_text(
                encoding="utf-8"
            )
        except UnicodeDecodeError:
            text = path.read_text(
                encoding="utf-8-sig"
            )

        lines = text.splitlines()

        try:
            tree = ast.parse(
                text,
                filename=str(path),
            )

            functions = sorted({
                node.name
                for node in ast.walk(tree)
                if isinstance(
                    node,
                    (
                        ast.FunctionDef,
                        ast.AsyncFunctionDef,
                    ),
                )
            })

            argparse_arguments = (
                get_argparse_arguments(tree)
            )

        except SyntaxError as exc:
            functions = []
            argparse_arguments = []

            reports.append({
                "path": str(path),
                "exists": True,
                "syntax_error": str(exc),
                "functions": [],
                "argparse_arguments": [],
                "policy_hits": [],
            })
            continue

        hits = []

        for index, line in enumerate(
            lines,
            start=1,
        ):
            if not POLICY_PATTERN.search(
                line
            ):
                continue

            context_start = max(
                1,
                index - 2,
            )

            context_end = min(
                len(lines),
                index + 2,
            )

            context = [
                {
                    "line_number": line_number,
                    "line": lines[
                        line_number - 1
                    ].rstrip(),
                }
                for line_number in range(
                    context_start,
                    context_end + 1,
                )
            ]

            hits.append({
                "line_number": index,
                "line": line.strip(),
                "context": context,
            })

        reports.append({
            "path": str(path),
            "exists": True,
            "size_bytes": path.stat().st_size,
            "functions": functions,
            "argparse_arguments": (
                argparse_arguments
            ),
            "policy_hit_count": len(
                hits
            ),
            "policy_hits": hits[:250],
        })

    return reports


def audit_canonical(
    canonical_path: Path,
) -> dict[str, Any]:
    total_rows = 0
    malformed_key_rows = 0

    all_symbols = set()
    all_dates = set()

    historical_rows = 0
    historical_symbols = set()
    historical_dates = set()

    post_cutoff_rows = 0
    smoke_rows = 0

    historical_symbol_date_counts = Counter()
    historical_date_counts = Counter()
    historical_date_symbols = defaultdict(set)

    spy_historical_date_counts = Counter()
    spy_historical_expirations = defaultdict(set)

    smoke_symbol_date_counts = Counter()
    smoke_expirations = defaultdict(set)

    historical_dte_counts = Counter()
    historical_delta_counts = Counter()
    historical_liquidity_counts = Counter()
    historical_right_counts = Counter()

    smoke_dte_counts = Counter()
    smoke_delta_counts = Counter()
    smoke_liquidity_counts = Counter()
    smoke_right_counts = Counter()

    with canonical_path.open(
        "r",
        encoding="utf-8-sig",
    ) as handle:
        for line_number, line in enumerate(
            handle,
            start=1,
        ):
            line = line.strip()

            if not line:
                continue

            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    "Canonical JSON parse failure "
                    f"at line {line_number}: {exc}"
                ) from exc

            total_rows += 1

            quote_date = str(
                row.get("quote_date")
                or ""
            )

            symbol = str(
                row.get("underlying_symbol")
                or ""
            )

            option_symbol = str(
                row.get("option_symbol")
                or ""
            )

            if (
                not quote_date
                or not symbol
                or not option_symbol
            ):
                malformed_key_rows += 1
                continue

            all_symbols.add(symbol)
            all_dates.add(quote_date)

            key = (
                quote_date,
                symbol,
            )

            if quote_date <= HISTORICAL_END_DATE:
                historical_rows += 1
                historical_symbols.add(symbol)
                historical_dates.add(
                    quote_date
                )

                historical_symbol_date_counts[
                    key
                ] += 1

                historical_date_counts[
                    quote_date
                ] += 1

                historical_date_symbols[
                    quote_date
                ].add(symbol)

                historical_dte_counts[
                    dte_bucket(
                        row.get("dte")
                    )
                ] += 1

                historical_delta_counts[
                    delta_bucket(
                        row.get("abs_delta")
                    )
                ] += 1

                historical_liquidity_counts[
                    str(
                        row.get(
                            "liquidity_tier"
                        )
                        or "unknown"
                    )
                ] += 1

                historical_right_counts[
                    str(
                        row.get("right")
                        or "unknown"
                    )
                ] += 1

                if symbol == "SPY":
                    spy_historical_date_counts[
                        quote_date
                    ] += 1

                    expiration = row.get(
                        "expiration"
                    )

                    if expiration:
                        spy_historical_expirations[
                            quote_date
                        ].add(
                            str(expiration)
                        )

            else:
                post_cutoff_rows += 1

            if quote_date == SMOKE_DATE:
                smoke_rows += 1

                smoke_symbol_date_counts[
                    key
                ] += 1

                expiration = row.get(
                    "expiration"
                )

                if expiration:
                    smoke_expirations[
                        key
                    ].add(
                        str(expiration)
                    )

                smoke_dte_counts[
                    dte_bucket(
                        row.get("dte")
                    )
                ] += 1

                smoke_delta_counts[
                    delta_bucket(
                        row.get("abs_delta")
                    )
                ] += 1

                smoke_liquidity_counts[
                    str(
                        row.get(
                            "liquidity_tier"
                        )
                        or "unknown"
                    )
                ] += 1

                smoke_right_counts[
                    str(
                        row.get("right")
                        or "unknown"
                    )
                ] += 1

    historical_counts = list(
        historical_symbol_date_counts.values()
    )

    spy_counts = list(
        spy_historical_date_counts.values()
    )

    date_row_counts = list(
        historical_date_counts.values()
    )

    date_symbol_counts = [
        len(symbols)
        for symbols in (
            historical_date_symbols.values()
        )
    ]

    latest_historical_date = (
        max(historical_dates)
        if historical_dates
        else None
    )

    latest_date_symbol_counts = []

    if latest_historical_date:
        latest_date_symbol_counts = sorted(
            (
                {
                    "symbol": symbol,
                    "row_count": count,
                }
                for (
                    quote_date,
                    symbol,
                ), count in (
                    historical_symbol_date_counts.items()
                )
                if quote_date
                == latest_historical_date
            ),
            key=lambda item: (
                -item["row_count"],
                item["symbol"],
            ),
        )

    top_historical_symbol_dates = [
        {
            "quote_date": key[0],
            "underlying_symbol": key[1],
            "row_count": count,
        }
        for key, count in (
            historical_symbol_date_counts
            .most_common(25)
        )
    ]

    spy_expiration_counts = {
        quote_date: len(expirations)
        for quote_date, expirations in (
            spy_historical_expirations.items()
        )
    }

    smoke_partitions = []

    for key, count in sorted(
        smoke_symbol_date_counts.items()
    ):
        smoke_partitions.append({
            "quote_date": key[0],
            "underlying_symbol": key[1],
            "row_count": count,
            "expiration_count": len(
                smoke_expirations.get(
                    key,
                    set(),
                )
            ),
        })

    historical_distribution = (
        distribution(
            historical_counts
        )
    )

    spy_distribution = distribution(
        spy_counts
    )

    smoke_spy_row_count = (
        smoke_symbol_date_counts.get(
            (
                SMOKE_DATE,
                "SPY",
            ),
            0,
        )
    )

    comparison = {
        "smoke_spy_row_count": (
            smoke_spy_row_count
        ),
        "historical_all_symbol_date_median": (
            historical_distribution[
                "median"
            ]
        ),
        "historical_all_symbol_date_p95": (
            historical_distribution[
                "p95"
            ]
        ),
        "historical_all_symbol_date_p99": (
            historical_distribution[
                "p99"
            ]
        ),
        "historical_all_symbol_date_maximum": (
            historical_distribution[
                "maximum"
            ]
        ),
        "historical_spy_symbol_date_median": (
            spy_distribution["median"]
        ),
        "historical_spy_symbol_date_p95": (
            spy_distribution["p95"]
        ),
        "historical_spy_symbol_date_maximum": (
            spy_distribution["maximum"]
        ),
        "smoke_to_all_historical_median_ratio": (
            safe_ratio(
                smoke_spy_row_count,
                historical_distribution[
                    "median"
                ],
            )
        ),
        "smoke_to_all_historical_p95_ratio": (
            safe_ratio(
                smoke_spy_row_count,
                historical_distribution[
                    "p95"
                ],
            )
        ),
        "smoke_to_spy_historical_median_ratio": (
            safe_ratio(
                smoke_spy_row_count,
                spy_distribution[
                    "median"
                ],
            )
        ),
        "smoke_to_spy_historical_p95_ratio": (
            safe_ratio(
                smoke_spy_row_count,
                spy_distribution[
                    "p95"
                ],
            )
        ),
    }

    return {
        "canonical_path": str(
            canonical_path
        ),
        "canonical_size_bytes": (
            canonical_path.stat().st_size
        ),
        "total_row_count": total_rows,
        "malformed_key_row_count": (
            malformed_key_rows
        ),
        "all_date_count": len(
            all_dates
        ),
        "all_symbol_count": len(
            all_symbols
        ),
        "minimum_quote_date": (
            min(all_dates)
            if all_dates
            else None
        ),
        "maximum_quote_date": (
            max(all_dates)
            if all_dates
            else None
        ),
        "historical_end_date": (
            HISTORICAL_END_DATE
        ),
        "historical_row_count": (
            historical_rows
        ),
        "historical_date_count": len(
            historical_dates
        ),
        "historical_symbol_count": len(
            historical_symbols
        ),
        "historical_unique_symbol_date_count": (
            len(
                historical_symbol_date_counts
            )
        ),
        "post_cutoff_row_count": (
            post_cutoff_rows
        ),
        "smoke_date": SMOKE_DATE,
        "smoke_row_count": smoke_rows,
        "rows_per_historical_symbol_date": (
            historical_distribution
        ),
        "rows_per_historical_date": (
            distribution(
                date_row_counts
            )
        ),
        "symbols_per_historical_date": (
            distribution(
                date_symbol_counts
            )
        ),
        "rows_per_historical_spy_date": (
            spy_distribution
        ),
        "expirations_per_historical_spy_date": (
            distribution(
                spy_expiration_counts.values()
            )
        ),
        "historical_dte_bucket_counts": dict(
            sorted(
                historical_dte_counts.items()
            )
        ),
        "historical_abs_delta_bucket_counts": dict(
            sorted(
                historical_delta_counts.items()
            )
        ),
        "historical_liquidity_tier_counts": dict(
            sorted(
                historical_liquidity_counts.items()
            )
        ),
        "historical_right_counts": dict(
            sorted(
                historical_right_counts.items()
            )
        ),
        "smoke_dte_bucket_counts": dict(
            sorted(
                smoke_dte_counts.items()
            )
        ),
        "smoke_abs_delta_bucket_counts": dict(
            sorted(
                smoke_delta_counts.items()
            )
        ),
        "smoke_liquidity_tier_counts": dict(
            sorted(
                smoke_liquidity_counts.items()
            )
        ),
        "smoke_right_counts": dict(
            sorted(
                smoke_right_counts.items()
            )
        ),
        "smoke_partitions": (
            smoke_partitions
        ),
        "density_comparison": comparison,
        "latest_historical_date": (
            latest_historical_date
        ),
        "latest_historical_date_symbol_counts": (
            latest_date_symbol_counts[:30]
        ),
        "top_historical_symbol_dates": (
            top_historical_symbol_dates
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--canonical-options",
        default=str(
            DEFAULT_CANONICAL
        ),
    )

    parser.add_argument(
        "--output-dir",
        default=str(
            DEFAULT_OUTPUT_DIR
        ),
    )

    args = parser.parse_args()

    canonical_path = Path(
        args.canonical_options
    )

    output_dir = Path(
        args.output_dir
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    if not canonical_path.exists():
        raise FileNotFoundError(
            canonical_path
        )

    canonical_report = audit_canonical(
        canonical_path
    )

    source_reports = (
        inspect_policy_sources()
    )

    report = {
        "adapter_type": (
            "stage41e1_historical_option_"
            "selection_contract_auditor"
        ),
        "artifact_type": (
            "signalforge_stage41e1_historical_"
            "option_selection_contract_audit"
        ),
        "mutation_policy": "read_only",
        "canonical_report": (
            canonical_report
        ),
        "policy_source_reports": (
            source_reports
        ),
    }

    report_path = (
        output_dir
        / "signalforge_stage41e1_historical_"
        "option_selection_contract_audit.json"
    )

    report_path.write_text(
        json.dumps(
            report,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    comparison = canonical_report[
        "density_comparison"
    ]

    print(
        "\n--- Stage 41E1 historical option "
        "selection contract compact ---"
    )

    compact = {
        "canonical_total_row_count": (
            canonical_report[
                "total_row_count"
            ]
        ),
        "historical_row_count_through_20260531": (
            canonical_report[
                "historical_row_count"
            ]
        ),
        "historical_date_count": (
            canonical_report[
                "historical_date_count"
            ]
        ),
        "historical_symbol_count": (
            canonical_report[
                "historical_symbol_count"
            ]
        ),
        "historical_unique_symbol_date_count": (
            canonical_report[
                "historical_unique_symbol_date_count"
            ]
        ),
        "historical_rows_per_symbol_date": (
            canonical_report[
                "rows_per_historical_symbol_date"
            ]
        ),
        "historical_spy_rows_per_date": (
            canonical_report[
                "rows_per_historical_spy_date"
            ]
        ),
        "historical_spy_expirations_per_date": (
            canonical_report[
                "expirations_per_historical_spy_date"
            ]
        ),
        "smoke_partition": (
            canonical_report[
                "smoke_partitions"
            ]
        ),
        "density_comparison": (
            comparison
        ),
        "latest_historical_date": (
            canonical_report[
                "latest_historical_date"
            ]
        ),
    }

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    print(
        "\n--- densest historical "
        "symbol-date partitions ---"
    )

    for item in canonical_report[
        "top_historical_symbol_dates"
    ]:
        print(
            f"{item['quote_date']} "
            f"{item['underlying_symbol']} "
            f"rows={item['row_count']}"
        )

    print(
        "\n--- existing backfill policy "
        "source candidates ---"
    )

    for source in source_reports:
        print(
            f"\n{source['path']}"
        )

        print(
            f"  exists={source['exists']}"
        )

        if not source["exists"]:
            continue

        arguments = source.get(
            "argparse_arguments",
            [],
        )

        if arguments:
            print(
                "  args: "
                + ", ".join(arguments)
            )

        functions = source.get(
            "functions",
            [],
        )

        relevant_functions = [
            name
            for name in functions
            if any(
                term in name.lower()
                for term in [
                    "contract",
                    "request",
                    "batch",
                    "select",
                    "history",
                    "quote",
                    "build",
                    "run",
                    "main",
                ]
            )
        ]

        if relevant_functions:
            print(
                "  functions: "
                + ", ".join(
                    relevant_functions
                )
            )

        hits = source.get(
            "policy_hits",
            [],
        )

        print(
            "  policy_hit_count="
            f"{source.get('policy_hit_count', 0)}"
        )

        for hit in hits[:35]:
            print(
                f"    L{hit['line_number']}: "
                f"{hit['line']}"
            )

    print(
        f"\nReport: {report_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())