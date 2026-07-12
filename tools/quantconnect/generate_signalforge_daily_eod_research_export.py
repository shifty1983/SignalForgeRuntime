from __future__ import annotations

import argparse
import hashlib
import json
import pprint
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import yaml


CONFIG_BEGIN = (
    "# SIGNALFORGE_GENERATED_CONFIG_BEGIN"
)

CONFIG_END = (
    "# SIGNALFORGE_GENERATED_CONFIG_END"
)

SYMBOL_PATTERN = re.compile(
    r"^[A-Z][A-Z0-9.\-]{0,14}$"
)


def sha256_path(
    path: Path,
) -> str:
    hasher = hashlib.sha256()

    with path.open(
        "rb"
    ) as handle:
        while True:
            chunk = handle.read(
                8 * 1024 * 1024
            )

            if not chunk:
                break

            hasher.update(
                chunk
            )

    return hasher.hexdigest()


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


def normalize_symbol(
    value: Any,
) -> str:
    text = str(
        value or ""
    ).strip().upper()

    if not text:
        raise RuntimeError(
            "Universe contains an empty symbol."
        )

    if not SYMBOL_PATTERN.fullmatch(
        text
    ):
        raise RuntimeError(
            "Universe contains an invalid symbol: "
            f"{value!r}"
        )

    return text


