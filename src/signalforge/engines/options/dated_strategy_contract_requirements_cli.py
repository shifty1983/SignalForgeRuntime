"""CLI for dated strategy contract-requirement generation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Iterator

from signalforge.engines.options.dated_strategy_contract_requirements import (
    build_dated_strategy_contract_requirements,
)


DISALLOWED_SOURCE_TOKENS = (
    "repaired_",
    "execution_qualified",
    "execution_rejected",
    "selected_trade",
    "portfolio_candidate",
)


def iter_jsonl(
    path: Path,
    parse_failures: list[
        dict[str, Any]
    ],
) -> Iterator[
    tuple[int, dict[str, Any]]
]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
    ) as handle:
        for line_number, line in enumerate(
            handle,
            start=1,
        ):
            line = line.strip()

            if not line:
                continue

            try:
                row = json.loads(
                    line
                )
            except json.JSONDecodeError as error:
                if len(
                    parse_failures
                ) < 200:
                    parse_failures.append({
                        "line_number": (
                            line_number
                        ),
                        "error": str(error),
                    })

                continue

            if not isinstance(
                row,
                dict,
            ):
                if len(
                    parse_failures
                ) < 200:
                    parse_failures.append({
                        "line_number": (
                            line_number
                        ),
                        "error": (
                            "JSONL row is not "
                            "an object."
                        ),
                    })

                continue

            yield (
                line_number,
                row,
            )


def write_jsonl(
    path: Path,
    rows: list[
        dict[str, Any]
    ],
) -> None:
    with path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    row,
                    sort_keys=True,
                    default=str,
                )
            )

            handle.write(
                "\n"
            )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Compile upstream dated strategy "
            "candidates into core contract "
            "requirements and symbol-date bundles."
        )
    )

    parser.add_argument(
        "--candidate-rows",
        required=True,
    )

    parser.add_argument(
        "--execution-map",
        required=True,
    )

    parser.add_argument(
        "--output-dir",
        required=True,
    )

    parser.add_argument(
        "--source-boundary",
        default=(
            "upstream_family_gated_"
            "strategy_candidates"
        ),
    )

    args = parser.parse_args()

    candidate_path = Path(
        args.candidate_rows
    )

    execution_map_path = Path(
        args.execution_map
    )

    output_dir = Path(
        args.output_dir
    )

    if not candidate_path.exists():
        raise FileNotFoundError(
            f"Candidate rows not found: "
            f"{candidate_path}"
        )

    if not execution_map_path.exists():
        raise FileNotFoundError(
            f"Execution map not found: "
            f"{execution_map_path}"
        )

    source_text = str(
        candidate_path
    ).lower()

    matched_disallowed_tokens = [
        token
        for token
        in DISALLOWED_SOURCE_TOKENS
        if token in source_text
    ]

    if matched_disallowed_tokens:
        raise ValueError(
            "Downstream candidate source is "
            "not allowed for pre-chain "
            "requirements: "
            f"{matched_disallowed_tokens}"
        )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    parse_failures: list[
        dict[str, Any]
    ] = []

    result = (
        build_dated_strategy_contract_requirements(
            iter_jsonl(
                candidate_path,
                parse_failures,
            ),
            execution_map_path=(
                execution_map_path
            ),
            source_path=str(
                candidate_path.resolve()
            ),
            source_boundary=(
                args.source_boundary
            ),
        )
    )

    requirement_path = (
        output_dir
        / (
            "signalforge_dated_strategy_"
            "contract_requirement_rows.jsonl"
        )
    )

    bundle_path = (
        output_dir
        / (
            "signalforge_dated_symbol_"
            "contract_requirement_bundles.jsonl"
        )
    )

    summary_path = (
        output_dir
        / (
            "signalforge_dated_strategy_"
            "contract_requirements_summary.json"
        )
    )

    write_jsonl(
        requirement_path,
        result[
            "requirement_rows"
        ],
    )

    write_jsonl(
        bundle_path,
        result[
            "bundle_rows"
        ],
    )

    summary = result[
        "summary"
    ]

    if parse_failures:
        summary[
            "blockers"
        ].append(
            "candidate_jsonl_parse_failures"
        )

        summary[
            "blocker_count"
        ] = len(
            summary[
                "blockers"
            ]
        )

        summary[
            "is_ready"
        ] = False

    summary[
        "parse_failure_count"
    ] = len(
        parse_failures
    )

    summary[
        "parse_failures"
    ] = parse_failures

    summary["paths"] = {
        "requirement_rows_path": str(
            requirement_path
        ),
        "symbol_date_bundles_path": str(
            bundle_path
        ),
        "summary_path": str(
            summary_path
        ),
    }

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    compact = {
        "is_ready": summary[
            "is_ready"
        ],
        "blocker_count": summary[
            "blocker_count"
        ],
        "blockers": summary[
            "blockers"
        ],
        "input_candidate_row_count": (
            summary[
                "input_candidate_row_count"
            ]
        ),
        "normalized_candidate_row_count": (
            summary[
                "normalized_candidate_row_count"
            ]
        ),
        "duplicate_candidate_row_count": (
            summary[
                "duplicate_candidate_row_count"
            ]
        ),
        "output_requirement_row_count": (
            summary[
                "output_requirement_row_count"
            ]
        ),
        "symbol_date_bundle_count": (
            summary[
                "symbol_date_bundle_count"
            ]
        ),
        "unique_symbol_count": summary[
            "unique_symbol_count"
        ],
        "unique_date_count": summary[
            "unique_date_count"
        ],
        "unique_strategy_count": summary[
            "unique_strategy_count"
        ],
        "date_min": summary[
            "date_min"
        ],
        "date_max": summary[
            "date_max"
        ],
        "strategies": summary[
            "strategies"
        ],
        "strategy_counts": summary[
            "strategy_counts"
        ],
        "right_resolution_counts": (
            summary[
                "right_resolution_counts"
            ]
        ),
        "selector_counts": summary[
            "selector_counts"
        ],
        "failure_count": summary[
            "failure_count"
        ],
        "parse_failure_count": summary[
            "parse_failure_count"
        ],
        "policy_guards": summary[
            "policy_guards"
        ],
    }

    print(
        "\n--- Stage 41E27 dated strategy "
        "contract requirements compact ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )

    print(
        "\nRequirement rows:",
        requirement_path,
    )

    print(
        "Symbol-date bundles:",
        bundle_path,
    )

    print(
        "Summary:",
        summary_path,
    )

    return (
        0
        if summary[
            "is_ready"
        ]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
