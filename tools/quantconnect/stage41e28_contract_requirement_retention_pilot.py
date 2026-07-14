from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from signalforge.engines.options.contract_requirement_retention import (
    POLICY_VERSION,
    retain_option_rows,
)
from signalforge.engines.options.strategy_contract_requirements import (
    compile_all_strategy_contract_requirements,
)


REPO_ROOT = Path.cwd()

CONSOLE_PATH = (
    REPO_ROOT
    / "artifacts"
    / "stage41e11_spy_research_parity"
    / "research_console_output.txt"
)

EXECUTION_MAP_PATH = (
    REPO_ROOT
    / "config"
    / "options_execution"
    / "base_strategy_execution_map_v1.json"
)

OUTPUT_DIR = (
    REPO_ROOT
    / "artifacts"
    / "stage41e28_contract_requirement_retention"
)

OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True,
)

MARKER = (
    "SIGNALFORGE_QUOTE_AWARE_"
    "OPTION_CHAIN_ZIP_BASE64_PART"
)


def load_full_chain_from_console(
    path: Path,
) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(
            f"Research console output not found: {path}"
        )

    parts = []

    for order, line in enumerate(
        path.read_text(
            encoding="utf-8-sig",
            errors="replace",
        ).splitlines()
    ):
        if MARKER not in line:
            continue

        tail = line.split(
            MARKER,
            1,
        )[1].strip()

        tokens = re.findall(
            r"[A-Za-z0-9+/=]{80,}",
            tail,
        )

        if not tokens:
            continue

        chunk = tokens[-1]

        prefix = tail[
            :tail.rfind(chunk)
        ]

        numbers = [
            int(value)
            for value in re.findall(
                r"\d+",
                prefix,
            )
        ]

        part_number = (
            numbers[0]
            if numbers
            else order + 1
        )

        parts.append(
            (
                part_number,
                chunk,
            )
        )

    if not parts:
        raise RuntimeError(
            "No full-chain ZIP chunks were found."
        )

    parts.sort(
        key=lambda item: item[0]
    )

    encoded = "".join(
        chunk
        for _part, chunk
        in parts
    )

    archive_bytes = base64.b64decode(
        encoded
    )

    with zipfile.ZipFile(
        io.BytesIO(
            archive_bytes
        )
    ) as archive:
        json_names = [
            name
            for name in archive.namelist()
            if name.lower().endswith(
                ".json"
            )
        ]

        if not json_names:
            raise RuntimeError(
                "ZIP archive contains no JSON payload."
            )

        payload = json.loads(
            archive.read(
                json_names[0]
            ).decode(
                "utf-8-sig"
            )
        )

    rows = payload.get(
        "option_rows"
    )

    if not isinstance(
        rows,
        list,
    ):
        raise RuntimeError(
            "Decoded payload has no option_rows list."
        )

    return [
        row
        for row in rows
        if isinstance(
            row,
            dict,
        )
    ]


compiled = (
    compile_all_strategy_contract_requirements(
        EXECUTION_MAP_PATH
    )
)

strategy_contracts = []
retention_requirements = []

for strategy, contract in sorted(
    compiled.items()
):
    contract_view = {
        "strategy": strategy,
        "right_hint": (
            contract.get(
                "right_hint"
            )
        ),
        "right_resolution": (
            contract[
                "right_resolution"
            ]
        ),
        "position_type": (
            contract.get(
                "position_type"
            )
        ),
        "directional_bias": (
            contract.get(
                "directional_bias"
            )
        ),
        "structure": (
            contract[
                "structure"
            ]
        ),
        "requirements": (
            contract[
                "requirements"
            ]
        ),
    }

    strategy_contracts.append(
        contract_view
    )

    for requirement in contract[
        "requirements"
    ]:
        retention_requirements.append({
            "strategy": strategy,
            "right_hint": (
                contract.get(
                    "right_hint"
                )
            ),
            "right_resolution": (
                contract[
                    "right_resolution"
                ]
            ),
            **requirement,
        })


bundle = {
    "contract": (
        "dated_symbol_contract_"
        "requirement_bundle"
    ),
    "symbol": "SPY",
    "decision_date": "2026-07-09",
    "strategies": sorted(
        compiled
    ),
    "strategy_count": len(
        compiled
    ),
    "strategy_contract_count": len(
        strategy_contracts
    ),
    "strategy_contracts": (
        strategy_contracts
    ),
    "retention_requirement_count": len(
        retention_requirements
    ),
    "retention_requirements": (
        retention_requirements
    ),
    "source_boundary": (
        "stage41e28_all_strategy_"
        "local_pilot"
    ),
}


full_chain_rows = (
    load_full_chain_from_console(
        CONSOLE_PATH
    )
)

result = retain_option_rows(
    full_chain_rows,
    bundle=bundle,
    general_limit=100,
    requirement_limit=100,
    total_limit=200,
)

manifest = result[
    "manifest"
]

retained_rows = result[
    "retained_rows"
]


