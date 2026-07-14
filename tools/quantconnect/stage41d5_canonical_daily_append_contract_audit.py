from __future__ import annotations

import json
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()

LATEST = REPO / "data/incoming/quantconnect/latest/decoded_jsonl"

PATHS = {
    "daily_underlying": LATEST / "underlying_eod_prices.jsonl",
    "daily_option_universe": LATEST / "option_universe_eod.jsonl",
    "daily_option_quote": LATEST / "option_quote_eod.jsonl",

    "canonical_market_price": (
        REPO
        / "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
          "market_price/signalforge_qc_replay_market_price_behavior_input.json"
    ),

    "canonical_options": (
        REPO
        / "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
          "options_data/signalforge_option_contract_execution_features_v21.jsonl"
    ),

    "canonical_contract_outcomes": (
        REPO
        / "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
          "contract_outcomes/signalforge_qc_replay_contract_outcome_evidence.json"
    ),
}

OUTPUT_DIR = (
    REPO
    / "artifacts/stage41d5_canonical_daily_append_contract_audit"
)


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def read_jsonl(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            line = line.strip()

            if not line:
                continue

            value = json.loads(line)

            if isinstance(value, dict):
                rows.append(value)

            if limit is not None and len(rows) >= limit:
                break

    return rows


def jsonl_summary(path: Path) -> dict[str, Any]:
    sample_rows = read_jsonl(path, limit=200)

    fields: set[str] = set()
    null_counts: dict[str, int] = {}

    for row in sample_rows:
        fields.update(row.keys())

        for key, value in row.items():
            if value is None:
                null_counts[key] = null_counts.get(key, 0) + 1

    first_row = sample_rows[0] if sample_rows else None
    last_row = sample_rows[-1] if sample_rows else None

    return {
        "path": rel(path),
        "exists": path.exists(),
        "size_bytes": path.stat().st_size,
        "sample_row_count": len(sample_rows),
        "fields": sorted(fields),
        "null_counts_in_sample": dict(sorted(null_counts.items())),
        "first_row": first_row,
        "last_sample_row": last_row,
    }


def find_row_collections(
    value: Any,
    location: str = "$",
    results: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if results is None:
        results = []

    if isinstance(value, list):
        dict_rows = [item for item in value if isinstance(item, dict)]

        if dict_rows:
            fields: set[str] = set()

            for row in dict_rows[:200]:
                fields.update(row.keys())

            results.append({
                "location": location,
                "list_length": len(value),
                "dict_row_count": len(dict_rows),
                "fields": sorted(fields),
                "sample_row": dict_rows[0],
            })

        for index, item in enumerate(value[:20]):
            if isinstance(item, (dict, list)):
                find_row_collections(
                    item,
                    f"{location}[{index}]",
                    results,
                )

    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                find_row_collections(
                    item,
                    f"{location}.{key}",
                    results,
                )

    return results


def json_summary(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))

    top_level_keys = (
        sorted(value.keys())
        if isinstance(value, dict)
        else []
    )

    collections = find_row_collections(value)
    collections.sort(
        key=lambda row: (
            -row["dict_row_count"],
            row["location"],
        )
    )

    return {
        "path": rel(path),
        "exists": path.exists(),
        "size_bytes": path.stat().st_size,
        "top_level_type": type(value).__name__,
        "top_level_keys": top_level_keys,
        "row_collections": collections[:25],
    }


def join_daily_option_rows(
    universe_rows: list[dict[str, Any]],
    quote_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    keys = [
        "date",
        "underlying_symbol",
        "contract_symbol",
    ]

    joined: dict[tuple[Any, ...], dict[str, Any]] = {}

    for row in universe_rows:
        key = tuple(row.get(field) for field in keys)
        joined[key] = dict(row)

    for row in quote_rows:
        key = tuple(row.get(field) for field in keys)

        if key not in joined:
            joined[key] = {}

        joined[key].update(row)

    return list(joined.values())


def field_comparison(
    source_rows: list[dict[str, Any]],
    target_fields: set[str],
) -> dict[str, Any]:
    source_fields: set[str] = set()

    for row in source_rows[:200]:
        source_fields.update(row.keys())

    return {
        "source_fields": sorted(source_fields),
        "target_fields": sorted(target_fields),
        "common_fields": sorted(source_fields & target_fields),
        "source_only_fields": sorted(source_fields - target_fields),
        "target_only_fields": sorted(target_fields - source_fields),
        "common_field_count": len(source_fields & target_fields),
        "source_field_count": len(source_fields),
        "target_field_count": len(target_fields),
    }


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    blockers: list[str] = []
    warnings: list[str] = []

    for name, path in PATHS.items():
        if not path.exists():
            blockers.append(f"missing_path:{name}:{rel(path)}")

    if blockers:
        summary = {
            "adapter_type": "stage41d5_canonical_daily_append_contract_auditor",
            "artifact_type": "signalforge_stage41d5_canonical_daily_append_contract_audit",
            "is_ready": False,
            "blockers": blockers,
        }

        print(json.dumps(summary, indent=2, sort_keys=True))
        return 1

    daily_underlying = read_jsonl(PATHS["daily_underlying"])
    daily_universe = read_jsonl(PATHS["daily_option_universe"])
    daily_quotes = read_jsonl(PATHS["daily_option_quote"])

    joined_options = join_daily_option_rows(
        daily_universe,
        daily_quotes,
    )

    market_summary = json_summary(
        PATHS["canonical_market_price"]
    )

    options_summary = jsonl_summary(
        PATHS["canonical_options"]
    )

    outcomes_summary = json_summary(
        PATHS["canonical_contract_outcomes"]
    )

    market_collections = market_summary["row_collections"]

    if not market_collections:
        warnings.append(
            "no_list_of_dict_rows_found_in_canonical_market_price_json"
        )
        market_target_fields: set[str] = set()
    else:
        market_target_fields = set(
            market_collections[0]["fields"]
        )

    options_target_fields = set(
        options_summary["fields"]
    )

    option_null_fields = {}

    for field in [
        "open_interest",
        "implied_volatility",
        "delta",
        "gamma",
        "theta",
        "vega",
    ]:
        null_count = sum(
            1
            for row in joined_options
            if row.get(field) is None
        )

        option_null_fields[field] = {
            "null_count": null_count,
            "row_count": len(joined_options),
            "coverage": (
                1.0 - null_count / len(joined_options)
                if joined_options
                else 0.0
            ),
        }

    if any(
        result["coverage"] == 0.0
        for result in option_null_fields.values()
    ):
        warnings.append(
            "daily_option_smoke_missing_some_v21_enrichment_inputs"
        )

    summary = {
        "adapter_type": "stage41d5_canonical_daily_append_contract_auditor",
        "artifact_type": "signalforge_stage41d5_canonical_daily_append_contract_audit",
        "contract": "stage41d5_canonical_daily_append_contract_audit",
        "is_ready": len(blockers) == 0,
        "closure_state": (
            "canonical_daily_append_contracts_audited"
            if len(blockers) == 0
            else "canonical_daily_append_contract_audit_blocked"
        ),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,

        "daily_counts": {
            "underlying_row_count": len(daily_underlying),
            "option_universe_row_count": len(daily_universe),
            "option_quote_row_count": len(daily_quotes),
            "joined_option_row_count": len(joined_options),
        },

        "canonical_targets": {
            "market_price": market_summary,
            "options_data": options_summary,
            "contract_outcomes": outcomes_summary,
        },

        "field_comparisons": {
            "daily_underlying_to_canonical_market": field_comparison(
                daily_underlying,
                market_target_fields,
            ),
            "daily_joined_options_to_canonical_v21": field_comparison(
                joined_options,
                options_target_fields,
            ),
        },

        "daily_option_field_coverage": option_null_fields,

        "append_policy": {
            "market_price": (
                "transform_and_upsert_into_existing_json_row_collection"
            ),
            "options_data": (
                "join_universe_and_quote_then_run_v21_feature_adapter_and_upsert"
            ),
            "contract_outcomes": (
                "do_not_append_same_day_quotes; update only when outcome is observable"
            ),
            "write_mode": (
                "atomic_replace_with_backup_after_schema_validation"
            ),
        },

        "mutation_policy": "read_only_no_canonical_files_changed",
    }

    output_path = (
        OUTPUT_DIR
        / "signalforge_stage41d5_canonical_daily_append_contract_audit_summary.json"
    )

    output_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
