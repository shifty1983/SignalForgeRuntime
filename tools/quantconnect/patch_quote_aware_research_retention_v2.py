from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import textwrap
from pathlib import Path
from types import ModuleType


def sha256_text(
    text: str,
) -> str:
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def load_template_module(
    path: Path,
) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "signalforge_retention_template",
        path,
    )

    if (
        spec is None
        or spec.loader is None
    ):
        raise RuntimeError(
            "Could not load original retention patcher."
        )

    module = importlib.util.module_from_spec(
        spec
    )

    spec.loader.exec_module(
        module
    )

    return module


def main() -> int:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        required=True,
    )

    parser.add_argument(
        "--output",
        required=True,
    )

    parser.add_argument(
        "--template-patcher",
        required=True,
    )

    parser.add_argument(
        "--symbol",
        required=True,
    )

    parser.add_argument(
        "--target-delta",
        required=True,
        type=float,
    )

    args = parser.parse_args()

    input_path = Path(
        args.input
    )

    output_path = Path(
        args.output
    )

    template_patcher_path = Path(
        args.template_patcher
    )

    source = input_path.read_text(
        encoding="utf-8-sig",
    )

    if (
        "SIGNALFORGE_RETENTION_POLICY_VERSION"
        in source
    ):
        raise RuntimeError(
            "Input script already contains "
            "retention logic."
        )

    required_markers = [
        "qb.option_chain(",
        '"option_rows": rows,',
        (
            "SIGNALFORGE_QUOTE_AWARE_OPTION_CHAIN_"
            "ZIP_BASE64_PART"
        ),
        (
            'raw = json.dumps(payload, '
            'sort_keys=True'
        ),
    ]

    missing_markers = [
        marker
        for marker in required_markers
        if marker not in source
    ]

    if missing_markers:
        raise RuntimeError(
            "Input is not the expected quote-aware "
            "Research script. Missing markers: "
            f"{missing_markers}"
        )

    anchor = (
        'start_label = QUOTE_DATES[0] '
        'if QUOTE_DATES else "none"'
    )

    anchor_count = source.count(
        anchor
    )

    if anchor_count != 1:
        raise RuntimeError(
            "Expected exactly one start-label anchor. "
            f"Observed: {anchor_count}"
        )

    template_module = load_template_module(
        template_patcher_path
    )

    retention_template = getattr(
        template_module,
        "RETENTION_TEMPLATE",
        None,
    )

    policy_version = getattr(
        template_module,
        "POLICY_VERSION",
        None,
    )

    if not isinstance(
        retention_template,
        str,
    ):
        raise RuntimeError(
            "RETENTION_TEMPLATE was not found "
            "in the original patcher."
        )

    if not isinstance(
        policy_version,
        str,
    ):
        raise RuntimeError(
            "POLICY_VERSION was not found "
            "in the original patcher."
        )

    symbol = str(
        args.symbol
    ).strip().upper()

    target_delta_map = {
        symbol: float(
            args.target_delta
        )
    }

    retention_code = (
        retention_template
        .replace(
            "__POLICY_VERSION__",
            policy_version,
        )
        .replace(
            "__TARGET_DELTA_MAP__",
            repr(
                target_delta_map
            ),
        )
    )

    retention_code = textwrap.dedent(
        retention_code
    ).strip()

    application_code = r'''
_sf_pre_retention_option_row_count = len(rows)

rows, retention_manifest = _sf_apply_retention(
    rows
)

_sf_retained_bid_ask_rows = [
    row
    for row in rows
    if (
        _sf_number(row.get("bid")) is not None
        and _sf_number(row.get("ask")) is not None
    )
]

_sf_retained_positive_bid_ask_rows = [
    row
    for row in _sf_retained_bid_ask_rows
    if (
        (_sf_number(row.get("bid")) or 0.0) > 0
        and (_sf_number(row.get("ask")) or 0.0) > 0
    )
]

payload[
    "pre_retention_option_row_count"
] = _sf_pre_retention_option_row_count

payload[
    "retention_manifest"
] = retention_manifest

payload[
    "option_rows"
] = rows

payload[
    "option_row_count"
] = len(rows)

payload[
    "bid_ask_row_count"
] = len(
    _sf_retained_bid_ask_rows
)

payload[
    "positive_bid_ask_row_count"
] = len(
    _sf_retained_positive_bid_ask_rows
)

payload[
    "bid_ask_coverage_ratio"
] = (
    len(_sf_retained_bid_ask_rows)
    / len(rows)
    if rows
    else 0.0
)

payload[
    "positive_bid_ask_coverage_ratio"
] = (
    len(_sf_retained_positive_bid_ask_rows)
    / len(rows)
    if rows
    else 0.0
)

print(
    "SIGNALFORGE_OPTION_RETENTION_MANIFEST "
    + json.dumps(
        retention_manifest,
        sort_keys=True,
    )
)
'''

    application_code = textwrap.dedent(
        application_code
    ).strip()

    insertion = (
        retention_code
        + "\n\n"
        + application_code
        + "\n\n"
        + anchor
    )

    patched = source.replace(
        anchor,
        insertion,
        1,
    )

    validation_markers = {
        "policy_marker_count": (
            patched.count(
                "SIGNALFORGE_RETENTION_POLICY_VERSION ="
            )
        ),
        "manifest_marker_count": (
            patched.count(
                "SIGNALFORGE_OPTION_RETENTION_MANIFEST"
            )
        ),
        "apply_retention_count": (
            patched.count(
                "rows, retention_manifest = "
                "_sf_apply_retention("
            )
        ),
        "payload_update_count": (
            patched.count(
                'payload[\n    "option_rows"\n] = rows'
            )
        ),
        "start_label_count": (
            patched.count(anchor)
        ),
    }

    if (
        validation_markers[
            "policy_marker_count"
        ] != 1
    ):
        raise RuntimeError(
            "Unexpected retention-policy marker count."
        )

    if (
        validation_markers[
            "manifest_marker_count"
        ] != 1
    ):
        raise RuntimeError(
            "Unexpected retention-manifest marker count."
        )

    if (
        validation_markers[
            "apply_retention_count"
        ] != 1
    ):
        raise RuntimeError(
            "Unexpected retention application count."
        )

    if (
        validation_markers[
            "start_label_count"
        ] != 1
    ):
        raise RuntimeError(
            "Start-label anchor was damaged."
        )

    retention_position = patched.index(
        "rows, retention_manifest = "
        "_sf_apply_retention("
    )

    serialization_position = patched.index(
        "raw = json.dumps(payload"
    )

    if (
        retention_position
        >= serialization_position
    ):
        raise RuntimeError(
            "Retention was inserted after "
            "payload serialization."
        )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    report = {
        "adapter_type": (
            "stage41e15b_quote_aware_"
            "research_retention_patcher"
        ),
        "artifact_type": (
            "signalforge_quote_aware_"
            "research_retention_patch"
        ),
        "is_ready": True,
        "policy_version": (
            policy_version
        ),
        "symbol": symbol,
        "target_delta": (
            args.target_delta
        ),
        "input_path": str(
            input_path
        ),
        "output_path": str(
            output_path
        ),
        "insertion_anchor": anchor,
        "insertion_policy": (
            "after_payload_construction_"
            "before_json_serialization"
        ),
        "input_sha256": (
            sha256_text(source)
        ),
        "output_sha256": (
            sha256_text(patched)
        ),
        "validation_markers": (
            validation_markers
        ),
    }

    report_path = (
        output_path.parent
        / (
            "signalforge_stage41e15b_"
            "retention_patch.json"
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
        "\n--- Stage 41E15B retained "
        "Research-script patch ---"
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
