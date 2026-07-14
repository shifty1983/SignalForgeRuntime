"""Generate requirement-aware retained QuantConnect Research scripts."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import pprint
import re
from pathlib import Path
from typing import Any


GENERATOR_POLICY_VERSION = (
    "requirement_retained_research_generator_v1"
)


def sha256_bytes(
    value: bytes,
) -> str:
    return hashlib.sha256(
        value
    ).hexdigest()


def sha256_json(
    value: Any,
) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    ).hexdigest()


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
            "AST node lacks source positions."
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


def assignment_values(
    source: str,
) -> dict[str, ast.AST]:
    tree = ast.parse(
        source
    )

    assignments: dict[
        str,
        ast.AST,
    ] = {}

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
                assignments[
                    target.id
                ] = node.value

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
    *,
    optional_names: set[str] | None = None,
) -> str:
    optional_names = (
        optional_names
        or set()
    )

    assignments = assignment_values(
        source
    )

    missing = [
        name
        for name in replacements
        if (
            name not in assignments
            and name not in optional_names
        )
    ]

    if missing:
        raise RuntimeError(
            "Template is missing required "
            f"assignments: {missing}"
        )

    edits = []

    for name, replacement in replacements.items():
        node = assignments.get(
            name
        )

        if node is None:
            continue

        start, end = node_span(
            source,
            node,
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


def load_bundle(
    path: Path,
) -> dict[str, Any]:
    payload = json.loads(
        path.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(
        payload,
        dict,
    ):
        raise ValueError(
            "Requirement bundle must be a JSON object."
        )

    required_fields = (
        "symbol",
        "decision_date",
        "strategy_contracts",
        "retention_requirements",
    )

    missing = [
        field
        for field in required_fields
        if field not in payload
    ]

    if missing:
        raise ValueError(
            "Requirement bundle is missing: "
            f"{missing}"
        )

    symbol = str(
        payload.get(
            "symbol"
        )
        or ""
    ).strip().upper()

    decision_date = str(
        payload.get(
            "decision_date"
        )
        or ""
    ).strip()

    requirements = payload.get(
        "retention_requirements"
    )

    contracts = payload.get(
        "strategy_contracts"
    )

    if not symbol:
        raise ValueError(
            "Requirement bundle has no symbol."
        )

    if not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}",
        decision_date,
    ):
        raise ValueError(
            "Requirement bundle decision_date "
            "must use YYYY-MM-DD."
        )

    if (
        not isinstance(
            requirements,
            list,
        )
        or not requirements
    ):
        raise ValueError(
            "Requirement bundle has no "
            "retention requirements."
        )

    if (
        not isinstance(
            contracts,
            list,
        )
        or not contracts
    ):
        raise ValueError(
            "Requirement bundle has no "
            "strategy contracts."
        )

    payload["symbol"] = symbol
    payload[
        "decision_date"
    ] = decision_date

    return payload


def requirement_retention_block(
    *,
    engine_source: str,
    engine_sha256: str,
    bundle: dict[str, Any],
    bundle_sha256: str,
) -> str:
    bundle_literal = pprint.pformat(
        bundle,
        sort_dicts=True,
        width=100,
    )

    engine_literal = repr(
        engine_source
    )

    return f'''
SIGNALFORGE_RETENTION_POLICY_VERSION = "contract_requirement_retention_v1"
SIGNALFORGE_RETENTION_ENGINE_SHA256 = {engine_sha256!r}
SIGNALFORGE_REQUIREMENT_BUNDLE_SHA256 = {bundle_sha256!r}

SIGNALFORGE_CONTRACT_REQUIREMENT_BUNDLE = {bundle_literal}

SIGNALFORGE_CONTRACT_REQUIREMENT_RETENTION_SOURCE = {engine_literal}

_sf_retention_namespace = {{}}

exec(
    SIGNALFORGE_CONTRACT_REQUIREMENT_RETENTION_SOURCE,
    _sf_retention_namespace,
)

_sf_pre_retention_option_row_count = len(rows)

_sf_retention_result = _sf_retention_namespace[
    "retain_option_rows"
](
    rows,
    bundle=SIGNALFORGE_CONTRACT_REQUIREMENT_BUNDLE,
    general_limit=100,
    requirement_limit=100,
    total_limit=200,
)

rows = _sf_retention_result[
    "retained_rows"
]

retention_manifest = _sf_retention_result[
    "manifest"
]

retention_manifest[
    "embedded_engine_sha256"
] = SIGNALFORGE_RETENTION_ENGINE_SHA256

retention_manifest[
    "requirement_bundle_sha256"
] = SIGNALFORGE_REQUIREMENT_BUNDLE_SHA256

retention_manifest[
    "pre_retention_option_row_count"
] = _sf_pre_retention_option_row_count

payload[
    "pre_retention_option_row_count"
] = _sf_pre_retention_option_row_count

payload[
    "option_rows"
] = rows

payload[
    "retention_manifest"
] = retention_manifest

payload[
    "contract_requirement_bundle"
] = SIGNALFORGE_CONTRACT_REQUIREMENT_BUNDLE

print(
    "SIGNALFORGE_OPTION_RETENTION_MANIFEST "
    + json.dumps(
        retention_manifest,
        sort_keys=True,
        separators=(",", ":"),
    )
)

'''


def replace_retention_region(
    source: str,
    block: str,
) -> str:
    start_match = re.search(
        r"(?m)^SIGNALFORGE_RETENTION_"
        r"POLICY_VERSION\s*=",
        source,
    )

    end_match = re.search(
        r"(?m)^[ \t]*start_label\s*=",
        source,
    )

    if start_match is None:
        raise RuntimeError(
            "Template retention-region start "
            "was not found."
        )

    if end_match is None:
        raise RuntimeError(
            "Template serialization boundary "
            "start_label was not found."
        )

    if start_match.start() >= end_match.start():
        raise RuntimeError(
            "Template retention region is invalid."
        )

    return (
        source[
            :start_match.start()
        ]
        + block
        + source[
            end_match.start():
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Generate a QuantConnect Research "
            "script with core requirement-aware "
            "option-chain retention."
        )
    )

    parser.add_argument(
        "--template",
        required=True,
    )

    parser.add_argument(
        "--retention-engine",
        required=True,
    )

    parser.add_argument(
        "--requirement-bundle",
        required=True,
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

    engine_path = Path(
        args.retention_engine
    )

    bundle_path = Path(
        args.requirement_bundle
    )

    output_dir = Path(
        args.output_dir
    )

    for path in (
        template_path,
        engine_path,
        bundle_path,
    ):
        if not path.exists():
            raise FileNotFoundError(
                f"Input not found: {path}"
            )

    template_source = (
        template_path.read_text(
            encoding="utf-8-sig"
        )
    )

    engine_source = (
        engine_path.read_text(
            encoding="utf-8-sig"
        )
    )

    bundle = load_bundle(
        bundle_path
    )

    symbol = bundle[
        "symbol"
    ]

    decision_date = bundle[
        "decision_date"
    ]

    engine_sha256 = sha256_bytes(
        engine_source.encode(
            "utf-8"
        )
    )

    bundle_sha256 = sha256_json(
        bundle
    )

    configured_source = (
        replace_assignment_values(
            template_source,
            {
                "SYMBOLS": repr(
                    [symbol]
                ),
                "QUOTE_DATES": repr(
                    [decision_date]
                ),
                (
                    "SIGNALFORGE_TARGET_"
                    "DELTAS_BY_SYMBOL"
                ): "{}",
                (
                    "MAX_ROWS_PER_SYMBOL_DATE"
                ): "None",
            },
            optional_names={
                (
                    "SIGNALFORGE_TARGET_"
                    "DELTAS_BY_SYMBOL"
                ),
            },
        )
    )

    block = requirement_retention_block(
        engine_source=engine_source,
        engine_sha256=engine_sha256,
        bundle=bundle,
        bundle_sha256=bundle_sha256,
    )

    generated_source = (
        replace_retention_region(
            configured_source,
            block,
        )
    )

    prohibited_markers = [
        (
            "rows, retention_manifest = "
            "_sf_apply_retention("
        ),
        (
            "historical_compact_v1"
        ),
    ]

    present_prohibited_markers = [
        marker
        for marker in prohibited_markers
        if marker in generated_source
    ]

    if present_prohibited_markers:
        raise RuntimeError(
            "Generated script still contains old "
            "retention markers: "
            f"{present_prohibited_markers}"
        )

    required_markers = [
        (
            "SIGNALFORGE_CONTRACT_"
            "REQUIREMENT_BUNDLE"
        ),
        (
            "SIGNALFORGE_CONTRACT_"
            "REQUIREMENT_RETENTION_SOURCE"
        ),
        (
            '"retain_option_rows"'
        ),
        (
            "SIGNALFORGE_OPTION_"
            "RETENTION_MANIFEST"
        ),
        (
            "contract_requirement_"
            "retention_v1"
        ),
        (
            "pre_retention_option_row_count"
        ),
    ]

    missing_markers = [
        marker
        for marker in required_markers
        if marker not in generated_source
    ]

    if missing_markers:
        raise RuntimeError(
            "Generated script is missing "
            f"required markers: {missing_markers}"
        )

    retention_position = (
        generated_source.index(
            "_sf_retention_result ="
        )
    )

    serialization_position = (
        generated_source.index(
            "start_label"
        )
    )

    if (
        retention_position
        >= serialization_position
    ):
        raise RuntimeError(
            "Retention does not occur before "
            "serialization."
        )

    output_name = (
        args.output_name
        or (
            "quantconnect_quote_aware_"
            "requirement_retained_"
            + symbol.lower()
            + "_"
            + decision_date.replace(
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
            "requirement_retained_"
            "research_script_generator"
        ),
        "artifact_type": (
            "signalforge_requirement_retained_"
            "research_script_generation"
        ),
        "is_ready": True,
        "generator_policy_version": (
            GENERATOR_POLICY_VERSION
        ),
        "retention_policy_version": (
            "contract_requirement_retention_v1"
        ),
        "symbol": symbol,
        "decision_date": decision_date,
        "strategy_count": len(
            bundle.get(
                "strategies",
                [],
            )
        ),
        "strategy_contract_count": len(
            bundle[
                "strategy_contracts"
            ]
        ),
        "retention_requirement_count": len(
            bundle[
                "retention_requirements"
            ]
        ),
        "raw_extraction_row_cap": None,
        "retention_execution_location": (
            "inside_quantconnect_before_transport"
        ),
        "retention_engine_source": str(
            engine_path
        ),
        "retention_engine_sha256": (
            engine_sha256
        ),
        "requirement_bundle_source": str(
            bundle_path
        ),
        "requirement_bundle_sha256": (
            bundle_sha256
        ),
        "template_path": str(
            template_path
        ),
        "output_path": str(
            output_path
        ),
        "output_sha256": sha256_bytes(
            generated_source.encode(
                "utf-8"
            )
        ),
        "policy_guards": {
            "uses_core_retention_engine_source": True,
            "uses_execution_map_requirements": True,
            "uses_single_target_delta": False,
            "uses_top_contract_delta": False,
            "retention_before_serialization": True,
            "bounded_transport_limit": 200,
        },
        "canonical_mutation_policy": (
            "generator_only_no_append"
        ),
    }

    report_path = (
        output_dir
        / (
            "signalforge_requirement_retained_"
            "research_script_generation.json"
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
        "\n--- Stage 41E29 requirement-retained "
        "Research generator compact ---"
    )

    print(
        json.dumps(
            report,
            indent=2,
            sort_keys=True,
        )
    )

    print(
        "\nGenerated script:",
        output_path,
    )

    print(
        "Report:",
        report_path,
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
