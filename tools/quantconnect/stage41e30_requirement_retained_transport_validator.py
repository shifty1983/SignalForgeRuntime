"""Validate requirement-aware QuantConnect transport against local Stage 41E28."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any


REPO_ROOT = Path.cwd()

OUTPUT_DIR = (
    REPO_ROOT
    / "artifacts"
    / "stage41e30_requirement_retained_quantconnect_pilot"
)

CONSOLE_PATH = (
    OUTPUT_DIR
    / "research_console_output.txt"
)

EXPECTED_ROWS_PATH = (
    REPO_ROOT
    / "artifacts"
    / "stage41e28_contract_requirement_retention"
    / "signalforge_spy_requirement_aware_retained_rows.jsonl"
)

EXPECTED_REPORT_PATH = (
    REPO_ROOT
    / "artifacts"
    / "stage41e28_contract_requirement_retention"
    / "signalforge_contract_requirement_retention_validation.json"
)

EXPECTED_BUNDLE_PATH = (
    REPO_ROOT
    / "artifacts"
    / "stage41e28_contract_requirement_retention"
    / "signalforge_spy_all_strategy_requirement_bundle.json"
)

GENERATION_REPORT_PATH = (
    REPO_ROOT
    / "artifacts"
    / "stage41e29_requirement_retained_research_generator"
    / "signalforge_requirement_retained_research_script_generation.json"
)

MANIFEST_MARKER = (
    "SIGNALFORGE_OPTION_RETENTION_MANIFEST"
)

ZIP_MARKER = (
    "SIGNALFORGE_QUOTE_AWARE_"
    "OPTION_CHAIN_ZIP_BASE64_PART"
)


def stable_json(
    value: Any,
) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def json_sha256(
    value: Any,
) -> str:
    return hashlib.sha256(
        stable_json(
            value
        ).encode("utf-8")
    ).hexdigest()


def first_value(
    row: dict[str, Any],
    *fields: str,
) -> Any:
    for field in fields:
        value = row.get(field)

        if value is not None:
            return value

    return None


def text_value(
    value: Any,
) -> str:
    return str(
        value or ""
    ).strip()


def contract_key(
    row: dict[str, Any],
) -> str:
    direct = first_value(
        row,
        "option_symbol",
        "contract_symbol",
        "symbol_id",
        "contract_id",
        "option_contract_symbol",
    )

    if direct is not None:
        return text_value(
            direct
        )

    return "|".join([
        text_value(
            first_value(
                row,
                "symbol",
                "underlying_symbol",
            )
        ),
        text_value(
            first_value(
                row,
                "expiration",
                "expiration_date",
                "expiry",
            )
        ),
        text_value(
            row.get("strike")
        ),
        text_value(
            first_value(
                row,
                "right",
                "option_right",
            )
        ),
    ])


def load_jsonl(
    path: Path,
) -> list[dict[str, Any]]:
    rows = []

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
                row = json.loads(
                    line
                )
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"{path}:{line_number}: {error}"
                ) from error

            if not isinstance(
                row,
                dict,
            ):
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    "row is not an object"
                )

            rows.append(
                row
            )

    return rows


def parse_plain_manifest(
    lines: list[str],
) -> dict[str, Any]:
    manifests = []

    for line in lines:
        if MANIFEST_MARKER not in line:
            continue

        tail = line.split(
            MANIFEST_MARKER,
            1,
        )[1].strip()

        object_start = tail.find(
            "{"
        )

        if object_start < 0:
            continue

        try:
            manifest = json.loads(
                tail[
                    object_start:
                ]
            )
        except json.JSONDecodeError:
            continue

        if isinstance(
            manifest,
            dict,
        ):
            manifests.append(
                manifest
            )

    if len(manifests) != 1:
        raise RuntimeError(
            "Expected exactly one retention manifest; "
            f"found {len(manifests)}."
        )

    return manifests[0]


def parse_zip_parts(
    lines: list[str],
) -> tuple[
    list[tuple[int, str]],
    int | None,
]:
    raw_parts = []

    for line_order, line in enumerate(
        lines,
        start=1,
    ):
        if ZIP_MARKER not in line:
            continue

        tail = line.split(
            ZIP_MARKER,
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

        if len(numbers) >= 2:
            part_number = numbers[-2]
            total_parts = numbers[-1]

        elif len(numbers) == 1:
            part_number = numbers[0]
            total_parts = None

        else:
            part_number = line_order
            total_parts = None

        raw_parts.append(
            (
                part_number,
                chunk,
                total_parts,
            )
        )

    if not raw_parts:
        raise RuntimeError(
            "No QuantConnect ZIP chunks were found."
        )

    duplicate_parts = [
        part
        for part, count
        in Counter(
            item[0]
            for item in raw_parts
        ).items()
        if count > 1
    ]

    if duplicate_parts:
        raise RuntimeError(
            "Duplicate ZIP part numbers: "
            f"{duplicate_parts}"
        )

    declared_totals = {
        item[2]
        for item in raw_parts
        if item[2] is not None
    }

    if len(
        declared_totals
    ) > 1:
        raise RuntimeError(
            "ZIP chunks declare conflicting totals: "
            f"{sorted(declared_totals)}"
        )

    declared_total = (
        next(
            iter(
                declared_totals
            )
        )
        if declared_totals
        else None
    )

    parts = sorted(
        (
            part_number,
            chunk,
        )
        for (
            part_number,
            chunk,
            _total,
        )
        in raw_parts
    )

    if (
        declared_total is not None
        and len(parts)
        != declared_total
    ):
        raise RuntimeError(
            "ZIP chunk count does not match declared "
            f"total: {len(parts)} != {declared_total}"
        )

    return (
        parts,
        declared_total,
    )


def decode_payload(
    parts: list[
        tuple[int, str]
    ],
) -> tuple[
    dict[str, Any],
    list[str],
]:
    encoded = "".join(
        chunk
        for _part_number, chunk
        in parts
    )

    try:
        archive_bytes = base64.b64decode(
            encoded
        )
    except Exception as error:
        raise RuntimeError(
            "ZIP base64 decoding failed."
        ) from error

    with zipfile.ZipFile(
        io.BytesIO(
            archive_bytes
        )
    ) as archive:
        names = archive.namelist()

        json_names = [
            name
            for name in names
            if name.lower().endswith(
                ".json"
            )
        ]

        if not json_names:
            raise RuntimeError(
                "Decoded ZIP contains no JSON payload."
            )

        payload = json.loads(
            archive.read(
                json_names[0]
            ).decode(
                "utf-8-sig"
            )
        )

    if not isinstance(
        payload,
        dict,
    ):
        raise RuntimeError(
            "Decoded payload is not an object."
        )

    return (
        payload,
        names,
    )


required_paths = [
    CONSOLE_PATH,
    EXPECTED_ROWS_PATH,
    EXPECTED_REPORT_PATH,
    EXPECTED_BUNDLE_PATH,
    GENERATION_REPORT_PATH,
]

missing_paths = [
    str(path)
    for path in required_paths
    if not path.exists()
]

if missing_paths:
    raise FileNotFoundError(
        "Required Stage 41E30 inputs are missing: "
        f"{missing_paths}"
    )


console_text = CONSOLE_PATH.read_text(
    encoding="utf-8-sig",
    errors="replace",
)

lines = console_text.splitlines()

plain_manifest = parse_plain_manifest(
    lines
)

zip_parts, declared_total = (
    parse_zip_parts(
        lines
    )
)

payload, archive_names = (
    decode_payload(
        zip_parts
    )
)


decoded_rows = payload.get(
    "option_rows"
)

embedded_manifest = payload.get(
    "retention_manifest"
)

embedded_bundle = payload.get(
    "contract_requirement_bundle"
)


if not isinstance(
    decoded_rows,
    list,
):
    raise RuntimeError(
        "Decoded payload has no option_rows list."
    )

if not isinstance(
    embedded_manifest,
    dict,
):
    raise RuntimeError(
        "Decoded payload has no retention_manifest."
    )

if not isinstance(
    embedded_bundle,
    dict,
):
    raise RuntimeError(
        "Decoded payload has no "
        "contract_requirement_bundle."
    )


decoded_rows = [
    row
    for row in decoded_rows
    if isinstance(
        row,
        dict,
    )
]

expected_rows = load_jsonl(
    EXPECTED_ROWS_PATH
)

expected_report = json.loads(
    EXPECTED_REPORT_PATH.read_text(
        encoding="utf-8-sig"
    )
)

expected_bundle = json.loads(
    EXPECTED_BUNDLE_PATH.read_text(
        encoding="utf-8-sig"
    )
)

generation_report = json.loads(
    GENERATION_REPORT_PATH.read_text(
        encoding="utf-8-sig"
    )
)


expected_manifest = expected_report[
    "manifest"
]

expected_contract_order = [
    contract_key(
        row
    )
    for row in expected_rows
]

decoded_contract_order = [
    contract_key(
        row
    )
    for row in decoded_rows
]

expected_contract_set = set(
    expected_contract_order
)

decoded_contract_set = set(
    decoded_contract_order
)


missing_contracts = sorted(
    expected_contract_set
    - decoded_contract_set
)

extra_contracts = sorted(
    decoded_contract_set
    - expected_contract_set
)


metric_fields = (
    "policy_version",
    "source_row_count",
    "hard_filter_pass_count",
    "hard_filter_rejection_counts",
    "general_selected_count",
    "requirement_selected_count",
    "general_requirement_overlap_count",
    "final_retained_count",
    "final_unique_contract_count",
    "requirement_count",
    "empty_requirement_pool_count",
    "uncovered_requirement_count",
    "requirement_coverage",
    "limits",
)

metric_matches = {
    field: (
        embedded_manifest.get(
            field
        )
        == expected_manifest.get(
            field
        )
    )
    for field in metric_fields
}

policy_metrics_match = all(
    metric_matches.values()
)


exact_contract_set_match = (
    expected_contract_set
    == decoded_contract_set
)

exact_contract_order_match = (
    expected_contract_order
    == decoded_contract_order
)

exact_full_row_order_match = (
    [
        stable_json(
            row
        )
        for row in expected_rows
    ]
    == [
        stable_json(
            row
        )
        for row in decoded_rows
    ]
)


manifest_matches_embedded_manifest = (
    plain_manifest
    == embedded_manifest
)

requirement_bundle_matches = (
    embedded_bundle
    == expected_bundle
)

requirement_bundle_sha256_matches = (
    json_sha256(
        embedded_bundle
    )
    == generation_report[
        "requirement_bundle_sha256"
    ]
)

retention_engine_sha256_matches = (
    embedded_manifest.get(
        "embedded_engine_sha256"
    )
    == generation_report[
        "retention_engine_sha256"
    ]
)

manifest_bundle_sha256_matches = (
    embedded_manifest.get(
        "requirement_bundle_sha256"
    )
    == generation_report[
        "requirement_bundle_sha256"
    ]
)

payload_pre_retention_count = payload.get(
    "pre_retention_option_row_count"
)

payload_pre_retention_count_matches = (
    payload_pre_retention_count
    == expected_manifest[
        "source_row_count"
    ]
    == 4100
)

decoded_unique_contract_count = len(
    decoded_contract_set
)


if (
    exact_contract_set_match
    and exact_contract_order_match
    and exact_full_row_order_match
):
    parity_state = (
        "exact_transport_row_and_"
        "contract_order_parity"
    )

elif (
    exact_contract_set_match
    and exact_contract_order_match
):
    parity_state = (
        "exact_contract_order_parity_"
        "row_metadata_difference"
    )

elif exact_contract_set_match:
    parity_state = (
        "exact_contract_set_parity_"
        "order_difference"
    )

else:
    parity_state = (
        "requirement_retained_"
        "transport_parity_failed"
    )


checks = {
    "manifest_matches_embedded_manifest": (
        manifest_matches_embedded_manifest
    ),
    "requirement_bundle_matches": (
        requirement_bundle_matches
    ),
    "requirement_bundle_sha256_matches": (
        requirement_bundle_sha256_matches
    ),
    "retention_engine_sha256_matches": (
        retention_engine_sha256_matches
    ),
    "manifest_bundle_sha256_matches": (
        manifest_bundle_sha256_matches
    ),
    "payload_pre_retention_count_matches": (
        payload_pre_retention_count_matches
    ),
    "policy_metrics_match": (
        policy_metrics_match
    ),
    "decoded_row_count_is_200": (
        len(decoded_rows) == 200
    ),
    "decoded_unique_contract_count_is_200": (
        decoded_unique_contract_count
        == 200
    ),
    "exact_contract_set_match": (
        exact_contract_set_match
    ),
    "exact_contract_order_match": (
        exact_contract_order_match
    ),
    "uncovered_requirement_count_is_zero": (
        embedded_manifest.get(
            "uncovered_requirement_count"
        )
        == 0
    ),
}

transport_ready = all(
    checks.values()
)


report = {
    "adapter_type": (
        "stage41e30_requirement_retained_"
        "transport_validator"
    ),
    "artifact_type": (
        "signalforge_requirement_retained_"
        "transport_validation"
    ),
    "is_ready": (
        transport_ready
    ),
    "transport_ready": (
        transport_ready
    ),
    "parity_state": (
        parity_state
    ),
    "checks": checks,
    "zip_chunk_count": len(
        zip_parts
    ),
    "declared_zip_chunk_count": (
        declared_total
    ),
    "archive_names": (
        archive_names
    ),
    "payload_pre_retention_option_row_count": (
        payload_pre_retention_count
    ),
    "decoded_option_row_count": len(
        decoded_rows
    ),
    "decoded_unique_contract_count": (
        decoded_unique_contract_count
    ),
    "expected_option_row_count": len(
        expected_rows
    ),
    "exact_contract_set_match": (
        exact_contract_set_match
    ),
    "exact_contract_order_match": (
        exact_contract_order_match
    ),
    "exact_full_row_order_match": (
        exact_full_row_order_match
    ),
    "missing_from_transport_count": len(
        missing_contracts
    ),
    "extra_in_transport_count": len(
        extra_contracts
    ),
    "missing_from_transport": (
        missing_contracts[:100]
    ),
    "extra_in_transport": (
        extra_contracts[:100]
    ),
    "manifest_matches_embedded_manifest": (
        manifest_matches_embedded_manifest
    ),
    "policy_metrics_match": (
        policy_metrics_match
    ),
    "metric_matches": (
        metric_matches
    ),
    "requirement_bundle_matches": (
        requirement_bundle_matches
    ),
    "requirement_bundle_sha256_matches": (
        requirement_bundle_sha256_matches
    ),
    "retention_engine_sha256_matches": (
        retention_engine_sha256_matches
    ),
    "manifest_bundle_sha256_matches": (
        manifest_bundle_sha256_matches
    ),
    "plain_manifest": (
        plain_manifest
    ),
    "embedded_manifest": (
        embedded_manifest
    ),
    "canonical_mutation_policy": (
        "read_only_no_append"
    ),
}


report_path = (
    OUTPUT_DIR
    / (
        "signalforge_requirement_retained_"
        "transport_validation.json"
    )
)

decoded_rows_path = (
    OUTPUT_DIR
    / (
        "signalforge_requirement_retained_"
        "decoded_option_rows.jsonl"
    )
)


with decoded_rows_path.open(
    "w",
    encoding="utf-8",
    newline="\n",
) as handle:
    for row in decoded_rows:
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


compact = {
    "is_ready": report[
        "is_ready"
    ],
    "transport_ready": report[
        "transport_ready"
    ],
    "parity_state": report[
        "parity_state"
    ],
    "zip_chunk_count": report[
        "zip_chunk_count"
    ],
    "payload_pre_retention_option_row_count": (
        report[
            "payload_pre_retention_option_row_count"
        ]
    ),
    "decoded_option_row_count": (
        report[
            "decoded_option_row_count"
        ]
    ),
    "decoded_unique_contract_count": (
        report[
            "decoded_unique_contract_count"
        ]
    ),
    "exact_contract_set_match": (
        report[
            "exact_contract_set_match"
        ]
    ),
    "exact_contract_order_match": (
        report[
            "exact_contract_order_match"
        ]
    ),
    "exact_full_row_order_match": (
        report[
            "exact_full_row_order_match"
        ]
    ),
    "missing_from_transport_count": (
        report[
            "missing_from_transport_count"
        ]
    ),
    "extra_in_transport_count": (
        report[
            "extra_in_transport_count"
        ]
    ),
    "manifest_matches_embedded_manifest": (
        report[
            "manifest_matches_embedded_manifest"
        ]
    ),
    "policy_metrics_match": (
        report[
            "policy_metrics_match"
        ]
    ),
    "requirement_bundle_matches": (
        report[
            "requirement_bundle_matches"
        ]
    ),
    "requirement_bundle_sha256_matches": (
        report[
            "requirement_bundle_sha256_matches"
        ]
    ),
    "retention_engine_sha256_matches": (
        report[
            "retention_engine_sha256_matches"
        ]
    ),
    "manifest_bundle_sha256_matches": (
        report[
            "manifest_bundle_sha256_matches"
        ]
    ),
}

print(
    "\n--- Stage 41E30 requirement-retained "
    "transport validation compact ---"
)

print(
    json.dumps(
        compact,
        indent=2,
        sort_keys=True,
    )
)

print(
    "\nReport:",
    report_path,
)

print(
    "Decoded rows:",
    decoded_rows_path,
)

if not transport_ready:
    raise SystemExit(1)
