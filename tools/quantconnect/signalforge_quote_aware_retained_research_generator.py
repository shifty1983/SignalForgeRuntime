from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any


POLICY_VERSION = "historical_compact_v1"


def sha256_text(
    value: str,
) -> str:
    return hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()


def parse_quote_date(
    value: str,
) -> str:
    datetime.strptime(
        value,
        "%Y-%m-%d",
    )

    return value


def normalize_delta(
    symbol: str,
    value: Any,
) -> float:
    try:
        delta = float(value)
    except (
        TypeError,
        ValueError,
    ) as error:
        raise ValueError(
            f"Invalid target delta for {symbol}: {value!r}"
        ) from error

    if not math.isfinite(delta):
        raise ValueError(
            f"Non-finite target delta for {symbol}."
        )

    if delta == 0:
        raise ValueError(
            f"Target delta cannot be zero for {symbol}."
        )

    if abs(delta) > 1:
        raise ValueError(
            f"Target delta must be between -1 and 1 for {symbol}."
        )

    return delta


def parse_symbol_delta(
    value: str,
) -> tuple[str, float]:
    if "=" not in value:
        raise ValueError(
            "Symbol-delta values must use SYMBOL=DELTA."
        )

    symbol_text, delta_text = value.split(
        "=",
        1,
    )

    symbol = symbol_text.strip().upper()

    if not symbol:
        raise ValueError(
            "Symbol cannot be empty."
        )

    return (
        symbol,
        normalize_delta(
            symbol,
            delta_text,
        ),
    )


def load_target_delta_map(
    *,
    map_path: Path | None,
    inline_values: list[str],
    quote_date: str,
) -> dict[str, float]:
    target_deltas: dict[str, float] = {}

    if map_path is not None:
        payload = json.loads(
            map_path.read_text(
                encoding="utf-8-sig"
            )
        )

        if not isinstance(
            payload,
            dict,
        ):
            raise ValueError(
                "Target-delta map must be a JSON object."
            )

        map_quote_date = payload.get(
            "quote_date"
        )

        if (
            map_quote_date is not None
            and str(map_quote_date) != quote_date
        ):
            raise ValueError(
                "Target-delta map quote_date does not "
                "match --quote-date."
            )

        raw_map = payload.get(
            "target_deltas_by_symbol",
            payload,
        )

        if not isinstance(
            raw_map,
            dict,
        ):
            raise ValueError(
                "target_deltas_by_symbol must be an object."
            )

        for raw_symbol, raw_delta in raw_map.items():
            if raw_symbol in {
                "quote_date",
                "candidate_source",
                "policy_version",
            }:
                continue

            symbol = str(
                raw_symbol
            ).strip().upper()

            if not symbol:
                continue

            target_deltas[symbol] = normalize_delta(
                symbol,
                raw_delta,
            )

    for inline_value in inline_values:
        symbol, delta = parse_symbol_delta(
            inline_value
        )

        if (
            symbol in target_deltas
            and target_deltas[symbol] != delta
        ):
            raise ValueError(
                f"Conflicting target deltas for {symbol}."
            )

        target_deltas[symbol] = delta

    if not target_deltas:
        raise ValueError(
            "At least one dated symbol target delta is required."
        )

    return dict(
        sorted(
            target_deltas.items()
        )
    )


def line_start_offsets(
    source: str,
) -> list[int]:
    starts = [0]
    position = 0

    for line in source.splitlines(
        keepends=True
    ):
        position += len(line)
        starts.append(position)

    return starts


def node_span(
    source: str,
    node: ast.AST,
) -> tuple[int, int]:
    if (
        not hasattr(node, "lineno")
        or not hasattr(node, "end_lineno")
        or node.end_lineno is None
        or node.end_col_offset is None
    ):
        raise RuntimeError(
            "AST node does not contain source positions."
        )

    starts = line_start_offsets(
        source
    )

    start = (
        starts[node.lineno - 1]
        + node.col_offset
    )

    end = (
        starts[node.end_lineno - 1]
        + node.end_col_offset
    )

    return start, end


def top_level_assignment_values(
    source: str,
) -> dict[str, ast.AST]:
    tree = ast.parse(
        source
    )

    assignments: dict[str, ast.AST] = {}

    for node in tree.body:
        if isinstance(
            node,
            ast.Assign,
        ):
            if len(node.targets) != 1:
                continue

            target = node.targets[0]

            if isinstance(
                target,
                ast.Name,
            ):
                assignments[target.id] = (
                    node.value
                )

        elif isinstance(
            node,
            ast.AnnAssign,
        ):
            if (
                isinstance(
                    node.target,
                    ast.Name,
                )
                and node.value is not None
            ):
                assignments[
                    node.target.id
                ] = node.value

    return assignments


