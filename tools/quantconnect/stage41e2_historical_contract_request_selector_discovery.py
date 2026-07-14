from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any


SEARCH_ROOTS = [
    Path("src"),
    Path("tools"),
]

OUTPUT_DIR = Path(
    "artifacts/"
    "stage41e2_historical_contract_request_selector_discovery"
)

KNOWN_CONSUMER_TERMS = [
    "signalforge_option_quote_backfill_algorithm_template",
    "qc_option_quote_backfill_batch",
    "option_quote_backfill",
    "canonical_options_backfill",
]

REQUEST_GENERATION_TERMS = [
    "requests.append",
    "request_rows.append",
    "contract_requests",
    "backfill_requests",
    "option_requests",
    "requested_contract",
    "request_id",
    "source_request_id",
]

SELECTION_TERMS = [
    "max_contracts",
    "maximum_contracts",
    "contract_limit",
    "contract_cap",
    "contracts_per",
    "top_contracts",
    "selected_contracts",
    "candidate_contracts",
    "ranked_contracts",
    "nearest_expiration",
    "target_delta",
    "abs_delta",
    "moneyness",
    "dte",
    "expiration",
    "strike_distance",
    "liquidity",
    "open_interest",
    "spread_pct",
]

OUTPUT_TERMS = [
    "requests",
    "option_symbol",
    "underlying_symbol",
    "quote_date",
    "expiration",
    "strike",
    "right",
]

PATTERNS = {
    "literal_200_slice": re.compile(
        r"\[\s*:\s*200\s*\]"
    ),
    "literal_200_head": re.compile(
        r"\.head\(\s*200\s*\)"
    ),
    "literal_200_limit": re.compile(
        r"(?:limit|max|cap|contracts?).{0,40}\b200\b"
        r"|\b200\b.{0,40}(?:limit|max|cap|contracts?)",
        re.IGNORECASE,
    ),
    "request_append": re.compile(
        r"(?:requests?|contract_requests?|"
        r"backfill_requests?)\.append\(",
        re.IGNORECASE,
    ),
    "request_assignment": re.compile(
        r"['\"]requests['\"]\s*:",
        re.IGNORECASE,
    ),
    "sort_or_rank": re.compile(
        r"sorted\(|sort_values\(|rank\(|"
        r"nlargest\(|nsmallest\(",
        re.IGNORECASE,
    ),
    "slice_or_limit": re.compile(
        r"\[\s*:\s*\d+\s*\]|"
        r"\.head\(\s*\d+\s*\)|"
        r"\.take\(\s*\d+\s*\)",
        re.IGNORECASE,
    ),
}


def read_text(path: Path) -> str:
    try:
        return path.read_text(
            encoding="utf-8"
        )
    except UnicodeDecodeError:
        return path.read_text(
            encoding="utf-8-sig"
        )


