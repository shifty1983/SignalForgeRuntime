#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Iterable


DEFAULT_BYTES_PER_CONTRACT = 62.68517388651617
DEFAULT_WORKING_CEILING_MB = 45.0
DEFAULT_SAFETY_MULTIPLIER = 1.50
DEFAULT_FIXED_OVERHEAD_BYTES = 65536


def parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid ISO date: {value!r}. "
            "Expected YYYY-MM-DD."
        ) from exc


def normalize_date_value(value: Any) -> str:
    text = str(value or "").strip()

    if not text:
        return ""

    text = text[:10]

    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return ""


def row_quote_date(row: dict[str, Any]) -> str:
    for field in (
        "required_quote_date",
        "quote_date",
        "date",
        "as_of_date",
        "trade_date",
    ):
        normalized = normalize_date_value(
            row.get(field)
        )

        if normalized:
            return normalized

    return ""


def row_exact_key(row: dict[str, Any]) -> str:
    existing = str(
        row.get("exact_key")
        or ""
    ).strip()

    if existing:
        return existing

    values = (
        row_quote_date(row),
        str(
            row.get("symbol")
            or row.get("underlying_symbol")
            or ""
        ).upper(),
        normalize_date_value(
            row.get("expiration")
            or row.get("expiry")
        ),
        str(
            row.get("strike")
            or ""
        ),
        str(
            row.get("option_right")
            or row.get("right")
            or ""
        ).upper(),
        str(
            row.get("occ_symbol")
            or row.get("option_symbol")
            or ""
        ),
    )

    return "|".join(values)


def iter_jsonl(
    path: Path,
) -> Iterable[tuple[int, dict[str, Any]]]:
    with path.open(
        "r",
        encoding="utf-8",
    ) as handle:
        for line_number, raw_line in enumerate(
            handle,
            start=1,
        ):
            if not raw_line.strip():
                continue

            try:
                value = json.loads(raw_line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    f"Malformed JSONL at {path}:"
                    f"{line_number}: {exc}"
                ) from exc

            if not isinstance(value, dict):
                raise RuntimeError(
                    f"Expected object at {path}:"
                    f"{line_number}."
                )

            yield line_number, value


