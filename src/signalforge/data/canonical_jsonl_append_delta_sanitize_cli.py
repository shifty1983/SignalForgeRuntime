from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Iterator

from signalforge.data import canonical_jsonl_atomic_append
from signalforge.data.canonical_options_data_backfill_merge_cli import (
    quote_key,
)


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        while True:
            chunk = handle.read(
                8 * 1024 * 1024
            )

            if not chunk:
                break

            digest.update(chunk)

    return digest.hexdigest()


def iter_jsonl(
    path: Path,
) -> Iterator[tuple[int, dict[str, Any]]]:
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
                value = json.loads(line)

            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    f"invalid JSON: {error}"
                ) from error

            if not isinstance(value, dict):
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    "row is not a JSON object."
                )

            yield line_number, value


def iterable_strings(
    value: Any,
) -> set[str]:
    result: set[str] = set()

    if isinstance(value, dict):
        candidates: Iterable[Any] = value.keys()

    elif isinstance(
        value,
        (
            set,
            frozenset,
            list,
            tuple,
        ),
    ):
        candidates = value

    else:
        return result

    for candidate in candidates:
        if not isinstance(candidate, str):
            continue

        text = candidate.strip()

        if text:
            result.add(text)

    return result


def discover_merge_metadata_fields() -> dict[str, Any]:
    discovered_fields: set[str] = set()
    matching_globals = {}

    for name, value in vars(
        canonical_jsonl_atomic_append
    ).items():
        lower_name = name.lower()

        if "merge" not in lower_name:
            continue

        candidate_fields = iterable_strings(
            value
        )

        if not candidate_fields:
            continue

        matching_globals[name] = sorted(
            candidate_fields
        )

        discovered_fields.update(
            candidate_fields
        )

    if not discovered_fields:
        available_merge_names = sorted(
            name
            for name in vars(
                canonical_jsonl_atomic_append
            )
            if "merge" in name.lower()
        )

        raise RuntimeError(
            "Could not discover the atomic append "
            "owner's merge metadata field collection. "
            "Merge-related globals: "
            + ", ".join(available_merge_names)
        )

    return {
        "fields": sorted(discovered_fields),
        "matching_globals": matching_globals,
    }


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


def sanitize(
    *,
    input_jsonl: Path,
    output_jsonl: Path,
    report_json: Path,
) -> dict[str, Any]:
    discovery = (
        discover_merge_metadata_fields()
    )

    forbidden_fields = set(
        discovery["fields"]
    )

    output_rows: list[dict[str, Any]] = []
    removed_field_counts: Counter[str] = Counter()

    input_row_count = 0
    rows_with_removed_metadata = 0
    identity_mismatch_count = 0

    input_keys: set[str] = set()
    output_keys: set[str] = set()

    input_duplicate_key_count = 0
    output_duplicate_key_count = 0

    for line_number, row in iter_jsonl(
        input_jsonl
    ):
        input_row_count += 1

        try:
            key_before = quote_key(row)

        except Exception as error:
            raise RuntimeError(
                f"{input_jsonl}:{line_number}: "
                "could not derive input identity: "
                f"{type(error).__name__}: {error}"
            ) from error

        if key_before in input_keys:
            input_duplicate_key_count += 1

        input_keys.add(key_before)

        cleaned = {
            key: value
            for key, value in row.items()
            if key not in forbidden_fields
        }

        removed = sorted(
            set(row)
            - set(cleaned)
        )

        if removed:
            rows_with_removed_metadata += 1

            for field in removed:
                removed_field_counts[field] += 1

        try:
            key_after = quote_key(cleaned)

        except Exception as error:
            raise RuntimeError(
                f"{input_jsonl}:{line_number}: "
                "could not derive sanitized identity: "
                f"{type(error).__name__}: {error}"
            ) from error

        if key_before != key_after:
            identity_mismatch_count += 1

        if key_after in output_keys:
            output_duplicate_key_count += 1

        output_keys.add(key_after)
        output_rows.append(cleaned)

    blockers = []

    if input_row_count <= 0:
        blockers.append(
            "input_delta_empty"
        )

    if rows_with_removed_metadata <= 0:
        blockers.append(
            "no_merge_metadata_was_removed"
        )

    if identity_mismatch_count:
        blockers.append(
            "identity_changed_during_sanitization"
        )

    if input_duplicate_key_count:
        blockers.append(
            "input_duplicate_keys"
        )

    if output_duplicate_key_count:
        blockers.append(
            "output_duplicate_keys"
        )

    if len(output_rows) != input_row_count:
        blockers.append(
            "output_row_count_mismatch"
        )

    write_jsonl(
        output_jsonl,
        output_rows,
    )

    summary = {
        "adapter_type": (
            "canonical_jsonl_append_delta_sanitizer"
        ),
        "artifact_type": (
            "signalforge_canonical_jsonl_"
            "append_delta_sanitize_summary"
        ),
        "is_ready": len(blockers) == 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_jsonl": str(input_jsonl),
        "input_sha256": sha256_path(
            input_jsonl
        ),
        "input_row_count": input_row_count,
        "input_unique_key_count": len(
            input_keys
        ),
        "input_duplicate_key_count": (
            input_duplicate_key_count
        ),
        "output_jsonl": str(output_jsonl),
        "output_sha256": sha256_path(
            output_jsonl
        ),
        "output_row_count": len(
            output_rows
        ),
        "output_unique_key_count": len(
            output_keys
        ),
        "output_duplicate_key_count": (
            output_duplicate_key_count
        ),
        "rows_with_removed_metadata": (
            rows_with_removed_metadata
        ),
        "removed_field_counts": dict(
            sorted(
                removed_field_counts.items()
            )
        ),
        "identity_mismatch_count": (
            identity_mismatch_count
        ),
        "atomic_append_metadata_discovery": (
            discovery
        ),
        "policy_guards": {
            "canonical_mutation": False,
            "input_delta_mutation": False,
            "append_ready_copy_only": True,
        },
    }

    write_json(
        report_json,
        summary,
    )

    compact = {
        "is_ready": summary["is_ready"],
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_row_count": input_row_count,
        "output_row_count": len(
            output_rows
        ),
        "input_unique_key_count": len(
            input_keys
        ),
        "output_unique_key_count": len(
            output_keys
        ),
        "rows_with_removed_metadata": (
            rows_with_removed_metadata
        ),
        "removed_field_counts": (
            summary[
                "removed_field_counts"
            ]
        ),
        "identity_mismatch_count": (
            identity_mismatch_count
        ),
        "output_jsonl": str(
            output_jsonl
        ),
        "output_sha256": (
            summary["output_sha256"]
        ),
        "report": str(
            report_json
        ),
    }

    print(
        "\n--- canonical append delta "
        "sanitization ---"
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
        "--input-jsonl",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--output-jsonl",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--report-json",
        required=True,
        type=Path,
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    summary = sanitize(
        input_jsonl=(
            args.input_jsonl.resolve()
        ),
        output_jsonl=(
            args.output_jsonl.resolve()
        ),
        report_json=(
            args.report_json.resolve()
        ),
    )

    return (
        0
        if summary["is_ready"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
