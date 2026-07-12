from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

from signalforge.data.canonical_option_quote_identity import (
    option_quote_key,
)
from signalforge.options_execution.option_contract_execution_features_v21 import (
    build_feature_row,
)


def sha256_path(
    path: Path,
) -> str:
    digest = hashlib.sha256()

    with path.open(
        "rb"
    ) as handle:
        while True:
            chunk = handle.read(
                8 * 1024 * 1024
            )

            if not chunk:
                break

            digest.update(
                chunk
            )

    return digest.hexdigest()


def iter_jsonl(
    path: Path,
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
                value = json.loads(
                    line
                )

            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    f"invalid JSON: {error}"
                ) from error

            if not isinstance(
                value,
                dict,
            ):
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    "row is not a JSON object."
                )

            yield line_number, value


def first_canonical_row(
    path: Path,
) -> dict[str, Any]:
    for _line_number, row in iter_jsonl(
        path
    ):
        return row

    raise RuntimeError(
        "Canonical options file contains no rows."
    )


def write_jsonl(
    path: Path,
    rows: list[dict[str, Any]],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    row,
                    separators=(",", ":"),
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )


def write_json(
    path: Path,
    value: Any,
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )


def build_delta(
    *,
    source_jsonl: Path,
    canonical_jsonl: Path,
    expected_date: str,
    output_jsonl: Path,
    summary_json: Path,
) -> dict[str, Any]:
    canonical_sample = (
        first_canonical_row(
            canonical_jsonl
        )
    )

    canonical_fields = set(
        canonical_sample
    )

    output_rows: list[
        dict[str, Any]
    ] = []

    failures: list[
        dict[str, Any]
    ] = []

    key_counts: Counter[str] = Counter()
    symbol_counts: Counter[str] = Counter()
    liquidity_counts: Counter[str] = Counter()

    input_row_count = 0
    date_mismatch_count = 0
    field_contract_mismatch_count = 0
    merge_metadata_count = 0
    option_right_metadata_count = 0
    incomplete_identity_count = 0

    field_mismatch_examples = []

    for line_number, source_row in iter_jsonl(
        source_jsonl
    ):
        input_row_count += 1

        try:
            feature = build_feature_row(
                source_row
            )

            if not isinstance(
                feature,
                dict,
            ):
                raise RuntimeError(
                    "build_feature_row did not "
                    "return a dictionary."
                )

            quote_date = str(
                feature.get(
                    "quote_date",
                    "",
                )
            )[:10]

            if quote_date != expected_date:
                date_mismatch_count += 1

                raise RuntimeError(
                    "unexpected_quote_date:"
                    f"{quote_date!r}"
                )

            feature_fields = set(
                feature
            )

            if feature_fields != canonical_fields:
                field_contract_mismatch_count += 1

                if len(
                    field_mismatch_examples
                ) < 10:
                    field_mismatch_examples.append({
                        "source_line_number": (
                            line_number
                        ),
                        "missing_fields": sorted(
                            canonical_fields
                            - feature_fields
                        ),
                        "extra_fields": sorted(
                            feature_fields
                            - canonical_fields
                        ),
                    })

                raise RuntimeError(
                    "canonical_field_contract_mismatch"
                )

            if "source_merge_tag" in feature:
                merge_metadata_count += 1

                raise RuntimeError(
                    "source_merge_tag_present"
                )

            if "option_right" in feature:
                option_right_metadata_count += 1

                raise RuntimeError(
                    "option_right_merge_alias_present"
                )

            key = option_quote_key(
                feature
            )

            if not str(key).strip():
                incomplete_identity_count += 1

                raise RuntimeError(
                    "canonical_identity_empty"
                )

            key_counts[
                key
            ] += 1

            symbol_counts[
                str(
                    feature.get(
                        "underlying_symbol",
                        "",
                    )
                )
            ] += 1

            liquidity_counts[
                str(
                    feature.get(
                        "liquidity_tier",
                        "",
                    )
                )
            ] += 1

            output_rows.append(
                feature
            )

        except Exception as error:
            failures.append({
                "source_line_number": (
                    line_number
                ),
                "error_type": (
                    type(error).__name__
                ),
                "error": str(error),
                "source_row": source_row,
            })

    duplicate_keys = {
        key: count
        for key, count in sorted(
            key_counts.items()
        )
        if count > 1
    }

    blockers = []

    if input_row_count <= 0:
        blockers.append(
            "source_input_empty"
        )

    if failures:
        blockers.append(
            "v21_feature_build_failures"
        )

    if len(
        output_rows
    ) != input_row_count:
        blockers.append(
            "output_row_count_mismatch"
        )

    if duplicate_keys:
        blockers.append(
            "duplicate_canonical_keys"
        )

    if field_contract_mismatch_count:
        blockers.append(
            "canonical_field_contract_mismatch"
        )

    if merge_metadata_count:
        blockers.append(
            "merge_metadata_present"
        )

    if option_right_metadata_count:
        blockers.append(
            "option_right_merge_alias_present"
        )

    if date_mismatch_count:
        blockers.append(
            "quote_date_mismatch"
        )

    if incomplete_identity_count:
        blockers.append(
            "incomplete_canonical_identity"
        )

    write_jsonl(
        output_jsonl,
        output_rows,
    )

    reject_path = (
        output_jsonl.parent
        / "signalforge_option_contract_execution_features_v21_append_rejects.jsonl"
    )

    write_jsonl(
        reject_path,
        failures,
    )

    summary = {
        "adapter_type": (
            "signalforge_daily_eod_v21_append_delta_builder"
        ),
        "artifact_type": (
            "signalforge_option_contract_execution_"
            "features_v21_append_delta_summary"
        ),
        "is_ready": len(blockers) == 0,
        "readiness_state": (
            "v21_append_delta_ready"
            if not blockers
            else "v21_append_delta_blocked"
        ),
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "expected_date": (
            expected_date
        ),
        "source_jsonl": str(
            source_jsonl
        ),
        "source_sha256": (
            sha256_path(
                source_jsonl
            )
        ),
        "canonical_jsonl": str(
            canonical_jsonl
        ),
        "canonical_sha256_before": (
            sha256_path(
                canonical_jsonl
            )
        ),
        "canonical_field_count": len(
            canonical_fields
        ),
        "canonical_fields": sorted(
            canonical_fields
        ),
        "input_row_count": (
            input_row_count
        ),
        "output_row_count": len(
            output_rows
        ),
        "output_unique_key_count": len(
            key_counts
        ),
        "duplicate_key_count": len(
            duplicate_keys
        ),
        "duplicate_keys": (
            duplicate_keys
        ),
        "failure_count": len(
            failures
        ),
        "date_mismatch_count": (
            date_mismatch_count
        ),
        "field_contract_mismatch_count": (
            field_contract_mismatch_count
        ),
        "field_mismatch_examples": (
            field_mismatch_examples
        ),
        "merge_metadata_count": (
            merge_metadata_count
        ),
        "option_right_metadata_count": (
            option_right_metadata_count
        ),
        "incomplete_identity_count": (
            incomplete_identity_count
        ),
        "symbol_count": len(
            symbol_counts
        ),
        "symbol_row_counts": dict(
            sorted(
                symbol_counts.items()
            )
        ),
        "liquidity_tier_counts": dict(
            sorted(
                liquidity_counts.items()
            )
        ),
        "output_jsonl": str(
            output_jsonl
        ),
        "output_sha256": (
            sha256_path(
                output_jsonl
            )
        ),
        "reject_jsonl": str(
            reject_path
        ),
        "policy_guards": {
            "canonical_mutation": False,
            "source_mutation": False,
            "v21_builder_used": True,
            "append_delta_only": True,
        },
    }

    write_json(
        summary_json,
        summary,
    )

    compact = {
        "is_ready": (
            summary["is_ready"]
        ),
        "readiness_state": (
            summary[
                "readiness_state"
            ]
        ),
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "expected_date": (
            expected_date
        ),
        "canonical_field_count": len(
            canonical_fields
        ),
        "input_row_count": (
            input_row_count
        ),
        "output_row_count": len(
            output_rows
        ),
        "output_unique_key_count": len(
            key_counts
        ),
        "duplicate_key_count": len(
            duplicate_keys
        ),
        "failure_count": len(
            failures
        ),
        "field_contract_mismatch_count": (
            field_contract_mismatch_count
        ),
        "merge_metadata_count": (
            merge_metadata_count
        ),
        "option_right_metadata_count": (
            option_right_metadata_count
        ),
        "symbol_count": len(
            symbol_counts
        ),
        "liquidity_tier_counts": (
            summary[
                "liquidity_tier_counts"
            ]
        ),
        "output_jsonl": str(
            output_jsonl
        ),
        "output_sha256": (
            summary[
                "output_sha256"
            ]
        ),
        "summary_json": str(
            summary_json
        ),
    }

    print(
        "\n--- June 1 canonical v21 "
        "append-delta build ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--source-jsonl",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--canonical-jsonl",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--expected-date",
        required=True,
    )

    parser.add_argument(
        "--output-jsonl",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--summary-json",
        required=True,
        type=Path,
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    summary = build_delta(
        source_jsonl=(
            args.source_jsonl.resolve()
        ),
        canonical_jsonl=(
            args.canonical_jsonl.resolve()
        ),
        expected_date=str(
            args.expected_date
        )[:10],
        output_jsonl=(
            args.output_jsonl.resolve()
        ),
        summary_json=(
            args.summary_json.resolve()
        ),
    )

    return (
        0
        if summary["is_ready"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
