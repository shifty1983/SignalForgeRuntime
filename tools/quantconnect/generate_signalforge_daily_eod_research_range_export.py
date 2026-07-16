from __future__ import annotations

import argparse
import ast
import json
import pprint
import subprocess
import sys
import textwrap
from datetime import date
from pathlib import Path
from typing import Any

from generate_signalforge_daily_eod_research_export import (
    CONFIG_BEGIN,
    CONFIG_END,
    load_ingestion_universe,
    replace_generated_config,
    sha256_path,
    write_json,
)


EXECUTION_MARKER = "run_date, bundles = validate_configuration()"
MAX_BATCH_SIZE = 40
EXACT_QUOTE_EXPORT_MODE = "exact_contract_quote_bar_history_v2"



def validate_exact_quote_template(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(path)

    source = path.read_text(encoding="utf-8-sig")
    required_markers = (
        "History[QuoteBar]",
        "RemoveSecurity",
        "def _bar_component_price",
        "def _bar_bid_ask_mid",
        "quote_resolution_state",
    )
    missing = [
        marker
        for marker in required_markers
        if marker not in source
    ]

    if missing:
        raise RuntimeError(
            "Exact quote template is missing required markers: "
            + ", ".join(missing)
        )

    helper = source.split(
        "def _bar_bid_ask_mid",
        1,
    )[1].split(
        "def _quote_bar_quality_score",
        1,
    )[0]
    bid_fallback = helper.split(
        "if bid is None:",
        1,
    )[1].split(
        "if ask is None:",
        1,
    )[0]
    ask_fallback = helper.split(
        "if ask is None:",
        1,
    )[1].split(
        "if (",
        1,
    )[0]

    if '"Close"' in bid_fallback:
        raise RuntimeError(
            "Exact quote template uses generic Close as bid."
        )

    if '"Close"' in ask_fallback:
        raise RuntimeError(
            "Exact quote template uses generic Close as ask."
        )

    return {
        "path": str(path.resolve()),
        "sha256": sha256_path(path),
        "option_quote_export_mode": EXACT_QUOTE_EXPORT_MODE,
        "typed_quote_history_present": True,
        "remove_security_present": True,
        "generic_close_side_fallback_absent": True,
    }

def normalize_run_dates(values: list[str]) -> list[str]:
    normalized: list[str] = []

    for raw_value in values:
        text = str(raw_value or "").strip()[:10]

        try:
            parsed = date.fromisoformat(text)
        except ValueError as error:
            raise RuntimeError(
                f"Invalid --run-date value {raw_value!r}; "
                "expected YYYY-MM-DD."
            ) from error

        normalized.append(parsed.isoformat())

    if not normalized:
        raise RuntimeError("At least one --run-date is required.")

    if len(normalized) > MAX_BATCH_SIZE:
        raise RuntimeError(
            f"A Research batch may contain at most {MAX_BATCH_SIZE} dates; "
            f"received {len(normalized)}."
        )

    if len(set(normalized)) != len(normalized):
        raise RuntimeError("--run-date contains duplicate dates.")

    if normalized != sorted(normalized):
        raise RuntimeError("--run-date values must be chronological.")

    return normalized


def build_generated_config(
    *,
    run_dates: list[str],
    symbols: list[str],
) -> str:
    symbols_text = pprint.pformat(
        symbols,
        width=100,
        compact=True,
    )

    run_dates_text = pprint.pformat(
        run_dates,
        width=100,
        compact=True,
    )

    return "\n".join(
        [
            CONFIG_BEGIN,
            "RUN_DATES = " + run_dates_text,
            "RUN_DATE = RUN_DATES[0]",
            "",
            "# Deduplicated union of config/universes.yaml",
            "# groups listed under ingestion_universes.",
            "INGESTION_SYMBOLS = " + symbols_text,
            "",
            "def _signalforge_build_contract_requirement_bundles(",
            "    run_date_text,",
            "):",
            "    return [",
            "        {",
            '            "contract": "dated_symbol_contract_requirement_bundle",',
            '            "symbol": symbol,',
            '            "decision_date": run_date_text,',
            '            "source_boundary": (',
            '                "universes_yaml_ingestion_universe_broad_surface"',
            "            ),",
            '            "strategies": [],',
            '            "strategy_contracts": [],',
            '            "retention_requirements": [],',
            "        }",
            "        for symbol in INGESTION_SYMBOLS",
            "    ]",
            "",
            "CONTRACT_REQUIREMENT_BUNDLES = (",
            "    _signalforge_build_contract_requirement_bundles(",
            "        RUN_DATE",
            "    )",
            ")",
            CONFIG_END,
        ]
    )


def wrap_single_date_execution(
    *,
    source: str,
    run_dates: list[str],
) -> str:
    marker_count = source.count(EXECUTION_MARKER)

    if marker_count != 1:
        raise RuntimeError(
            "Expected exactly one single-date execution marker; "
            f"found {marker_count}."
        )

    marker_index = source.index(EXECUTION_MARKER)
    prefix = source[:marker_index]
    execution_tail = source[marker_index:]

    indented_tail = textwrap.indent(
        execution_tail.rstrip() + "\n",
        "    ",
    )

    run_dates_json = json.dumps(
        run_dates,
        separators=(",", ":"),
    )

    batch_footer = f'''\n\ndef _signalforge_run_single_date_export(
    run_date_text,
):
    global RUN_DATE
    global CONTRACT_REQUIREMENT_BUNDLES

    RUN_DATE = str(run_date_text)[:10]
    CONTRACT_REQUIREMENT_BUNDLES = (
        _signalforge_build_contract_requirement_bundles(
            RUN_DATE
        )
    )

{indented_tail}

print("SF_BATCH_JSONL_BEGIN")
print(
    "SF_BATCH_MANIFEST "
    + json.dumps(
        {{
            "artifact_type": (
                "signalforge_qc_research_daily_eod_batch"
            ),
            "batch_size": len(RUN_DATES),
            "run_dates": RUN_DATES,
        }},
        separators=(",", ":"),
        sort_keys=True,
    )
)

for _signalforge_batch_index, _signalforge_batch_date in enumerate(
    RUN_DATES
):
    print(
        "SF_BATCH_DATE_BEGIN "
        + _signalforge_batch_date
    )

    _signalforge_run_single_date_export(
        _signalforge_batch_date
    )

    print(
        "SF_BATCH_DATE_END "
        + _signalforge_batch_date
    )

print("SF_BATCH_JSONL_END")
'''

    generated = prefix + batch_footer

    tree = ast.parse(
        generated,
        filename="generated_signalforge_daily_eod_research_range_export.py",
    )

    function_names = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    ]

    if function_names.count("_signalforge_run_single_date_export") != 1:
        raise RuntimeError(
            "Generated range script does not contain exactly one "
            "single-date execution wrapper."
        )

    if generated.count("SF_BATCH_JSONL_BEGIN") != 1:
        raise RuntimeError("Generated range script batch marker count is invalid.")

    if run_dates_json not in json.dumps(run_dates, separators=(",", ":")):
        raise RuntimeError("Internal run-date serialization validation failed.")

    return generated


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Generate one QuantConnect Research script that exports "
            "several SignalForge daily EOD sessions while preserving "
            "one transport block and manifest per date."
        )
    )

    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument(
        "--exact-quote-template",
        required=True,
        type=Path,
    )
    parser.add_argument("--universe-yaml", required=True, type=Path)
    parser.add_argument(
        "--run-date",
        required=True,
        action="append",
        dest="run_dates",
    )
    parser.add_argument("--output-script", required=True, type=Path)
    parser.add_argument("--manifest", type=Path, default=None)

    return parser