def replace_assignment_values(
    source: str,
    replacements: dict[str, str],
) -> str:
    assignments = top_level_assignment_values(
        source
    )

    missing = [
        name
        for name in replacements
        if name not in assignments
    ]

    if missing:
        raise RuntimeError(
            "Template is missing required assignments: "
            f"{missing}"
        )

    edits: list[
        tuple[int, int, str]
    ] = []

    for name, replacement in replacements.items():
        start, end = node_span(
            source,
            assignments[name],
        )

        edits.append(
            (
                start,
                end,
                replacement,
            )
        )

    updated = source

    for start, end, replacement in sorted(
        edits,
        reverse=True,
    ):
        updated = (
            updated[:start]
            + replacement
            + updated[end:]
        )

    return updated


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Generate a dated QuantConnect Research "
            "script that retains compact option rows "
            "inside QuantConnect before transport."
        )
    )

    default_template = (
        Path(__file__).resolve().parent
        / "templates"
        / (
            "signalforge_quote_aware_"
            "retained_research_template.py"
        )
    )

    parser.add_argument(
        "--template",
        default=str(
            default_template
        ),
    )

    parser.add_argument(
        "--quote-date",
        required=True,
        type=parse_quote_date,
    )

    parser.add_argument(
        "--target-deltas-json",
    )

    parser.add_argument(
        "--symbol-delta",
        action="append",
        default=[],
        help="Dated target delta using SYMBOL=DELTA.",
    )

    parser.add_argument(
        "--output-dir",
        required=True,
    )

    parser.add_argument(
        "--output-name",
    )

    args = parser.parse_args()

    template_path = Path(
        args.template
    )

    output_dir = Path(
        args.output_dir
    )

    map_path = (
        Path(
            args.target_deltas_json
        )
        if args.target_deltas_json
        else None
    )

    if not template_path.exists():
        raise FileNotFoundError(
            f"Template not found: {template_path}"
        )

    if (
        map_path is not None
        and not map_path.exists()
    ):
        raise FileNotFoundError(
            f"Target-delta map not found: {map_path}"
        )

    target_deltas = load_target_delta_map(
        map_path=map_path,
        inline_values=args.symbol_delta,
        quote_date=args.quote_date,
    )

    symbols = list(
        target_deltas
    )

    template_source = template_path.read_text(
        encoding="utf-8-sig"
    )

    required_markers = [
        (
            "SIGNALFORGE_RETENTION_POLICY_VERSION "
            '= "historical_compact_v1"'
        ),
        (
            "rows, retention_manifest = "
            "_sf_apply_retention("
        ),
        (
            "SIGNALFORGE_OPTION_RETENTION_MANIFEST"
        ),
        (
            "SIGNALFORGE_QUOTE_AWARE_OPTION_CHAIN_"
            "ZIP_BASE64_PART"
        ),
        (
            'payload[\n    "option_rows"\n] = rows'
        ),
    ]

    missing_markers = [
        marker
        for marker in required_markers
        if marker not in template_source
    ]

    if missing_markers:
        raise RuntimeError(
            "Template failed retained-policy validation. "
            f"Missing: {missing_markers}"
        )

    generated_source = replace_assignment_values(
        template_source,
        {
            "SYMBOLS": json.dumps(
                symbols,
                indent=2,
            ),
            "QUOTE_DATES": json.dumps(
                [args.quote_date],
                indent=2,
            ),
            (
                "SIGNALFORGE_TARGET_DELTAS_BY_SYMBOL"
            ): json.dumps(
                target_deltas,
                indent=2,
                sort_keys=True,
            ),
            (
                "MAX_ROWS_PER_SYMBOL_DATE"
            ): "None",
        },
    )

    retention_position = generated_source.index(
        "rows, retention_manifest = "
        "_sf_apply_retention("
    )

    serialization_position = generated_source.index(
        "raw = json.dumps(payload"
    )

    if (
        retention_position
        >= serialization_position
    ):
        raise RuntimeError(
            "Retention is not positioned before transport."
        )

    output_name = (
        args.output_name
        or (
            "quantconnect_quote_aware_retained_"
            + args.quote_date.replace(
                "-",
                "",
            )
            + ".py"
        )
    )

    output_path = (
        output_dir
        / output_name
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path.write_text(
        generated_source,
        encoding="utf-8",
        newline="\n",
    )

    report = {
        "adapter_type": (
            "signalforge_quote_aware_retained_"
            "research_script_generator"
        ),
        "artifact_type": (
            "signalforge_quote_aware_retained_"
            "research_script_generation"
        ),
        "is_ready": True,
        "policy_version": (
            POLICY_VERSION
        ),
        "quote_date": (
            args.quote_date
        ),
        "symbol_count": len(
            symbols
        ),
        "symbols": symbols,
        "target_deltas_by_symbol": (
            target_deltas
        ),
        "raw_extraction_row_cap": None,
        "retention_execution_location": (
            "inside_quantconnect_before_transport"
        ),
        "template_path": str(
            template_path
        ),
        "output_path": str(
            output_path
        ),
        "template_sha256": sha256_text(
            template_source
        ),
        "output_sha256": sha256_text(
            generated_source
        ),
        "canonical_mutation_policy": (
            "generator_only_no_append"
        ),
    }

    report_path = (
        output_dir
        / (
            "signalforge_retained_research_"
            "script_generation.json"
        )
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
        "\n--- Stage 41E17 retained "
        "Research generator compact ---"
    )

    print(
        json.dumps(
            report,
            indent=2,
            sort_keys=True,
        )
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