selector_counts = {}

for item in manifest[
    "requirement_coverage"
]:
    selector = item[
        "selector"
    ]

    selector_counts[
        selector
    ] = (
        selector_counts.get(
            selector,
            0,
        )
        + 1
    )


blockers = []

if len(
    full_chain_rows
) != 4100:
    blockers.append(
        "unexpected_source_chain_row_count"
    )

if manifest[
    "hard_filter_pass_count"
] != 1703:
    blockers.append(
        "historical_hard_filter_"
        "parity_failed"
    )

if manifest[
    "final_retained_count"
] != 200:
    blockers.append(
        "retained_row_count_not_200"
    )

if manifest[
    "final_unique_contract_count"
] != 200:
    blockers.append(
        "retained_contracts_not_unique"
    )

if manifest[
    "uncovered_requirement_count"
] != 0:
    blockers.append(
        "requirement_selection_coverage_gap"
    )

expected_selectors = {
    "absolute_delta_range",
    "absolute_delta_ceiling",
    "nearest_atm",
    "strike_width_from_parent",
}

if not expected_selectors.issubset(
    selector_counts
):
    blockers.append(
        "selector_type_coverage_incomplete"
    )


report = {
    "adapter_type": (
        "stage41e28_contract_"
        "requirement_retention_pilot"
    ),
    "artifact_type": (
        "signalforge_contract_"
        "requirement_retention_validation"
    ),
    "is_ready": not blockers,
    "blocker_count": len(
        blockers
    ),
    "blockers": blockers,
    "policy_version": (
        POLICY_VERSION
    ),
    "source_console_path": str(
        CONSOLE_PATH
    ),
    "source_chain_row_count": len(
        full_chain_rows
    ),
    "strategy_count": len(
        compiled
    ),
    "requirement_count": (
        manifest[
            "requirement_count"
        ]
    ),
    "selector_counts": dict(
        sorted(
            selector_counts.items()
        )
    ),
    "manifest": manifest,
    "policy_guards": {
        "uses_execution_map_ranges": True,
        "uses_single_midpoint_target": False,
        "uses_top_contract_delta": False,
        "supports_all_enabled_strategies": (
            len(compiled) == 10
        ),
        "supports_bounded_transport": True,
        "canonical_mutation": False,
    },
}


rows_path = (
    OUTPUT_DIR
    / (
        "signalforge_spy_requirement_"
        "aware_retained_rows.jsonl"
    )
)

report_path = (
    OUTPUT_DIR
    / (
        "signalforge_contract_requirement_"
        "retention_validation.json"
    )
)

bundle_path = (
    OUTPUT_DIR
    / (
        "signalforge_spy_all_strategy_"
        "requirement_bundle.json"
    )
)


with rows_path.open(
    "w",
    encoding="utf-8",
    newline="\n",
) as handle:
    for row in retained_rows:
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


report_path.write_text(
    json.dumps(
        report,
        indent=2,
        sort_keys=True,
        default=str,
    )
    + "\n",
    encoding="utf-8",
)

bundle_path.write_text(
    json.dumps(
        bundle,
        indent=2,
        sort_keys=True,
        default=str,
    )
    + "\n",
    encoding="utf-8",
)


compact = {
    "is_ready": report[
        "is_ready"
    ],
    "blocker_count": report[
        "blocker_count"
    ],
    "blockers": report[
        "blockers"
    ],
    "policy_version": report[
        "policy_version"
    ],
    "source_chain_row_count": (
        report[
            "source_chain_row_count"
        ]
    ),
    "hard_filter_pass_count": (
        manifest[
            "hard_filter_pass_count"
        ]
    ),
    "general_selected_count": (
        manifest[
            "general_selected_count"
        ]
    ),
    "requirement_selected_count": (
        manifest[
            "requirement_selected_count"
        ]
    ),
    "general_requirement_overlap_count": (
        manifest[
            "general_requirement_overlap_count"
        ]
    ),
    "final_retained_count": (
        manifest[
            "final_retained_count"
        ]
    ),
    "final_unique_contract_count": (
        manifest[
            "final_unique_contract_count"
        ]
    ),
    "requirement_count": (
        manifest[
            "requirement_count"
        ]
    ),
    "empty_requirement_pool_count": (
        manifest[
            "empty_requirement_pool_count"
        ]
    ),
    "uncovered_requirement_count": (
        manifest[
            "uncovered_requirement_count"
        ]
    ),
    "selector_counts": report[
        "selector_counts"
    ],
    "policy_guards": report[
        "policy_guards"
    ],
}

print(
    "\n--- Stage 41E28 contract requirement "
    "retention pilot compact ---"
)

print(
    json.dumps(
        compact,
        indent=2,
        sort_keys=True,
    )
)

print(
    "\nRetained rows:",
    rows_path,
)

print(
    "Pilot bundle:",
    bundle_path,
)

print(
    "Report:",
    report_path,
)

if blockers:
    raise SystemExit(1)