def load_ingestion_universe(
    path: Path,
) -> dict[str, Any]:
    config = yaml.safe_load(
        path.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(
        config,
        dict,
    ):
        raise RuntimeError(
            "universes.yaml must contain "
            "a top-level mapping."
        )

    ingestion_groups = config.get(
        "ingestion_universes"
    )

    if not isinstance(
        ingestion_groups,
        list,
    ):
        raise RuntimeError(
            "ingestion_universes must be a list."
        )

    normalized_groups = []

    for raw_group in ingestion_groups:
        group = str(
            raw_group or ""
        ).strip()

        if not group:
            raise RuntimeError(
                "ingestion_universes contains "
                "an empty group name."
            )

        normalized_groups.append(
            group
        )

    if len(
        normalized_groups
    ) != len(
        set(normalized_groups)
    ):
        duplicate_groups = sorted(
            group
            for group, count
            in Counter(
                normalized_groups
            ).items()
            if count > 1
        )

        raise RuntimeError(
            "ingestion_universes contains "
            "duplicate groups: "
            + ", ".join(
                duplicate_groups
            )
        )

    universe_groups = config.get(
        "universes"
    )

    if not isinstance(
        universe_groups,
        dict,
    ):
        raise RuntimeError(
            "universes must be a mapping."
        )

    missing_groups = sorted(
        set(normalized_groups)
        - set(
            str(key)
            for key in universe_groups
        )
    )

    if missing_groups:
        raise RuntimeError(
            "ingestion_universes references "
            "missing universe groups: "
            + ", ".join(
                missing_groups
            )
        )

    symbol_memberships: list[
        tuple[str, str]
    ] = []

    group_reports = []

    for group_name in normalized_groups:
        group_value = universe_groups[
            group_name
        ]

        if not isinstance(
            group_value,
            dict,
        ):
            raise RuntimeError(
                f"Universe group {group_name!r} "
                "must be a mapping."
            )

        raw_symbols = group_value.get(
            "symbols"
        )

        if not isinstance(
            raw_symbols,
            list,
        ):
            raise RuntimeError(
                f"Universe group {group_name!r} "
                "must contain a symbols list."
            )

        group_symbols = []

        for raw_symbol in raw_symbols:
            symbol = normalize_symbol(
                raw_symbol
            )

            group_symbols.append(
                symbol
            )

            symbol_memberships.append(
                (
                    group_name,
                    symbol,
                )
            )

        duplicate_symbols_inside_group = sorted(
            symbol
            for symbol, count
            in Counter(
                group_symbols
            ).items()
            if count > 1
        )

        if duplicate_symbols_inside_group:
            raise RuntimeError(
                f"Universe group {group_name!r} "
                "contains duplicate symbols: "
                + ", ".join(
                    duplicate_symbols_inside_group
                )
            )

        group_reports.append({
            "group": group_name,
            "symbol_count": len(
                group_symbols
            ),
            "symbols": sorted(
                group_symbols
            ),
        })

    membership_counts = Counter(
        symbol
        for _group, symbol
        in symbol_memberships
    )

    symbols = sorted(
        membership_counts
    )

    symbol_groups = {
        symbol: sorted(
            group
            for group, member_symbol
            in symbol_memberships
            if member_symbol == symbol
        )
        for symbol in symbols
    }

    duplicate_membership_symbols = {
        symbol: {
            "membership_count": count,
            "groups": symbol_groups[
                symbol
            ],
        }
        for symbol, count
        in sorted(
            membership_counts.items()
        )
        if count > 1
    }

    return {
        "ingestion_groups": (
            normalized_groups
        ),
        "ingestion_group_count": len(
            normalized_groups
        ),
        "raw_symbol_membership_count": len(
            symbol_memberships
        ),
        "unique_symbol_count": len(
            symbols
        ),
        "symbols": symbols,
        "group_reports": group_reports,
        "duplicate_membership_symbol_count": len(
            duplicate_membership_symbols
        ),
        "duplicate_membership_symbols": (
            duplicate_membership_symbols
        ),
        "symbol_groups": symbol_groups,
    }


def build_generated_config(
    *,
    run_date: str,
    symbols: list[str],
) -> str:
    """
    Emit the ingestion universe compactly.

    The generated QuantConnect script creates one empty broad-surface
    requirement bundle per symbol at runtime. This avoids expanding 194
    nearly identical dictionaries into the Research notebook source.
    """

    symbols_text = pprint.pformat(
        symbols,
        width=100,
        compact=True,
    )

    return "\n".join([
        CONFIG_BEGIN,
        f"RUN_DATE = {run_date!r}",
        "",
        "# Deduplicated union of config/universes.yaml",
        "# groups listed under ingestion_universes.",
        "INGESTION_SYMBOLS = "
        + symbols_text,
        "",
        "CONTRACT_REQUIREMENT_BUNDLES = [",
        "    {",
        '        "contract": "dated_symbol_contract_requirement_bundle",',
        '        "symbol": symbol,',
        '        "decision_date": RUN_DATE,',
        '        "source_boundary": (',
        '            "universes_yaml_ingestion_universe_broad_surface"',
        "        ),",
        '        "strategies": [],',
        '        "strategy_contracts": [],',
        '        "retention_requirements": [],',
        "    }",
        "    for symbol in INGESTION_SYMBOLS",
        "]",
        CONFIG_END,
    ])


def replace_generated_config(
    *,
    template_source: str,
    generated_config: str,
) -> str:
    begin_index = template_source.find(
        CONFIG_BEGIN
    )

    end_index = template_source.find(
        CONFIG_END
    )

    if begin_index < 0:
        raise RuntimeError(
            "Template configuration start "
            "marker was not found."
        )

    if end_index < 0:
        raise RuntimeError(
            "Template configuration end "
            "marker was not found."
        )

    if end_index <= begin_index:
        raise RuntimeError(
            "Template configuration markers "
            "are out of order."
        )

    end_index += len(
        CONFIG_END
    )

    return (
        template_source[
            :begin_index
        ]
        + generated_config
        + template_source[
            end_index:
        ]
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Generate a dated SignalForge "
            "QuantConnect Research daily EOD "
            "exporter from config/universes.yaml."
        )
    )

    parser.add_argument(
        "--template",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--universe-yaml",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--run-date",
        required=True,
    )

    parser.add_argument(
        "--output-script",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    try:
        run_date = date.fromisoformat(
            str(
                args.run_date
            )[:10]
        )

    except ValueError as error:
        raise RuntimeError(
            "--run-date must be YYYY-MM-DD."
        ) from error

    template_path = (
        args.template.resolve()
    )

    universe_path = (
        args.universe_yaml.resolve()
    )

    output_script_path = (
        args.output_script.resolve()
    )

    if not template_path.exists():
        raise FileNotFoundError(
            template_path
        )

    if not universe_path.exists():
        raise FileNotFoundError(
            universe_path
        )

    universe_report = (
        load_ingestion_universe(
            universe_path
        )
    )

    symbols = universe_report[
        "symbols"
    ]

    if not symbols:
        raise RuntimeError(
            "The ingestion universe resolved "
            "to zero symbols."
        )

    template_source = (
        template_path.read_text(
            encoding="utf-8-sig"
        )
    )

    generated_config = (
        build_generated_config(
            run_date=(
                run_date.isoformat()
            ),
            symbols=symbols,
        )
    )

    generated_source = (
        replace_generated_config(
            template_source=(
                template_source
            ),
            generated_config=(
                generated_config
            ),
        )
    )

    output_script_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_script_path.write_text(
        generated_source,
        encoding="utf-8",
    )

    manifest_path = (
        args.manifest.resolve()
        if args.manifest is not None
        else output_script_path.with_suffix(
            ".manifest.json"
        )
    )

    manifest = {
        "adapter_type": (
            "signalforge_daily_eod_"
            "research_export_generator"
        ),
        "artifact_type": (
            "signalforge_daily_eod_"
            "research_export_plan"
        ),
        "is_ready": True,
        "run_date": run_date.isoformat(),
        "symbol_source": (
            "config_universes_yaml_"
            "ingestion_universes"
        ),
        "universe_yaml": str(
            universe_path
        ),
        "universe_yaml_sha256": (
            sha256_path(
                universe_path
            )
        ),
        "ingestion_group_count": (
            universe_report[
                "ingestion_group_count"
            ]
        ),
        "ingestion_groups": (
            universe_report[
                "ingestion_groups"
            ]
        ),
        "raw_symbol_membership_count": (
            universe_report[
                "raw_symbol_membership_count"
            ]
        ),
        "symbol_count": (
            universe_report[
                "unique_symbol_count"
            ]
        ),
        "symbols": symbols,
        "group_reports": (
            universe_report[
                "group_reports"
            ]
        ),
        "duplicate_membership_symbol_count": (
            universe_report[
                "duplicate_membership_symbol_count"
            ]
        ),
        "duplicate_membership_symbols": (
            universe_report[
                "duplicate_membership_symbols"
            ]
        ),
        "template": str(
            template_path
        ),
        "template_sha256": (
            sha256_path(
                template_path
            )
        ),
        "output_script": str(
            output_script_path
        ),
        "output_script_sha256": (
            sha256_path(
                output_script_path
            )
        ),
        "expected_object_store_base_key": (
            "signalforge/daily/"
            + run_date.strftime(
                "%Y%m%d"
            )
        ),
        "expected_output_files": [
            "underlying_eod_prices.json",
            "option_universe_eod.json",
            "option_quote_eod.json",
            "manifest.json",
        ],
        "retention_mode": (
            "broad_surface_empty_"
            "requirement_bundles"
        ),
        "option_absence_policy": (
            "warning_when_no_strategy_"
            "requirements"
        ),
        "retention_limits": {
            "general_limit": 100,
            "requirement_limit": 100,
            "total_limit": 200,
        },
        "policy_guards": {
            "canonical_mutation": False,
            "source_raw_mutation": False,
            "universe_yaml_mutation": False,
            "template_configuration_mutation": False,
            "generated_script_only": True,
        },
    }

    write_json(
        manifest_path,
        manifest,
    )

    compact = {
        "is_ready": (
            manifest[
                "is_ready"
            ]
        ),
        "run_date": (
            manifest[
                "run_date"
            ]
        ),
        "symbol_source": (
            manifest[
                "symbol_source"
            ]
        ),
        "ingestion_group_count": (
            manifest[
                "ingestion_group_count"
            ]
        ),
        "raw_symbol_membership_count": (
            manifest[
                "raw_symbol_membership_count"
            ]
        ),
        "duplicate_membership_symbol_count": (
            manifest[
                "duplicate_membership_symbol_count"
            ]
        ),
        "generated_symbol_count": (
            manifest[
                "symbol_count"
            ]
        ),
        "symbols_first_30": (
            symbols[:30]
        ),
        "expected_object_store_base_key": (
            manifest[
                "expected_object_store_base_key"
            ]
        ),
        "output_script": (
            manifest[
                "output_script"
            ]
        ),
        "output_script_sha256": (
            manifest[
                "output_script_sha256"
            ]
        ),
        "manifest": str(
            manifest_path
        ),
        "option_absence_policy": (
            manifest[
                "option_absence_policy"
            ]
        ),
        "policy_guards": (
            manifest[
                "policy_guards"
            ]
        ),
    }

    print(
        "\n--- SignalForge YAML-driven "
        "daily EOD generation ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