def get_functions(
    tree: ast.AST,
) -> list[str]:
    return sorted({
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


def get_imports(
    tree: ast.AST,
) -> list[str]:
    imports = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)

        elif isinstance(
            node,
            ast.ImportFrom,
        ):
            module = node.module or ""

            for alias in node.names:
                imports.add(
                    f"{module}.{alias.name}"
                )

    return sorted(imports)


def get_argparse_arguments(
    tree: ast.AST,
) -> list[str]:
    arguments = set()

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        function = node.func

        if not isinstance(
            function,
            ast.Attribute,
        ):
            continue

        if function.attr != "add_argument":
            continue

        for value in node.args:
            if (
                isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                arguments.add(value.value)

    return sorted(arguments)


def build_context(
    lines: list[str],
    line_number: int,
    radius: int = 3,
) -> list[dict[str, Any]]:
    start = max(
        1,
        line_number - radius,
    )

    end = min(
        len(lines),
        line_number + radius,
    )

    return [
        {
            "line_number": number,
            "line": lines[
                number - 1
            ].rstrip(),
        }
        for number in range(
            start,
            end + 1,
        )
    ]


def inspect_python_file(
    path: Path,
) -> dict[str, Any] | None:
    text = read_text(path)
    lower = text.lower()
    lines = text.splitlines()

    known_consumer_matches = sorted({
        term
        for term in KNOWN_CONSUMER_TERMS
        if term.lower() in lower
    })

    request_matches = sorted({
        term
        for term in REQUEST_GENERATION_TERMS
        if term.lower() in lower
    })

    selection_matches = sorted({
        term
        for term in SELECTION_TERMS
        if term.lower() in lower
    })

    output_matches = sorted({
        term
        for term in OUTPUT_TERMS
        if term.lower() in lower
    })

    regex_hits = []

    for line_number, line in enumerate(
        lines,
        start=1,
    ):
        matched_patterns = [
            name
            for name, pattern in PATTERNS.items()
            if pattern.search(line)
        ]

        if not matched_patterns:
            continue

        regex_hits.append({
            "line_number": line_number,
            "patterns": matched_patterns,
            "line": line.strip(),
            "context": build_context(
                lines,
                line_number,
            ),
        })

    if not any([
        known_consumer_matches,
        request_matches,
        regex_hits,
    ]):
        return None

    try:
        tree = ast.parse(
            text,
            filename=str(path),
        )

        functions = get_functions(tree)
        imports = get_imports(tree)
        argparse_arguments = (
            get_argparse_arguments(tree)
        )

        syntax_error = None

    except SyntaxError as exc:
        functions = []
        imports = []
        argparse_arguments = []
        syntax_error = str(exc)

    relevant_functions = [
        name
        for name in functions
        if any(
            term in name.lower()
            for term in [
                "request",
                "contract",
                "candidate",
                "select",
                "rank",
                "batch",
                "quote",
                "option",
                "build",
                "generate",
                "main",
            ]
        )
    ]

    score = 0
    score += len(
        known_consumer_matches
    ) * 15
    score += len(
        request_matches
    ) * 12
    score += len(
        selection_matches
    ) * 2
    score += len(
        output_matches
    )
    score += len(
        regex_hits
    ) * 8

    if any(
        "literal_200" in pattern
        for hit in regex_hits
        for pattern in hit["patterns"]
    ):
        score += 40

    if request_matches and selection_matches:
        score += 25

    if (
        "requests.append" in lower
        and "option_symbol" in lower
    ):
        score += 30

    if (
        "quote_date" in lower
        and "expiration" in lower
        and "strike" in lower
        and "right" in lower
    ):
        score += 15

    return {
        "path": str(path),
        "score": score,
        "size_bytes": path.stat().st_size,
        "syntax_error": syntax_error,
        "known_consumer_matches": (
            known_consumer_matches
        ),
        "request_generation_matches": (
            request_matches
        ),
        "selection_matches": (
            selection_matches
        ),
        "output_field_matches": (
            output_matches
        ),
        "functions": functions,
        "relevant_functions": (
            relevant_functions
        ),
        "imports": imports,
        "argparse_arguments": (
            argparse_arguments
        ),
        "regex_hit_count": len(
            regex_hits
        ),
        "regex_hits": regex_hits[:100],
    }


def recursively_find_policy_values(
    value: Any,
    path: str = "$",
) -> list[dict[str, Any]]:
    results = []

    policy_key_pattern = re.compile(
        r"max.*contract|"
        r"contract.*max|"
        r"contract.*limit|"
        r"contract.*cap|"
        r"request.*count|"
        r"contract.*count|"
        r"selected.*count|"
        r"candidate.*count",
        re.IGNORECASE,
    )

    if isinstance(value, dict):
        for key, child in value.items():
            child_path = (
                f"{path}.{key}"
            )

            if policy_key_pattern.search(
                str(key)
            ):
                results.append({
                    "path": child_path,
                    "value": child,
                })

            results.extend(
                recursively_find_policy_values(
                    child,
                    child_path,
                )
            )

    elif isinstance(value, list):
        for index, child in enumerate(
            value[:100]
        ):
            results.extend(
                recursively_find_policy_values(
                    child,
                    f"{path}[{index}]",
                )
            )

    return results


def inspect_artifact_summaries() -> list[
    dict[str, Any]
]:
    artifact_root = Path(
        "artifacts"
    )

    if not artifact_root.exists():
        return []

    reports = []

    name_pattern = re.compile(
        r"option|contract|backfill|request",
        re.IGNORECASE,
    )

    summary_pattern = re.compile(
        r"summary|manifest|batch|request",
        re.IGNORECASE,
    )

    for path in artifact_root.rglob(
        "*.json"
    ):
        if not name_pattern.search(
            str(path)
        ):
            continue

        if not summary_pattern.search(
            path.name
        ):
            continue

        size = path.stat().st_size

        if size > 10_000_000:
            continue

        try:
            payload = json.loads(
                read_text(path)
            )
        except Exception:
            continue

        policy_values = (
            recursively_find_policy_values(
                payload
            )
        )

        if not policy_values:
            continue

        reports.append({
            "path": str(path),
            "size_bytes": size,
            "policy_value_count": len(
                policy_values
            ),
            "policy_values": (
                policy_values[:100]
            ),
        })

    return sorted(
        reports,
        key=lambda item: (
            -item["policy_value_count"],
            item["path"],
        ),
    )[:100]


def main() -> int:
    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    source_reports = []

    for root in SEARCH_ROOTS:
        if not root.exists():
            continue

        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue

            report = inspect_python_file(
                path
            )

            if report is not None:
                source_reports.append(
                    report
                )

    source_reports.sort(
        key=lambda item: (
            -item["score"],
            item["path"],
        )
    )

    artifact_reports = (
        inspect_artifact_summaries()
    )

    report = {
        "adapter_type": (
            "stage41e2_historical_contract_"
            "request_selector_discovery"
        ),
        "artifact_type": (
            "signalforge_stage41e2_historical_"
            "contract_request_selector_discovery"
        ),
        "mutation_policy": "read_only",
        "historical_contract_cap": 200,
        "source_candidate_count": len(
            source_reports
        ),
        "artifact_candidate_count": len(
            artifact_reports
        ),
        "source_candidates": (
            source_reports
        ),
        "artifact_candidates": (
            artifact_reports
        ),
    }

    report_path = (
        OUTPUT_DIR
        / "signalforge_stage41e2_historical_"
        "contract_request_selector_discovery.json"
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

    print(
        "\n--- Stage 41E2 upstream "
        "contract-selector candidates ---"
    )

    for candidate in source_reports[:35]:
        print(
            f"\nscore={candidate['score']:>3} "
            f"path={candidate['path']}"
        )

        if candidate[
            "request_generation_matches"
        ]:
            print(
                "  request terms: "
                + ", ".join(
                    candidate[
                        "request_generation_matches"
                    ]
                )
            )

        if candidate[
            "selection_matches"
        ]:
            print(
                "  selection terms: "
                + ", ".join(
                    candidate[
                        "selection_matches"
                    ][:15]
                )
            )

        if candidate[
            "relevant_functions"
        ]:
            print(
                "  functions: "
                + ", ".join(
                    candidate[
                        "relevant_functions"
                    ][:20]
                )
            )

        if candidate[
            "argparse_arguments"
        ]:
            print(
                "  args: "
                + ", ".join(
                    candidate[
                        "argparse_arguments"
                    ]
                )
            )

        for hit in candidate[
            "regex_hits"
        ][:15]:
            print(
                f"  L{hit['line_number']} "
                f"[{','.join(hit['patterns'])}] "
                f"{hit['line']}"
            )

    print(
        "\n--- Stage 41E2 artifact "
        "policy candidates ---"
    )

    for artifact in artifact_reports[:25]:
        print(
            f"\n{artifact['path']}"
        )

        for item in artifact[
            "policy_values"
        ][:20]:
            value = item["value"]

            if isinstance(
                value,
                (
                    dict,
                    list,
                ),
            ):
                value = str(value)[:300]

            print(
                f"  {item['path']} = {value}"
            )

    print(
        f"\nReport: {report_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())