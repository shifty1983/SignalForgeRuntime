"""CLI for guarded canonical JSONL atomic append operations."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from signalforge.data.canonical_jsonl_atomic_append import (
    build_atomic_append_preflight,
    promote_from_preflight,
)


def _compact_preflight(
    report: dict[str, Any],
) -> dict[str, Any]:
    return {
        "is_ready": report.get(
            "is_ready"
        ),
        "readiness_state": report.get(
            "readiness_state"
        ),
        "promotion_id": report.get(
            "promotion_id"
        ),
        "canonical": {
            "row_count": (
                report.get(
                    "canonical",
                    {},
                ).get(
                    "row_count"
                )
            ),
            "sha256": (
                report.get(
                    "canonical",
                    {},
                ).get(
                    "sha256"
                )
            ),
            "size_bytes": (
                report.get(
                    "canonical",
                    {},
                ).get(
                    "size_bytes"
                )
            ),
            "collision_key_count": (
                report.get(
                    "canonical",
                    {},
                ).get(
                    "collision_key_count"
                )
            ),
        },
        "append_delta": {
            "row_count": (
                report.get(
                    "append_delta",
                    {},
                ).get(
                    "row_count"
                )
            ),
            "unique_key_count": (
                report.get(
                    "append_delta",
                    {},
                ).get(
                    "unique_key_count"
                )
            ),
            "sha256": (
                report.get(
                    "append_delta",
                    {},
                ).get(
                    "sha256"
                )
            ),
        },
        "collision_state": report.get(
            "collision_state"
        ),
        "predicted_post_promotion": (
            report.get(
                "predicted_post_promotion"
            )
        ),
        "checks": report.get(
            "checks"
        ),
        "policy_guards": report.get(
            "policy_guards"
        ),
        "report_path": report.get(
            "report_path"
        ),
    }


def _compact_promotion(
    report: dict[str, Any],
) -> dict[str, Any]:
    return {
        "is_ready": report.get(
            "is_ready"
        ),
        "readiness_state": report.get(
            "readiness_state"
        ),
        "promotion_id": report.get(
            "promotion_id"
        ),
        "promotion_action": report.get(
            "promotion_action"
        ),
        "append_delta": report.get(
            "append_delta"
        ),
        "post_promotion": report.get(
            "post_promotion"
        ),
        "backup": report.get(
            "backup"
        ),
        "rollback": report.get(
            "rollback"
        ),
        "policy_guards": report.get(
            "policy_guards"
        ),
        "report_path": report.get(
            "report_path"
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()

    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )

    preflight = subparsers.add_parser(
        "preflight"
    )

    preflight.add_argument(
        "--canonical-jsonl",
        required=True,
    )

    preflight.add_argument(
        "--append-delta-jsonl",
        required=True,
    )

    preflight.add_argument(
        "--output-dir",
        required=True,
    )

    preflight.add_argument(
        "--allow-already-applied",
        action="store_true",
    )

    promote = subparsers.add_parser(
        "promote"
    )

    promote.add_argument(
        "--preflight-report",
        required=True,
    )

    promote.add_argument(
        "--output-dir",
        required=True,
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    if args.command == "preflight":
        report = build_atomic_append_preflight(
            canonical_jsonl=Path(
                args.canonical_jsonl
            ),
            append_delta_jsonl=Path(
                args.append_delta_jsonl
            ),
            output_dir=Path(
                args.output_dir
            ),
            allow_already_applied=(
                args.allow_already_applied
            ),
        )

        compact = _compact_preflight(
            report
        )

        heading = (
            "--- canonical JSONL atomic "
            "append preflight compact ---"
        )

    else:
        report = promote_from_preflight(
            preflight_report=Path(
                args.preflight_report
            ),
            output_dir=Path(
                args.output_dir
            ),
        )

        compact = _compact_promotion(
            report
        )

        heading = (
            "--- canonical JSONL atomic "
            "append promotion compact ---"
        )

    print(
        "\n"
        + heading
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )

    return (
        0
        if report.get(
            "is_ready"
        )
        is True
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