def resolve_selected_dates(
    *,
    available_dates: list[str],
    single_date: date | None,
    through_date: date | None,
    start_date: date | None,
    end_date: date | None,
    periods: int | None,
) -> tuple[str, list[str]]:
    if single_date is not None:
        requested = single_date.isoformat()

        if requested not in available_dates:
            raise RuntimeError(
                "Requested date is not available in "
                f"the input manifest: {requested}"
            )

        if periods not in (None, 1):
            raise RuntimeError(
                "--date represents one period; "
                "--periods must be omitted or equal 1."
            )

        return "single_date", [requested]

    if through_date is not None:
        if periods is None:
            raise RuntimeError(
                "--through-date requires --periods."
            )

        eligible = [
            value
            for value in available_dates
            if value <= through_date.isoformat()
        ]

        if not eligible:
            raise RuntimeError(
                "No available periods exist on or "
                "before the through date."
            )

        selected = eligible[-periods:]

        if len(selected) < periods:
            raise RuntimeError(
                "The input contains only "
                f"{len(selected)} available periods on "
                "or before the requested through date; "
                f"{periods} were requested."
            )

        return "through_date_periods", selected

    if start_date is not None or end_date is not None:
        if start_date is None or end_date is None:
            raise RuntimeError(
                "--start-date and --end-date must be "
                "provided together."
            )

        if start_date > end_date:
            raise RuntimeError(
                "--start-date cannot be after "
                "--end-date."
            )

        selected = [
            value
            for value in available_dates
            if (
                start_date.isoformat()
                <= value
                <= end_date.isoformat()
            )
        ]

        if not selected:
            raise RuntimeError(
                "No available periods fall inside the "
                "requested range."
            )

        if (
            periods is not None
            and len(selected) > periods
        ):
            raise RuntimeError(
                "The requested range contains "
                f"{len(selected)} available periods, "
                f"which exceeds --periods {periods}. "
                "Increase --periods or narrow the range."
            )

        return "explicit_range", selected

    raise RuntimeError(
        "Choose one date mode: --date, "
        "--through-date with --periods, or "
        "--start-date with --end-date."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Select SignalForge exact option quote "
            "refresh rows by date mode and enforce a "
            "50 MB Object Store-derived working limit."
        )
    )

    parser.add_argument(
        "--input-manifest",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )

    date_group = parser.add_mutually_exclusive_group()

    date_group.add_argument(
        "--date",
        type=parse_iso_date,
    )
    date_group.add_argument(
        "--through-date",
        type=parse_iso_date,
    )
    date_group.add_argument(
        "--start-date",
        type=parse_iso_date,
    )

    parser.add_argument(
        "--end-date",
        type=parse_iso_date,
    )
    parser.add_argument(
        "--periods",
        type=int,
    )

    parser.add_argument(
        "--bytes-per-contract",
        type=float,
        default=DEFAULT_BYTES_PER_CONTRACT,
    )
    parser.add_argument(
        "--working-ceiling-mb",
        type=float,
        default=DEFAULT_WORKING_CEILING_MB,
    )
    parser.add_argument(
        "--safety-multiplier",
        type=float,
        default=DEFAULT_SAFETY_MULTIPLIER,
    )
    parser.add_argument(
        "--fixed-overhead-bytes",
        type=int,
        default=DEFAULT_FIXED_OVERHEAD_BYTES,
    )
    parser.add_argument(
        "--existing-object-store-bytes",
        type=int,
        default=0,
    )
    parser.add_argument(
        "--campaign-id",
        default="signalforge_option_quote_refresh",
    )

    args = parser.parse_args()

    if args.periods is not None and args.periods <= 0:
        raise RuntimeError(
            "--periods must be greater than zero."
        )

    if args.end_date is not None and args.start_date is None:
        raise RuntimeError(
            "--end-date requires --start-date."
        )

    if args.bytes_per_contract <= 0:
        raise RuntimeError(
            "--bytes-per-contract must be positive."
        )

    if args.working_ceiling_mb <= 0:
        raise RuntimeError(
            "--working-ceiling-mb must be positive."
        )

    if args.safety_multiplier < 1:
        raise RuntimeError(
            "--safety-multiplier must be at least 1."
        )

    if args.fixed_overhead_bytes < 0:
        raise RuntimeError(
            "--fixed-overhead-bytes cannot be negative."
        )

    if args.existing_object_store_bytes < 0:
        raise RuntimeError(
            "--existing-object-store-bytes cannot be "
            "negative."
        )

    if not args.input_manifest.exists():
        raise FileNotFoundError(
            f"Missing input manifest: "
            f"{args.input_manifest}"
        )

    rows_by_date: dict[
        str,
        list[dict[str, Any]],
    ] = defaultdict(list)

    malformed_date_rows = []
    source_row_count = 0

    for line_number, row in iter_jsonl(
        args.input_manifest
    ):
        source_row_count += 1
        quote_date = row_quote_date(row)

        if not quote_date:
            malformed_date_rows.append({
                "line_number": line_number,
                "sample": row,
            })
            continue

        rows_by_date[quote_date].append(row)

    if malformed_date_rows:
        raise RuntimeError(
            "Input contains rows without a valid quote "
            f"date: {len(malformed_date_rows)}. "
            f"Sample: {malformed_date_rows[:3]}"
        )

    available_dates = sorted(
        rows_by_date
    )

    (
        selection_mode,
        selected_dates,
    ) = resolve_selected_dates(
        available_dates=available_dates,
        single_date=args.date,
        through_date=args.through_date,
        start_date=args.start_date,
        end_date=args.end_date,
        periods=args.periods,
    )

    selected_rows = [
        row
        for quote_date in selected_dates
        for row in rows_by_date[quote_date]
    ]

    exact_keys = [
        row_exact_key(row)
        for row in selected_rows
    ]

    exact_key_counts = Counter(
        exact_keys
    )

    blank_exact_key_count = sum(
        1
        for value in exact_keys
        if not value
    )

    duplicate_exact_keys = sorted([
        value
        for value, count
        in exact_key_counts.items()
        if value and count > 1
    ])

    if blank_exact_key_count:
        raise RuntimeError(
            "Selected rows contain blank exact keys: "
            f"{blank_exact_key_count}"
        )

    if duplicate_exact_keys:
        raise RuntimeError(
            "Selected rows contain duplicate exact "
            f"keys: {len(duplicate_exact_keys)}. "
            f"Sample: {duplicate_exact_keys[:10]}"
        )

    contract_count = len(
        selected_rows
    )

    observed_projection_bytes = int(
        math.ceil(
            contract_count
            * args.bytes_per_contract
        )
    )

    guarded_projection_bytes = int(
        math.ceil(
            observed_projection_bytes
            * args.safety_multiplier
            + args.fixed_overhead_bytes
        )
    )

    working_ceiling_bytes = int(
        math.floor(
            args.working_ceiling_mb
            * 1024
            * 1024
        )
    )

    projected_total_store_bytes = (
        args.existing_object_store_bytes
        + guarded_projection_bytes
    )

    storage_headroom_bytes = (
        working_ceiling_bytes
        - projected_total_store_bytes
    )

    date_inventory = []

    for quote_date in selected_dates:
        date_contract_count = len(
            rows_by_date[quote_date]
        )

        date_observed_bytes = int(
            math.ceil(
                date_contract_count
                * args.bytes_per_contract
            )
        )

        date_guarded_bytes = int(
            math.ceil(
                date_observed_bytes
                * args.safety_multiplier
            )
        )

        date_inventory.append({
            "quote_date": quote_date,
            "contract_count": (
                date_contract_count
            ),
            "observed_projected_bytes": (
                date_observed_bytes
            ),
            "guarded_projected_bytes": (
                date_guarded_bytes
            ),
        })

    is_within_storage_limit = (
        projected_total_store_bytes
        <= working_ceiling_bytes
    )

    args.output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    selected_rows_path = (
        args.output_dir
        / "signalforge_option_quote_"
        "refresh_selected_rows.jsonl"
    )

    with selected_rows_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as handle:
        for row in selected_rows:
            handle.write(
                json.dumps(
                    row,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n"
            )

    selected_rows_sha256 = hashlib.sha256(
        selected_rows_path.read_bytes()
    ).hexdigest()

    summary = {
        "adapter_type": (
            "signalforge_option_quote_refresh_"
            "date_window_planner"
        ),
        "artifact_type": (
            "signalforge_option_quote_refresh_"
            "campaign_plan"
        ),
        "is_ready": (
            is_within_storage_limit
            and blank_exact_key_count == 0
            and not duplicate_exact_keys
        ),
        "campaign_id": args.campaign_id,
        "selection_mode": selection_mode,
        "selected_start_date": (
            selected_dates[0]
        ),
        "selected_end_date": (
            selected_dates[-1]
        ),
        "selected_period_count": len(
            selected_dates
        ),
        "selected_dates": selected_dates,
        "source_row_count": source_row_count,
        "available_period_count": len(
            available_dates
        ),
        "selected_contract_count": (
            contract_count
        ),
        "unique_exact_key_count": len(
            set(exact_keys)
        ),
        "blank_exact_key_count": (
            blank_exact_key_count
        ),
        "duplicate_exact_key_count": len(
            duplicate_exact_keys
        ),
        "duplicate_exact_key_sample": (
            duplicate_exact_keys[:10]
        ),
        "calibration": {
            "bytes_per_contract": (
                args.bytes_per_contract
            ),
            "safety_multiplier": (
                args.safety_multiplier
            ),
            "fixed_overhead_bytes": (
                args.fixed_overhead_bytes
            ),
            "working_ceiling_mb": (
                args.working_ceiling_mb
            ),
            "working_ceiling_bytes": (
                working_ceiling_bytes
            ),
            "existing_object_store_bytes": (
                args.existing_object_store_bytes
            ),
        },
        "storage_projection": {
            "observed_projection_bytes": (
                observed_projection_bytes
            ),
            "guarded_projection_bytes": (
                guarded_projection_bytes
            ),
            "projected_total_store_bytes": (
                projected_total_store_bytes
            ),
            "storage_headroom_bytes": (
                storage_headroom_bytes
            ),
            "is_within_storage_limit": (
                is_within_storage_limit
            ),
        },
        "date_inventory": date_inventory,
        "paths": {
            "selected_rows_path": str(
                selected_rows_path
            ),
            "selected_rows_sha256": (
                selected_rows_sha256
            ),
        },
        "canonical_mutation_policy": "none",
    }

    summary_path = (
        args.output_dir
        / "signalforge_option_quote_"
        "refresh_campaign_plan.json"
    )

    summary["paths"][
        "summary_path"
    ] = str(summary_path)

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        "SF_OPTION_QUOTE_REFRESH_PLAN_BEGIN"
    )

    print(json.dumps(
        summary,
        indent=2,
        sort_keys=True,
    ))

    print(
        "SF_OPTION_QUOTE_REFRESH_PLAN_END"
    )

    if not summary["is_ready"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
