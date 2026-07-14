"""Validate a real dated requirement bundle executed in QuantConnect."""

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


ROOT = Path.cwd()

OUTPUT_DIR = (
    ROOT
    / "artifacts"
    / "stage41e32_real_bundle_quantconnect_validation"
)

CONSOLE_PATH = (
    OUTPUT_DIR
    / "research_console_output.txt"
)

BUNDLE_PATH = (
    ROOT
    / "artifacts"
    / "stage41e31_dated_bundle_research_script"
    / "signalforge_selected_dated_contract_requirement_bundle.json"
)

GENERATION_REPORT_PATH = (
    ROOT
    / "artifacts"
    / "stage41e31_dated_bundle_research_script"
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
        stable_json(value).encode(
            "utf-8"
        )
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
        return str(direct).strip()

    return "|".join([
        str(
            first_value(
                row,
                "symbol",
                "underlying_symbol",
            )
            or ""
        ).strip(),
        str(
            first_value(
                row,
                "expiration",
                "expiration_date",
                "expiry",
            )
            or ""
        ).strip(),
        str(
            row.get("strike")
            or ""
        ).strip(),
        str(
            first_value(
                row,
                "right",
                "option_right",
            )
            or ""
        ).strip(),
    ])


def number(
    value: Any,
) -> float | None:
    try:
        return float(value)
    except (
        TypeError,
        ValueError,
    ):
        return None


def parse_manifest(
    lines: list[str],
) -> dict[str, Any]:
    manifests = []

    for line in lines:
        if MANIFEST_MARKER not in line:
            continue

        tail = line.split(
            MANIFEST_MARKER,
            1,
        )[1]

        start = tail.find("{")

        if start < 0:
            continue

        try:
            manifest = json.loads(
                tail[start:]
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
            "Expected one retention manifest; "
            f"found {len(manifests)}."
        )

    return manifests[0]


def parse_zip_parts(
    lines: list[str],
) -> list[tuple[int, str]]:
    parts = []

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

        chunks = re.findall(
            r"[A-Za-z0-9+/=]{80,}",
            tail,
        )

        if not chunks:
            continue

        chunk = chunks[-1]

        prefix = tail[
            :tail.rfind(chunk)
        ]

        integers = [
            int(value)
            for value in re.findall(
                r"\d+",
                prefix,
            )
        ]

        part_number = (
            integers[-2]
            if len(integers) >= 2
            else (
                integers[0]
                if integers
                else line_order
            )
        )

        parts.append(
            (
                part_number,
                chunk,
            )
        )

    if not parts:
        raise RuntimeError(
            "No ZIP transport parts were found."
        )

    duplicate_parts = [
        number
        for number, count
        in Counter(
            part
            for part, _chunk
            in parts
        ).items()
        if count > 1
    ]

    if duplicate_parts:
        raise RuntimeError(
            "Duplicate ZIP part numbers: "
            f"{duplicate_parts}"
        )

    return sorted(
        parts,
        key=lambda item: item[0],
    )


def decode_payload(
    parts: list[tuple[int, str]],
) -> tuple[
    dict[str, Any],
    list[str],
]:
    encoded = "".join(
        chunk
        for _part, chunk in parts
    )

    archive_bytes = base64.b64decode(
        encoded
    )

    with zipfile.ZipFile(
        io.BytesIO(archive_bytes)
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
                "Decoded ZIP has no JSON payload."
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

    return payload, names


for path in (
    CONSOLE_PATH,
    BUNDLE_PATH,
    GENERATION_REPORT_PATH,
):
    if not path.exists():
        raise FileNotFoundError(
            f"Required input not found: {path}"
        )


lines = CONSOLE_PATH.read_text(
    encoding="utf-8-sig",
    errors="replace",
).splitlines()

plain_manifest = parse_manifest(
    lines
)

zip_parts = parse_zip_parts(
    lines
)

payload, archive_names = decode_payload(
    zip_parts
)

bundle = json.loads(
    BUNDLE_PATH.read_text(
        encoding="utf-8-sig"
    )
)

generation_report = json.loads(
    GENERATION_REPORT_PATH.read_text(
        encoding="utf-8-sig"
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
        "Payload option_rows is not a list."
    )

if not isinstance(
    embedded_manifest,
    dict,
):
    raise RuntimeError(
        "Payload retention_manifest is missing."
    )

if not isinstance(
    embedded_bundle,
    dict,
):
    raise RuntimeError(
        "Payload requirement bundle is missing."
    )


decoded_rows = [
    row
    for row in decoded_rows
    if isinstance(row, dict)
]

contract_keys = [
    contract_key(row)
    for row in decoded_rows
]

unique_contract_count = len(
    set(contract_keys)
)

positive_quote_count = 0

for row in decoded_rows:
    bid = number(
        row.get("bid")
    )

    ask = number(
        row.get("ask")
    )

    if (
        bid is not None
        and ask is not None
        and bid >= 0
        and ask > 0
        and ask >= bid
    ):
        positive_quote_count += 1


source_row_count = embedded_manifest.get(
    "source_row_count"
)

hard_filter_pass_count = (
    embedded_manifest.get(
        "hard_filter_pass_count"
    )
)

final_retained_count = (
    embedded_manifest.get(
        "final_retained_count"
    )
)

final_unique_contract_count = (
    embedded_manifest.get(
        "final_unique_contract_count"
    )
)

requirement_count = (
    embedded_manifest.get(
        "requirement_count"
    )
)

empty_requirement_pool_count = (
    embedded_manifest.get(
        "empty_requirement_pool_count"
    )
)

uncovered_requirement_count = (
    embedded_manifest.get(
        "uncovered_requirement_count"
    )
)

coverage = embedded_manifest.get(
    "requirement_coverage"
)


checks = {
    "manifest_matches_embedded_manifest": (
        plain_manifest
        == embedded_manifest
    ),
    "bundle_matches_selected_bundle": (
        embedded_bundle
        == bundle
    ),
    "bundle_sha256_matches_generation": (
        json_sha256(embedded_bundle)
        == generation_report.get(
            "requirement_bundle_sha256"
        )
    ),
    "manifest_bundle_sha256_matches": (
        embedded_manifest.get(
            "requirement_bundle_sha256"
        )
        == generation_report.get(
            "requirement_bundle_sha256"
        )
    ),
    "retention_engine_sha256_matches": (
        embedded_manifest.get(
            "embedded_engine_sha256"
        )
        == generation_report.get(
            "retention_engine_sha256"
        )
    ),
    "symbol_matches_bundle": (
        embedded_manifest.get("symbol")
        == bundle.get("symbol")
    ),
    "decision_date_matches_bundle": (
        embedded_manifest.get(
            "decision_date"
        )
        == bundle.get(
            "decision_date"
        )
    ),
    "pre_retention_count_matches_manifest": (
        payload.get(
            "pre_retention_option_row_count"
        )
        == source_row_count
    ),
    "source_chain_is_nonempty": (
        isinstance(
            source_row_count,
            int,
        )
        and source_row_count > 0
    ),
    "eligible_pool_is_nonempty": (
        isinstance(
            hard_filter_pass_count,
            int,
        )
        and hard_filter_pass_count > 0
    ),
    "retained_rows_are_nonempty": (
        len(decoded_rows) > 0
    ),
    "retained_rows_within_limit": (
        len(decoded_rows) <= 200
    ),
    "manifest_row_count_matches": (
        final_retained_count
        == len(decoded_rows)
    ),
    "unique_contract_count_matches": (
        final_unique_contract_count
        == unique_contract_count
        == len(decoded_rows)
    ),
    "all_rows_have_valid_quotes": (
        positive_quote_count
        == len(decoded_rows)
    ),
    "requirement_count_matches_bundle": (
        requirement_count
        == len(
            bundle.get(
                "retention_requirements",
                [],
            )
        )
    ),
    "requirement_coverage_count_matches": (
        isinstance(coverage, list)
        and len(coverage)
        == requirement_count
    ),
    "uncovered_requirement_count_is_zero": (
        uncovered_requirement_count == 0
    ),
    "bounded_limits_match": (
        embedded_manifest.get(
            "limits"
        )
        == {
            "general_limit": 100,
            "requirement_limit": 100,
            "total_limit": 200,
        }
    ),
}


transport_ready = all(
    checks.values()
)


if transport_ready:
    transport_state = (
        "real_dated_bundle_transport_ready"
    )
else:
    transport_state = (
        "real_dated_bundle_transport_failed"
    )


report = {
    "adapter_type": (
        "stage41e32_real_dated_bundle_"
        "transport_validator"
    ),
    "artifact_type": (
        "signalforge_real_dated_bundle_"
        "transport_validation"
    ),
    "is_ready": transport_ready,
    "transport_ready": (
        transport_ready
    ),
    "transport_state": (
        transport_state
    ),
    "checks": checks,
    "symbol": bundle.get(
        "symbol"
    ),
    "decision_date": bundle.get(
        "decision_date"
    ),
    "strategies": bundle.get(
        "strategies"
    ),
    "strategy_count": bundle.get(
        "strategy_count"
    ),
    "requirement_count": (
        requirement_count
    ),
    "source_chain_row_count": (
        source_row_count
    ),
    "hard_filter_pass_count": (
        hard_filter_pass_count
    ),
    "decoded_option_row_count": len(
        decoded_rows
    ),
    "decoded_unique_contract_count": (
        unique_contract_count
    ),
    "positive_quote_row_count": (
        positive_quote_count
    ),
    "empty_requirement_pool_count": (
        empty_requirement_pool_count
    ),
    "uncovered_requirement_count": (
        uncovered_requirement_count
    ),
    "zip_chunk_count": len(
        zip_parts
    ),
    "archive_names": archive_names,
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
        "signalforge_real_dated_bundle_"
        "transport_validation.json"
    )
)

decoded_path = (
    OUTPUT_DIR
    / (
        "signalforge_real_dated_bundle_"
        "decoded_option_rows.jsonl"
    )
)


OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


with decoded_path.open(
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

        handle.write("\n")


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
    "transport_state": report[
        "transport_state"
    ],
    "symbol": report[
        "symbol"
    ],
    "decision_date": report[
        "decision_date"
    ],
    "strategies": report[
        "strategies"
    ],
    "requirement_count": report[
        "requirement_count"
    ],
    "source_chain_row_count": report[
        "source_chain_row_count"
    ],
    "hard_filter_pass_count": report[
        "hard_filter_pass_count"
    ],
    "decoded_option_row_count": report[
        "decoded_option_row_count"
    ],
    "decoded_unique_contract_count": report[
        "decoded_unique_contract_count"
    ],
    "empty_requirement_pool_count": report[
        "empty_requirement_pool_count"
    ],
    "uncovered_requirement_count": report[
        "uncovered_requirement_count"
    ],
    "zip_chunk_count": report[
        "zip_chunk_count"
    ],
    "checks": report[
        "checks"
    ],
}


print(
    "\n--- Stage 41E32 real dated-bundle "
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
    decoded_path,
)

if not transport_ready:
    raise SystemExit(1)