def main() -> int:
    args = build_parser().parse_args()

    run_dates = normalize_run_dates(args.run_dates)
    template_path = args.template.resolve()
    exact_quote_template_path = (
        args.exact_quote_template.resolve()
    )
    universe_path = args.universe_yaml.resolve()
    output_script_path = args.output_script.resolve()

    if not template_path.exists():
        raise FileNotFoundError(template_path)

    if not universe_path.exists():
        raise FileNotFoundError(universe_path)

    exact_quote_template = validate_exact_quote_template(
        exact_quote_template_path
    )

    universe_report = load_ingestion_universe(universe_path)
    symbols = universe_report["symbols"]

    if not symbols:
        raise RuntimeError("The ingestion universe resolved to zero symbols.")

    template_source = template_path.read_text(encoding="utf-8-sig")

    expected_mode_line = (
        'OPTION_QUOTE_EXPORT_MODE = '
        '"exact_contract_quote_bar_history_v2"'
    )
    if expected_mode_line not in template_source:
        raise RuntimeError(
            "Daily EOD template does not declare the required "
            "exact option quote export mode."
        )

    generated_config = build_generated_config(
        run_dates=run_dates,
        symbols=symbols,
    )

    configured_source = replace_generated_config(
        template_source=template_source,
        generated_config=generated_config,
    )

    generated_source = wrap_single_date_execution(
        source=configured_source,
        run_dates=run_dates,
    )

    output_script_path.parent.mkdir(parents=True, exist_ok=True)
    output_script_path.write_text(generated_source, encoding="utf-8")

    manifest_path = (
        args.manifest.resolve()
        if args.manifest is not None
        else output_script_path.with_suffix(".manifest.json")
    )

    manifest: dict[str, Any] = {
        "adapter_type": "signalforge_daily_eod_research_range_export_generator",
        "artifact_type": "signalforge_daily_eod_research_range_export_plan",
        "is_ready": True,
        "run_dates": run_dates,
        "batch_size": len(run_dates),
        "first_run_date": run_dates[0],
        "last_run_date": run_dates[-1],
        "symbol_source": "config_universes_yaml_ingestion_universes",
        "universe_yaml": str(universe_path),
        "universe_yaml_sha256": sha256_path(universe_path),
        "ingestion_group_count": universe_report["ingestion_group_count"],
        "raw_symbol_membership_count": universe_report[
            "raw_symbol_membership_count"
        ],
        "duplicate_membership_symbol_count": universe_report[
            "duplicate_membership_symbol_count"
        ],
        "symbol_count": universe_report["unique_symbol_count"],
        "symbols": symbols,
        "template": str(template_path),
        "template_sha256": sha256_path(template_path),
        "exact_quote_template": exact_quote_template["path"],
        "exact_quote_template_sha256": exact_quote_template["sha256"],
        "option_quote_export_mode": exact_quote_template[
            "option_quote_export_mode"
        ],
        "exact_quote_template_validation": exact_quote_template,
        "output_script": str(output_script_path),
        "output_script_sha256": sha256_path(output_script_path),
        "expected_object_store_base_keys": [
            "signalforge/daily/" + item.replace("-", "")
            for item in run_dates
        ],
        "expected_output_files_per_date": [
            "underlying_eod_prices.json",
            "option_universe_eod.json",
            "option_quote_eod.json",
            "manifest.json",
        ],
        "batch_transport_policy": (
            "one_independent_sf_chunk_transport_block_per_run_date"
        ),
        "maximum_batch_size": MAX_BATCH_SIZE,
        "policy_guards": {
            "canonical_mutation": False,
            "source_raw_mutation": False,
            "universe_yaml_mutation": False,
            "template_configuration_mutation": False,
            "generated_script_only": True,
            "daily_manifests_preserved": True,
            "daily_transport_blocks_preserved": True,
        },
    }

    write_json(manifest_path, manifest)

    compact = {
        "is_ready": True,
        "run_dates": run_dates,
        "batch_size": len(run_dates),
        "generated_symbol_count": manifest["symbol_count"],
        "option_quote_export_mode": manifest[
            "option_quote_export_mode"
        ],
        "exact_quote_template_sha256": manifest[
            "exact_quote_template_sha256"
        ],
        "output_script": str(output_script_path),
        "output_script_sha256": manifest["output_script_sha256"],
        "manifest": str(manifest_path),
        "transport_policy": manifest["batch_transport_policy"],
    }

    print("\n--- SignalForge multi-date Research generation ---")
    print(json.dumps(compact, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
