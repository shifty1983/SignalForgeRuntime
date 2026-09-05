from __future__ import annotations

"""Bounded OCC memo acquisition and physical-authority import tooling.

This tool never infers a multiplier and never contacts OCC.  The first command
builds a deterministic 123-symbol browser acquisition manifest from the
accepted 1,757-series identity inventory.  The second validates a manually
prepared authority JSONL export and fails closed on ambiguity, future-effective
adjustments, duplicates, or incomplete coverage.
"""

import argparse
import csv
from datetime import date, datetime
import hashlib
from html.parser import HTMLParser
import json
import math
import re
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import urlencode


DECISION_DATE = date(2026, 7, 10)
OCC_SEARCH_URL = "https://infomemo.theocc.com/infomemo/search-memo"
OCC_MEMO_DETAIL_URL = "https://infomemo.theocc.com/infomemos"
OCC_EQUITY_SPEC_URL = "https://www.theocc.com/clearance-and-settlement/clearing/equity-options-product-specifications"
OCC_ETF_SPEC_URL = "https://www.theocc.com/clearance-and-settlement/clearing/etf-options"
REQUIRED_AUTHORITY_FIELDS = (
    "contract_identifier",
    "underlying_symbol",
    "occ_search_symbol",
    "expiration",
    "right",
    "strike",
    "reconstructed_osi_symbol",
    "multiplier",
    "premium_strike_multiplier",
    "deliverable_semantics",
    "standard_adjusted_classification",
    "memo_number",
    "memo_post_date",
    "memo_effective_date",
    "authority_source",
    "source_url",
    "source_sha256",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid_jsonl:{path}:{line_number}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"jsonl_row_not_object:{path}:{line_number}")
            rows.append(row)
    return rows


def build_symbol_manifest(identity_path: Path, output_path: Path) -> dict[str, Any]:
    rows = _jsonl(identity_path)
    by_symbol: dict[str, list[dict[str, Any]]] = {}
    seen: set[str] = set()
    for row in rows:
        required = (
            "contract_identifier",
            "underlying_symbol",
            "occ_search_symbol",
            "expiration",
            "strike",
            "right",
            "reconstructed_osi_symbol",
        )
        missing = [key for key in required if row.get(key) in (None, "")]
        if missing:
            raise ValueError(
                f"identity_missing_fields:{row.get('contract_identifier')}:{','.join(missing)}"
            )
        identifier = str(row["contract_identifier"])
        if identifier in seen:
            raise ValueError(f"duplicate_contract_identity:{identifier}")
        seen.add(identifier)
        symbol = str(row["occ_search_symbol"] or row["underlying_symbol"])
        by_symbol.setdefault(symbol, []).append(row)

    symbols = []
    for symbol in sorted(by_symbol):
        series = sorted(by_symbol[symbol], key=lambda row: str(row["contract_identifier"]))
        symbols.append(
            {
                "search_symbol": symbol,
                "underlying_symbols": sorted({str(row["underlying_symbol"]) for row in series}),
                "required_series_count": len(series),
                "series_identities": [
                    {
                        "contract_identifier": str(row["contract_identifier"]),
                        "reconstructed_osi_symbol": str(row["reconstructed_osi_symbol"]),
                        "underlying_symbol": str(row["underlying_symbol"]),
                        "expiration": str(row["expiration"]),
                        "strike": float(row["strike"]),
                        "right": str(row["right"]),
                    }
                    for row in series
                ],
                "browser_search": {
                    "url": OCC_SEARCH_URL,
                    "keyword": f'"{symbol}"',
                    "category": "Contract Adjustment",
                    "effective_date_end": DECISION_DATE.isoformat(),
                    "posted_date_end": DECISION_DATE.isoformat(),
                },
                "status": "PENDING_MANUAL_OCC_EXPORT",
            }
        )

    if len(rows) != 1757 or len(seen) != 1757 or len(symbols) != 123:
        raise ValueError(
            f"identity_population_mismatch:rows={len(rows)}:unique={len(seen)}:symbols={len(symbols)}"
        )
    manifest = {
        "artifact_type": "signalforge_bounded_occ_multiplier_symbol_acquisition_manifest",
        "schema_version": "1.0.445mftfidbambra",
        "decision_date": DECISION_DATE.isoformat(),
        "acquisition_method": "MANUAL_BROWSER_OCC_INFORMATION_MEMO_SEARCH_AND_CSV_EXPORT",
        "occ_search_url": OCC_SEARCH_URL,
        "required_contract_count": len(rows),
        "unique_search_symbol_count": len(symbols),
        "accepted_identity_inventory": {
            "path": str(identity_path),
            "sha256": sha256(identity_path),
            "row_count": len(rows),
            "unique_contract_identifier_count": len(seen),
        },
        "required_memo_fields": [
            "memo_number",
            "memo_post_date",
            "memo_effective_date",
            "source_url",
            "source_sha256",
            "standard_adjusted_classification",
            "premium_strike_multiplier",
            "deliverable_description",
        ],
        "future_effective_policy": "exclude any adjustment memo with effective date after 2026-07-10",
        "default_multiplier_policy": "forbidden",
        "current_alpaca_policy": "forbidden",
        "symbols": symbols,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def build_batch_manifest(
    frozen_manifest_path: Path, output_path: Path, batch_size: int = 10
) -> dict[str, Any]:
    """Partition the frozen symbol manifest into deterministic browser batches."""

    if batch_size < 8 or batch_size > 15:
        raise ValueError("batch_size_must_be_between_8_and_15")
    frozen = json.loads(frozen_manifest_path.read_text(encoding="utf-8"))
    symbols = list(frozen.get("symbols", []))
    if frozen.get("required_contract_count") != 1757 or len(symbols) != 123:
        raise ValueError(
            f"frozen_manifest_population_mismatch:contracts={frozen.get('required_contract_count')}:symbols={len(symbols)}"
        )
    symbol_names = [str(row.get("search_symbol", "")) for row in symbols]
    if len(set(symbol_names)) != 123 or any(not name for name in symbol_names):
        raise ValueError("frozen_manifest_symbol_identity_mismatch")
    if sum(int(row.get("required_series_count", 0)) for row in symbols) != 1757:
        raise ValueError("frozen_manifest_series_population_mismatch")
    symbols = sorted(symbols, key=lambda row: str(row["search_symbol"]))
    batches = []
    for offset in range(0, len(symbols), batch_size):
        selected = symbols[offset : offset + batch_size]
        symbol_list = [str(row["search_symbol"]) for row in selected]
        keyword = " OR ".join(f'"{symbol}"' for symbol in symbol_list)
        batch_number = offset // batch_size + 1
        batches.append(
            {
                "batch_id": f"OCC20260710B{batch_number:03d}",
                "batch_number": batch_number,
                "symbols": symbol_list,
                "symbol_count": len(symbol_list),
                "required_series_count": sum(
                    int(row["required_series_count"]) for row in selected
                ),
                "keyword_query": keyword,
                "browser_ready_url": f"{OCC_SEARCH_URL}?{urlencode({'keyword': keyword})}",
                "required_filters": {
                    "category": ["Contract Adjustment", "Options"],
                    "posted_date_end": DECISION_DATE.isoformat(),
                    "effective_date_end": DECISION_DATE.isoformat(),
                    "future_posted_or_effective_memos": "reject",
                },
                "expected_csv_filename": f"occ_memos_20260710_batch_{batch_number:03d}.csv",
                "status": "PENDING_MANUAL_OCC_EXPORT",
            }
        )
    result = {
        "artifact_type": "signalforge_bounded_occ_multiplier_browser_batch_manifest",
        "schema_version": "1.0.445mftfidbambs3",
        "decision_date": DECISION_DATE.isoformat(),
        "acquisition_method": "MANUAL_BROWSER_OCC_INFORMATION_MEMO_SEARCH_AND_CSV_EXPORT",
        "occ_search_url": OCC_SEARCH_URL,
        "unique_symbol_count": len(symbols),
        "frozen_symbol_manifest": {
            "path": str(frozen_manifest_path),
            "sha256": sha256(frozen_manifest_path),
            "required_contract_count": 1757,
            "unique_symbol_count": 123,
        },
        "batch_size": batch_size,
        "batch_count": len(batches),
        "symbols_per_batch": [batch["symbol_count"] for batch in batches],
        "required_filters": {
            "category": ["Contract Adjustment", "Options"],
            "posted_date_end": DECISION_DATE.isoformat(),
            "effective_date_end": DECISION_DATE.isoformat(),
        },
        "batches": batches,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def _parse_date(value: Any, field: str, identifier: str) -> date | None:
    if value in (None, "", "-", "N/A"):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    for fmt in ("%Y-%m-%d", "%b-%d-%Y", "%B-%d-%Y", "%m/%d/%Y", "%m-%d-%Y"):
        try:
            return datetime.strptime(raw[: len(raw)], fmt).date()
        except ValueError:
            continue
    try:
        return date.fromisoformat(raw[:10])
    except ValueError as exc:
        raise ValueError(f"invalid_{field}:{identifier}:{value}") from exc


def _normalized_csv_row(row: dict[str, Any]) -> dict[str, str]:
    normalized = {}
    for key, value in row.items():
        clean = "".join(character.lower() if character.isalnum() else "_" for character in str(key)).strip("_")
        normalized[clean] = "" if value is None else str(value).strip()
    return normalized


def _csv_value(row: dict[str, str], *names: str) -> str:
    for name in names:
        value = row.get(name)
        if value:
            return value
    return ""


def _load_memo_exports(
    memo_dir: Path,
) -> tuple[list[dict[str, str]], int, int, Path | None, int, int, int]:
    """Load, boundary-filter, and deduplicate all batch CSV exports."""

    files = sorted(memo_dir.glob("*.csv"))
    unique: dict[tuple[str, str, str, str], dict[str, str]] = {}
    duplicate_count = 0
    raw_row_count = 0
    future_posted_count = 0
    future_effective_count = 0
    for path in files:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for raw in reader:
                raw_row_count += 1
                row = _normalized_csv_row(raw)
                memo_number = _csv_value(row, "number", "memo_number", "memo")
                post_date = _csv_value(row, "post_date", "posted_date", "postdate")
                effective_date = _csv_value(
                    row, "effective_date", "effectivedate", "ex_eff_date", "ex_eff"
                )
                title = _csv_value(row, "title", "memo_title")
                if not memo_number and not title:
                    raise ValueError(f"memo_csv_row_missing_identity:{path}")
                identifier = memo_number or title
                posted = _parse_date(post_date, "memo_post_date", identifier)
                effective = _parse_date(effective_date, "memo_effective_date", identifier)
                if posted is not None and posted > DECISION_DATE:
                    future_posted_count += 1
                if effective is not None and effective > DECISION_DATE:
                    future_effective_count += 1
                if (
                    (posted is not None and posted > DECISION_DATE)
                    or (effective is not None and effective > DECISION_DATE)
                ):
                    continue
                identity = (memo_number, post_date, effective_date, title)
                if identity in unique:
                    duplicate_count += 1
                else:
                    unique[identity] = {
                        "memo_number": memo_number,
                        "memo_post_date": post_date,
                        "memo_effective_date": effective_date,
                        "title": title,
                        "source_csv": str(path),
                        "source_csv_sha256": sha256(path),
                    }
    evidence_path = None
    if files:
        evidence_path = memo_dir / "deduplicated_occ_memo_rows.jsonl"
        with evidence_path.open("w", encoding="utf-8", newline="\n") as handle:
            for key in sorted(unique):
                handle.write(json.dumps(unique[key], sort_keys=True) + "\n")
    return (
        list(unique.values()),
        len(files),
        duplicate_count,
        evidence_path,
        raw_row_count,
        future_posted_count,
        future_effective_count,
    )


class _VisibleTextParser(HTMLParser):
    """Small, dependency-free parser for manually saved OCC HTML pages."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())

    def text(self) -> str:
        return " ".join(self.parts)


def _manual_file_text(path: Path) -> str:
    """Read saved OCC HTML/text/JSON/PDF evidence without network or OCR."""

    suffix = path.suffix.lower()
    if suffix in {".html", ".htm"}:
        parser = _VisibleTextParser()
        parser.feed(path.read_text(encoding="utf-8-sig", errors="replace"))
        return parser.text()
    if suffix in {".txt", ".json", ".jsonl"}:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    if suffix == ".pdf":
        return _pdf_text(path)
    raise ValueError(f"unsupported_manual_occ_detail_extension:{path.name}")


def _pdf_literal_text(value: bytes) -> str:
    """Decode common PDF literal-string escapes from a content stream."""

    output = bytearray()
    index = 0
    simple = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
    while index < len(value):
        byte = value[index]
        if byte != 0x5C:
            output.append(byte)
            index += 1
            continue
        index += 1
        if index >= len(value):
            break
        escaped = value[index]
        if escaped in simple:
            output.append(simple[escaped])
            index += 1
        elif escaped in b"()\\":
            output.append(escaped)
            index += 1
        elif 48 <= escaped <= 55:
            digits = [escaped]
            index += 1
            while index < len(value) and len(digits) < 3 and 48 <= value[index] <= 55:
                digits.append(value[index])
                index += 1
            output.append(int(bytes(digits), 8))
        else:
            output.append(escaped)
            index += 1
    return output.decode("latin-1", errors="replace")


def _pdf_text(path: Path) -> str:
    """Extract text-bearing PDF strings without OCR, rendering, or link access."""

    payload = path.read_bytes()
    chunks: list[str] = []
    stream_pattern = re.compile(rb"stream\r?\n")
    for marker in stream_pattern.finditer(payload):
        start = marker.end()
        end = payload.find(b"endstream", start)
        if end < 0:
            continue
        raw = payload[start:end].rstrip(b"\r\n")
        dictionary_start = payload.rfind(b"<<", 0, marker.start())
        dictionary_end = payload.rfind(b">>", 0, marker.start())
        dictionary = payload[dictionary_start:dictionary_end + 2] if dictionary_start >= 0 and dictionary_end > dictionary_start else b""
        if b"/FlateDecode" in dictionary:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                continue
        for literal in re.findall(rb"\((?:\\.|[^()\\])*\)", raw):
            chunks.append(_pdf_literal_text(literal[1:-1]))
        for encoded in re.findall(rb"<([0-9A-Fa-f]{2,})>", raw):
            try:
                chunks.append(bytes.fromhex(encoded.decode("ascii")).decode("latin-1", errors="replace"))
            except ValueError:
                continue
    text = " ".join(chunk.strip() for chunk in chunks if chunk.strip())
    if not text:
        raise ValueError(f"manual_pdf_text_unavailable:{path.name}")
    return text


def _iso_date_from_text(value: str, field: str, identifier: str) -> str:
    parsed = _parse_date(value, field, identifier)
    return parsed.isoformat() if parsed is not None else ""


def _date_from_manual_text(text: str, labels: tuple[str, ...], field: str, identifier: str) -> str:
    label_pattern = "|".join(re.escape(label) for label in labels)
    match = re.search(
        rf"(?:{label_pattern})\s*(?:date)?\s*[:\-]?\s*"
        rf"([A-Za-z]{{3,9}}[-/ ]\d{{1,2}}[-/ ]\d{{4}}|\d{{1,2}}/\d{{1,2}}/\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}})",
        text,
        flags=re.IGNORECASE,
    )
    return _iso_date_from_text(match.group(1), field, identifier) if match else ""


def _standard_spec_definitions(detail_directory: Path) -> list[dict[str, Any]]:
    return [
        {
            "authority_id": "OCC_EQUITY_OPTIONS_PRODUCT_SPECIFICATIONS",
            "product_class": "equity",
            "url": OCC_EQUITY_SPEC_URL,
            "expected_filename": "occ_equity_options_product_specifications.html",
            "import_directory": str(detail_directory),
            "format_preference": ["html", "txt"],
            "required_phrases": [
                "standard equity option",
                "100 shares",
                "corporate actions",
                "adjusted",
            ],
            "coverage_rule": "normative_standard_only; no historical adjustment memo may apply",
        },
        {
            "authority_id": "OCC_ETF_OPTIONS_PRODUCT_SPECIFICATIONS",
            "product_class": "etf",
            "url": OCC_ETF_SPEC_URL,
            "expected_filename": "occ_etf_options_product_specifications.html",
            "import_directory": str(detail_directory),
            "format_preference": ["html", "txt"],
            "required_phrases": [
                "standard ETF option",
                "100 shares",
                "corporate actions",
                "adjusted",
            ],
            "coverage_rule": "normative_standard_only; no historical adjustment memo may apply",
        },
    ]


def build_detail_acquisition_manifest(
    identity_path: Path,
    authority_path: Path,
    memo_dir: Path,
    output_path: Path,
    standard_contract_path: Path,
    detail_directory: Path,
) -> dict[str, Any]:
    """Create the bounded manual contract for two OCC specs and relevant memos."""

    identities = _jsonl(identity_path)
    identity_by_key = {str(row["contract_identifier"]): row for row in identities}
    if len(identity_by_key) != 1757:
        raise ValueError(f"required_identity_count:{len(identity_by_key)}")
    authority = _jsonl(authority_path)
    authority_by_key = {str(row["contract_identifier"]): row for row in authority}
    if set(authority_by_key) != set(identity_by_key) or len(authority) != 1757:
        raise ValueError("authority_identity_coverage_mismatch")
    (
        memo_rows,
        memo_file_count,
        memo_duplicate_count,
        _memo_evidence_path,
        memo_rows_read_count,
        future_posted_count,
        future_effective_count,
    ) = _load_memo_exports(memo_dir)
    memo_by_number = {
        str(row["memo_number"]): row for row in memo_rows if str(row.get("memo_number", ""))
    }
    ambiguous = [
        row
        for row in authority
        if str(row.get("standard_adjusted_classification", "")).lower() == "ambiguous"
    ]
    if len(ambiguous) != 105:
        raise ValueError(f"ambiguous_contract_count:{len(ambiguous)}")
    memo_to_contracts: dict[str, list[str]] = {}
    for row in ambiguous:
        identifier = str(row["contract_identifier"])
        numbers = sorted({str(number) for number in row.get("memo_evidence_numbers", []) if str(number)})
        if not numbers:
            raise ValueError(f"ambiguous_contract_without_memo_evidence:{identifier}")
        for number in numbers:
            if number not in memo_by_number:
                raise ValueError(f"memo_not_in_boundary_exports:{number}")
            memo_to_contracts.setdefault(number, []).append(identifier)
    memo_details: list[dict[str, Any]] = []
    for number in sorted(memo_to_contracts, key=lambda value: (int(value) if value.isdigit() else 10**18, value)):
        memo = memo_by_number[number]
        affected = sorted(set(memo_to_contracts[number]))
        memo_details.append(
            {
                "memo_number": number,
                "title": memo.get("title", ""),
                "posted_date": _iso_date_from_text(memo.get("memo_post_date", ""), "memo_post_date", number),
                "effective_date": _iso_date_from_text(memo.get("memo_effective_date", ""), "memo_effective_date", number),
                "source_csv": memo.get("source_csv", ""),
                "source_csv_sha256": memo.get("source_csv_sha256", ""),
                "browser_url": f"{OCC_MEMO_DETAIL_URL}?number={number}",
                "expected_filename": f"occ_memo_detail_20260710_{number}.html",
                "affected_contract_count": len(affected),
                "affected_contract_identifiers": affected,
                "affected_underlying_symbols": sorted({str(authority_by_key[key]["underlying_symbol"]) for key in affected}),
                "required_detail_fields": [
                    "memo_number",
                    "posted_date",
                    "effective_date",
                    "option_symbol_or_series_applicability",
                    "premium_strike_multiplier",
                    "deliverable_semantics",
                    "standard_adjusted_classification",
                ],
            }
        )
    standard_specs = _standard_spec_definitions(detail_directory)
    candidate_standard_identifiers = sorted(
        str(row["contract_identifier"])
        for row in authority
        if str(row.get("standard_adjusted_classification", "")).lower() == "unresolved"
    )
    ambiguous_identifiers = sorted(str(row["contract_identifier"]) for row in ambiguous)
    standard_contract = {
        "artifact_type": "signalforge_occ_standard_contract_specification_import_contract",
        "schema_version": "1.0.445mftfidbambs5",
        "decision_date": DECISION_DATE.isoformat(),
        "manual_import_directory": str(detail_directory),
        "specifications": standard_specs,
        "resolution_rule": "A standard 100-share authority requires explicit product_class, a physically imported matching specification, and zero applicable in-boundary memo evidence for the required series.",
        "default_multiplier_forbidden": True,
    }
    standard_contract_path.parent.mkdir(parents=True, exist_ok=True)
    standard_contract_path.write_text(json.dumps(standard_contract, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest = {
        "artifact_type": "signalforge_occ_multiplier_detail_acquisition_manifest",
        "schema_version": "1.0.445mftfidbambs5",
        "decision_date": DECISION_DATE.isoformat(),
        "required_contract_count": 1757,
        "candidate_standard_contract_count": len(authority) - len(ambiguous),
        "ambiguous_contract_count": len(ambiguous),
        "candidate_standard_contract_identifiers": candidate_standard_identifiers,
        "ambiguous_contract_identifiers": ambiguous_identifiers,
        "distinct_relevant_memo_count": len(memo_details),
        "memo_rows_read_count": memo_rows_read_count,
        "memo_unique_row_count": len(memo_rows),
        "memo_duplicate_row_count": memo_duplicate_count,
        "relevant_in_boundary_memo_row_count": len(memo_details),
        "irrelevant_in_boundary_memo_row_count": len(memo_rows) - len(memo_details),
        "future_posted_memo_excluded_count": future_posted_count,
        "future_effective_memo_excluded_count": future_effective_count,
        "memo_csv_file_count": memo_file_count,
        "accepted_identity_inventory": {"path": str(identity_path), "sha256": sha256(identity_path), "row_count": len(identities)},
        "authority_input": {"path": str(authority_path), "sha256": sha256(authority_path), "row_count": len(authority)},
        "standard_specification_import_contract": {"path": str(standard_contract_path), "sha256": sha256(standard_contract_path)},
        "manual_import_directory": str(detail_directory),
        "standard_specifications": standard_specs,
        "memo_detail_files": memo_details,
        "future_memo_policy": "reject posted or effective dates after 2026-07-10; excluded rows never affect authority",
        "default_multiplier_policy": "forbidden",
        "current_alpaca_policy": "forbidden",
        "manual_acquisition_required": True,
        "memo_to_contract_coverage": {detail["memo_number"]: detail["affected_contract_identifiers"] for detail in memo_details},
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def _load_detail_manifest(path: Path | None, inventory_path: Path | None = None) -> dict[str, Any]:
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("required_contract_count") != 1757:
        raise ValueError("detail_manifest_population_mismatch")
    # The final requirement uses native filenames from the physical inventory,
    # while the earlier acquisition manifest used HTML placeholders. Normalize
    # both shapes without changing authority semantics.
    if data.get("normative_specification_pages") and data.get("memo_detail_pages"):
        data["standard_specifications"] = [
            {
                "authority_id": f"OCC_{str(item.get('product_class', '')).upper()}_OPTIONS_PRODUCT_SPECIFICATIONS",
                "product_class": item.get("product_class", ""),
                "url": item.get("url", ""),
                "expected_filename": item.get("expected_filename", ""),
                "required_phrases": ["100 shares", "corporate action", "adjusted"],
            }
            for item in data["normative_specification_pages"]
        ]
        data["memo_detail_files"] = [
            {
                "memo_number": item.get("memo_number", ""),
                "title": item.get("title", ""),
                "posted_date": item.get("posted_date", ""),
                "effective_date": item.get("effective_date", ""),
                "browser_url": item.get("expected_normal_browser_memo_url", ""),
                "expected_filename": item.get("expected_filename", ""),
                "affected_contract_identifiers": item.get("affected_required_contract_ids", []),
                "affected_contract_count": item.get("affected_required_contract_count", 0),
            }
            for item in data["memo_detail_pages"]
        ]
    if inventory_path is not None:
        inventory_payload = json.loads(inventory_path.read_text(encoding="utf-8-sig"))
        inventory = (inventory_payload.get("items") if isinstance(inventory_payload, dict) else inventory_payload)
        if not isinstance(inventory, list) or len(inventory) != 15:
            raise ValueError("evidence_inventory_must_contain_15_files")
        inventory_by_name = {str(item.get("label", "")): item for item in inventory}
        for item in inventory:
            path_value = Path(str(item.get("path", "")))
            if not path_value.exists():
                raise ValueError(f"evidence_inventory_file_missing:{path_value}")
            actual_hash = sha256(path_value).lower()
            declared_hash = str(item.get("sha256", "")).lower()
            if actual_hash != declared_hash:
                raise ValueError(f"evidence_inventory_sha_mismatch:{path_value.name}")
        spec_by_class = {str(item.get("product_class", "")).lower(): item for item in data.get("standard_specifications", [])}
        for item in spec_by_class.values():
            product_class = str(item.get("product_class", "")).lower()
            inventory_item = next(
                (candidate for label, candidate in inventory_by_name.items()
                 if product_class in label.lower() and "product specifications" in label.lower()),
                None,
            )
            if inventory_item:
                item["expected_filename"] = Path(str(inventory_item["path"])).name
        memo_by_number = {str(item.get("memo_number", "")): item for item in data.get("memo_detail_files", [])}
        for inventory_item in inventory:
            label = str(inventory_item.get("label", ""))
            match = re.fullmatch(r"OCC memo (\\d+)", label, flags=re.IGNORECASE)
            if match and match.group(1) in memo_by_number:
                memo_by_number[match.group(1)]["expected_filename"] = Path(str(inventory_item["path"])).name
        data["evidence_inventory_path"] = str(inventory_path)
        data["evidence_inventory_sha256"] = sha256(inventory_path)
    return data


def _load_standard_spec_authority(
    spec_directory: Path | None,
    detail_manifest: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Validate manually saved normative OCC product specifications."""

    if spec_directory is None:
        return {}, []
    definitions = detail_manifest.get("standard_specifications") or _standard_spec_definitions(spec_directory)
    covered: dict[str, dict[str, Any]] = {}
    used: list[str] = []
    seen_product_classes: set[str] = set()
    for definition in definitions:
        expected = str(definition.get("expected_filename", ""))
        if not expected:
            continue
        path = spec_directory / expected
        if not path.exists():
            continue
        text = _manual_file_text(path).lower()
        if "100 shares" not in text or "corporate action" not in text or "adjusted" not in text:
            raise ValueError(f"standard_specification_evidence_incomplete:{path.name}")
        product_class = str(definition.get("product_class", "")).lower()
        if product_class not in {"equity", "etf"}:
            raise ValueError(f"standard_specification_product_class_invalid:{path.name}")
        if product_class in seen_product_classes:
            raise ValueError(f"duplicate_standard_spec_product_class:{product_class}")
        seen_product_classes.add(product_class)
        covered[product_class] = {
            "authority_id": definition.get("authority_id", ""),
            "product_class": product_class,
            "path": str(path),
            "sha256": sha256(path),
            "source_url": definition.get("url", ""),
            "standard_multiplier": 100.0,
            "deliverable_semantics": "100 shares of underlying per standard contract (OCC specification)",
        }
        used.append(str(path))
    return covered, sorted(used)


def _detail_date(text: str, labels: tuple[str, ...], field: str, memo_number: str) -> str:
    value = _date_from_manual_text(text, labels, field, memo_number)
    if not value:
        raise ValueError(f"memo_detail_missing_{field}:{memo_number}")
    return value


def _load_memo_detail_authority(
    detail_directory: Path | None,
    detail_manifest: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], list[str], int, int, int]:
    """Load explicit contract economics from saved OCC detail files.

    HTML/text exports are parsed conservatively.  A record is usable only when
    the detail contains an exact required OSI/series identity, one explicit
    premium/strike multiplier, one deliverable description, and an unambiguous
    adjusted/standard classification.  JSON records may carry the same fields
    explicitly and are useful when the browser export is saved as structured
    text.  A memo title or a symbol-only mention never resolves a contract.
    """

    if detail_directory is None or not detail_manifest:
        return {}, [], 0, 0, 0
    records: dict[str, dict[str, Any]] = {}
    used_files: list[str] = []
    future_posted = 0
    future_effective = 0
    ambiguous_records = 0
    for memo in detail_manifest.get("memo_detail_files", []):
        memo_number = str(memo.get("memo_number", ""))
        expected = str(memo.get("expected_filename", ""))
        if not memo_number or not expected:
            continue
        path = detail_directory / expected
        if not path.exists():
            continue
        used_files.append(str(path))
        raw_text = _manual_file_text(path)
        parsed_records: list[dict[str, Any]] = []
        payload_meta: dict[str, Any] = {}
        if path.suffix.lower() == ".json":
            payload = json.loads(raw_text)
            if isinstance(payload, dict):
                payload_number = str(payload.get("memo_number", memo_number))
                if payload_number != memo_number:
                    raise ValueError(f"memo_detail_number_mismatch:{path.name}")
                payload_meta = payload
                parsed_records = list(payload.get("records", []))
            elif isinstance(payload, list):
                parsed_records = list(payload)
        if path.suffix.lower() == ".json":
            for item in parsed_records:
                if not isinstance(item, dict):
                    raise ValueError(f"memo_detail_record_not_object:{path.name}")
                identifier = str(item.get("contract_identifier", ""))
                osi = str(item.get("reconstructed_osi_symbol", ""))
                if not identifier and not osi:
                    ambiguous_records += 1
                    continue
                posted_value = str(item.get("posted_date", payload_meta.get("posted_date", memo.get("posted_date", ""))))
                effective_value = str(item.get("effective_date", payload_meta.get("effective_date", memo.get("effective_date", ""))))
                posted = _iso_date_from_text(posted_value, "memo_post_date", memo_number)
                effective = _iso_date_from_text(effective_value, "memo_effective_date", memo_number)
                if posted and date.fromisoformat(posted) > DECISION_DATE:
                    future_posted += 1
                    continue
                if effective and date.fromisoformat(effective) > DECISION_DATE:
                    future_effective += 1
                    continue
                try:
                    premium = float(item["premium_strike_multiplier"])
                    deliverable = str(item["deliverable_semantics"]).strip()
                    classification = str(item["standard_adjusted_classification"]).strip().lower()
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"memo_detail_economics_incomplete:{memo_number}") from exc
                if not math.isfinite(premium) or premium <= 0 or not deliverable or classification not in {"standard", "adjusted", "nonstandard"}:
                    raise ValueError(f"memo_detail_economics_invalid:{memo_number}")
                key = identifier or osi
                if key in records:
                    raise ValueError(f"duplicate_memo_detail_contract:{key}")
                records[key] = {
                    "contract_identifier": identifier,
                    "reconstructed_osi_symbol": osi,
                    "multiplier": premium,
                    "premium_strike_multiplier": premium,
                    "deliverable_semantics": deliverable,
                    "standard_adjusted_classification": classification,
                    "memo_number": memo_number,
                    "memo_post_date": posted,
                    "memo_effective_date": effective,
                    "authority_source": "OCC_INFORMATION_MEMO_DETAIL_MANUAL_EXPORT",
                    "source_url": f"{OCC_MEMO_DETAIL_URL}?number={memo_number}",
                    "source_sha256": sha256(path),
                    "source_detail_path": str(path),
                }
            continue
        posted = _detail_date(raw_text, ("Posted", "Post Date"), "memo_post_date", memo_number)
        effective = _detail_date(raw_text, ("Effective", "Ex Date", "Ex-Date"), "memo_effective_date", memo_number)
        if date.fromisoformat(posted) > DECISION_DATE:
            future_posted += 1
            continue
        if date.fromisoformat(effective) > DECISION_DATE:
            future_effective += 1
            continue
        multiplier_matches = re.findall(
            r"(?:new\s+multiplier|premium\s*(?:/|-)\s*strike\s+multiplier|premium\s+multiplier)\s*[:\-]?\s*([0-9]+(?:\.[0-9]+)?)",
            raw_text,
            flags=re.IGNORECASE,
        )
        deliverable_matches = re.findall(
            r"(?:new\s+deliverable(?:\s+per\s+contract)?|deliverable(?:\s+per\s+contract)?)\s*[:\-]?\s*(.{5,180}?)(?=(?:effective|option\s+symbol|$))",
            raw_text,
            flags=re.IGNORECASE,
        )
        osi_matches = sorted(set(re.findall(r"\b[A-Z0-9]{1,10}\d{6}[CP]\d{8}\b", raw_text.upper())))
        classifications = re.findall(r"\b(adjusted|nonstandard|standard)\b", raw_text.lower())
        if len(set(multiplier_matches)) != 1 or len(deliverable_matches) != 1 or len(osi_matches) == 0 or not classifications:
            ambiguous_records += 1
            continue
        classification = "adjusted" if any(value in {"adjusted", "nonstandard"} for value in classifications) else "standard"
        premium = float(multiplier_matches[0])
        deliverable = " ".join(deliverable_matches[0].split())
        for osi in osi_matches:
            key = osi
            if key in records:
                raise ValueError(f"duplicate_memo_detail_contract:{key}")
            records[key] = {
                "contract_identifier": "",
                "reconstructed_osi_symbol": osi,
                "multiplier": premium,
                "premium_strike_multiplier": premium,
                "deliverable_semantics": deliverable,
                "standard_adjusted_classification": classification,
                "memo_number": memo_number,
                "memo_post_date": posted,
                "memo_effective_date": effective,
                "authority_source": "OCC_INFORMATION_MEMO_DETAIL_MANUAL_EXPORT",
                "source_url": f"{OCC_MEMO_DETAIL_URL}?number={memo_number}",
                "source_sha256": sha256(path),
                "source_detail_path": str(path),
            }
    return records, sorted(used_files), future_posted, future_effective, ambiguous_records


def build_manual_authority(
    identity_path: Path,
    memo_dir: Path,
    output_path: Path,
    provenance_path: Path | None = None,
) -> dict[str, Any]:
    """Materialize one explicit authority row per required series.

    OCC CSV exports are memo-level evidence.  They do not contain the
    contract-specific multiplier or deliverable needed to resolve a series.
    Therefore this builder records every identity, attaches symbol-matched memo
    evidence where present, and marks economics unresolved until physical
    contract evidence is supplied.  It never assigns a default multiplier.
    """

    identities = _jsonl(identity_path)
    identity_by_key = {str(row["contract_identifier"]): row for row in identities}
    if len(identity_by_key) != 1757:
        raise ValueError(f"required_identity_count:{len(identity_by_key)}")
    (
        memo_rows,
        memo_file_count,
        memo_duplicate_count,
        memo_evidence_path,
        memo_rows_read_count,
        future_posted_count,
        future_effective_count,
    ) = _load_memo_exports(memo_dir)
    csv_files = sorted(memo_dir.glob("*.csv"))

    def csv_row_count(path: Path) -> int:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return sum(1 for _ in csv.DictReader(handle))

    if provenance_path is None:
        provenance_path = output_path.parent / "occ_memo_export_provenance_v1445mftfidbambs4.json"
    provenance = {
        "artifact_type": "signalforge_occ_manual_memo_export_provenance",
        "schema_version": "1.0.445mftfidbambs4",
        "decision_date": DECISION_DATE.isoformat(),
        "import_directory": str(memo_dir),
        "csv_file_count": memo_file_count,
        "csv_files": [
            {
                "file_name": path.name,
                "path": str(path),
                "sha256": sha256(path),
                "row_count": csv_row_count(path),
            }
            for path in csv_files
        ],
        "memo_unique_row_count": len(memo_rows),
        "memo_duplicate_row_count": memo_duplicate_count,
        "memo_rows_read_count": memo_rows_read_count,
        "future_posted_memo_excluded_count": future_posted_count,
        "future_effective_memo_excluded_count": future_effective_count,
        "deduplicated_memo_evidence": str(memo_evidence_path) if memo_evidence_path else None,
        "posted_date_end": DECISION_DATE.isoformat(),
        "effective_date_end": DECISION_DATE.isoformat(),
        "future_memo_policy": "reject",
        "authority_scope": "memo_level_evidence_only_no_contract_economics_present",
    }
    provenance_path.parent.mkdir(parents=True, exist_ok=True)
    provenance_path.write_text(json.dumps(provenance, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    provenance_sha = sha256(provenance_path)

    def symbol_matches(symbol: str, title: str) -> bool:
        return bool(re.search(rf"(?<![A-Z0-9]){re.escape(symbol.upper())}(?![A-Z0-9])", title.upper()))

    def parsed_iso(value: str, field: str, identifier: str) -> str:
        parsed = _parse_date(value, field, identifier)
        return parsed.isoformat() if parsed is not None else ""

    authority_rows: list[dict[str, Any]] = []
    for identifier in sorted(identity_by_key):
        identity = identity_by_key[identifier]
        matches = [
            memo for memo in memo_rows
            if symbol_matches(str(identity["occ_search_symbol"]), memo.get("title", ""))
        ]
        matches.sort(
            key=lambda memo: (
                parsed_iso(memo.get("memo_effective_date", ""), "memo_effective_date", memo.get("memo_number", "")) or "",
                parsed_iso(memo.get("memo_post_date", ""), "memo_post_date", memo.get("memo_number", "")) or "",
                memo.get("memo_number", ""),
            ),
            reverse=True,
        )
        selected = matches[0] if matches else None
        row: dict[str, Any] = {
            "contract_identifier": identifier,
            "underlying_symbol": str(identity["underlying_symbol"]),
            "occ_search_symbol": str(identity["occ_search_symbol"]),
            "expiration": str(identity["expiration"]),
            "right": str(identity["right"]),
            "strike": float(identity["strike"]),
            "reconstructed_osi_symbol": str(identity["reconstructed_osi_symbol"]),
            "multiplier": None,
            "premium_strike_multiplier": None,
            "deliverable_semantics": None,
            "standard_adjusted_classification": (
                "ambiguous" if selected else "unresolved"
            ),
            "resolution_status": (
                "UNRESOLVED_SYMBOL_MATCHED_MEMO_WITHOUT_CONTRACT_ECONOMICS"
                if selected
                else "UNRESOLVED_NO_CONTRACT_SPECIFIC_MEMO_OR_STANDARD_AUTHORITY"
            ),
            "memo_number": selected["memo_number"] if selected else "",
            "memo_post_date": parsed_iso(selected["memo_post_date"], "memo_post_date", identifier) if selected else "",
            "memo_effective_date": parsed_iso(selected["memo_effective_date"], "memo_effective_date", identifier) if selected else "",
            "memo_title": selected["title"] if selected else "",
            "memo_evidence_numbers": [memo["memo_number"] for memo in matches if memo.get("memo_number")],
            "memo_evidence_titles": [memo["title"] for memo in matches if memo.get("title")],
            "authority_source": "OCC_INFORMATION_MEMO_CSV_EXPORT_MEMO_LEVEL_ONLY",
            "source_url": OCC_SEARCH_URL,
            "source_sha256": selected["source_csv_sha256"] if selected else provenance_sha,
            "source_export_provenance_path": str(provenance_path),
            "source_export_provenance_sha256": provenance_sha,
            "source_export_file_count": memo_file_count,
            "source_export_unique_memo_row_count": len(memo_rows),
            "source_export_duplicate_memo_row_count": memo_duplicate_count,
            "default_multiplier_applied": False,
            "current_alpaca_used": False,
        }
        authority_rows.append(row)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in authority_rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
    return {
        "authority_output": str(output_path),
        "authority_output_sha256": sha256(output_path),
        "authority_row_count": len(authority_rows),
        "memo_csv_file_count": memo_file_count,
        "memo_unique_row_count": len(memo_rows),
        "memo_duplicate_row_count": memo_duplicate_count,
        "memo_rows_read_count": memo_rows_read_count,
        "future_posted_memo_excluded_count": future_posted_count,
        "future_effective_memo_excluded_count": future_effective_count,
        "memo_evidence_path": str(memo_evidence_path) if memo_evidence_path else None,
        "memo_export_provenance_path": str(provenance_path),
        "memo_export_provenance_sha256": provenance_sha,
        "symbol_matched_memo_row_count": sum(1 for row in authority_rows if row["memo_number"]),
        "explicit_unresolved_row_count": len(authority_rows),
    }


def validate_authority_import(
    identity_path: Path,
    authority_path: Path,
    output_path: Path,
    result_path: Path,
    memo_dir: Path | None = None,
    standard_spec_directory: Path | None = None,
    memo_detail_directory: Path | None = None,
    detail_manifest_path: Path | None = None,
    evidence_inventory_path: Path | None = None,
) -> dict[str, Any]:
    identities = _jsonl(identity_path)
    identity_by_key = {str(row["contract_identifier"]): row for row in identities}
    required = set(identity_by_key)
    if len(required) != 1757:
        raise ValueError(f"required_identity_count:{len(required)}")
    memo_rows: list[dict[str, str]] = []
    memo_file_count = memo_duplicate_count = 0
    memo_evidence_path: Path | None = None
    if memo_dir is not None:
        (
            memo_rows,
            memo_file_count,
            memo_duplicate_count,
            memo_evidence_path,
            memo_rows_read_count,
            future_posted_count,
            future_effective_count,
        ) = _load_memo_exports(memo_dir)
    else:
        memo_rows_read_count = 0
        future_posted_count = 0
        future_effective_count = 0
    detail_manifest = _load_detail_manifest(detail_manifest_path, evidence_inventory_path)
    standard_specs, standard_spec_files_used = _load_standard_spec_authority(
        standard_spec_directory, detail_manifest
    )
    (
        memo_detail_records,
        memo_detail_files_used,
        detail_future_posted_count,
        detail_future_effective_count,
        memo_detail_ambiguous_count,
    ) = _load_memo_detail_authority(memo_detail_directory, detail_manifest)
    imported = _jsonl(authority_path)
    resolved: dict[str, dict[str, Any]] = {}
    ambiguous: list[str] = []
    unresolved_ids: set[str] = set()
    for row in imported:
        row = dict(row)
        identifier = str(row.get("contract_identifier", ""))
        if not identifier:
            raise ValueError("authority_missing_contract_identifier")
        if identifier in resolved or identifier in unresolved_ids:
            raise ValueError(f"duplicate_authority_contract:{identifier}")
        classification = str(row.get("standard_adjusted_classification", "")).strip().lower()
        resolution_status = str(row.get("resolution_status", "")).strip().upper()
        explicit_unresolved = classification in {"ambiguous", "unknown", "unresolved", "uncertain"} or resolution_status.startswith("UNRESOLVED")
        detail = memo_detail_records.get(identifier) or memo_detail_records.get(str(row.get("reconstructed_osi_symbol", "")))
        if explicit_unresolved and detail is not None:
            row.update(detail)
            row["contract_identifier"] = identifier
            row["underlying_symbol"] = str(identity_by_key.get(identifier, {}).get("underlying_symbol", row.get("underlying_symbol", "")))
            row["occ_search_symbol"] = str(identity_by_key.get(identifier, {}).get("occ_search_symbol", row.get("occ_search_symbol", "")))
            row["expiration"] = str(identity_by_key.get(identifier, {}).get("expiration", row.get("expiration", "")))
            row["right"] = str(identity_by_key.get(identifier, {}).get("right", row.get("right", "")))
            row["strike"] = identity_by_key.get(identifier, {}).get("strike", row.get("strike"))
            row["reconstructed_osi_symbol"] = str(identity_by_key.get(identifier, {}).get("reconstructed_osi_symbol", row.get("reconstructed_osi_symbol", "")))
            row["resolution_status"] = "RESOLVED_OCC_MEMO_DETAIL"
            classification = str(row.get("standard_adjusted_classification", "")).strip().lower()
            resolution_status = "RESOLVED_OCC_MEMO_DETAIL"
            explicit_unresolved = False
        exhaustive_memo_search = (
            int(row.get("source_export_file_count", 0) or 0) == 13
            and int(row.get("source_export_unique_memo_row_count", 0) or 0) >= 1
            and not row.get("memo_evidence_numbers")
        )
        if explicit_unresolved and classification == "unresolved" and exhaustive_memo_search:
            product_class = str(row.get("product_class", "")).strip().lower()
            spec = standard_specs.get(product_class)
            if spec is not None:
                row.update(
                    {
                        "multiplier": spec["standard_multiplier"],
                        "premium_strike_multiplier": spec["standard_multiplier"],
                        "deliverable_semantics": spec["deliverable_semantics"],
                        "standard_adjusted_classification": "standard",
                        "resolution_status": "RESOLVED_OCC_STANDARD_SPECIFICATION_NO_ADJUSTMENT",
                        "authority_source": "OCC_STANDARD_PRODUCT_SPECIFICATION_AND_BOUNDARY_MEMO_SEARCH",
                        "source_url": spec["source_url"],
                        "source_sha256": spec["sha256"],
                        "standard_specification_path": spec["path"],
                        "standard_specification_sha256": spec["sha256"],
                        "default_multiplier_applied": False,
                    }
                )
                classification = "standard"
                resolution_status = "RESOLVED_OCC_STANDARD_SPECIFICATION_NO_ADJUSTMENT"
                explicit_unresolved = False
        if explicit_unresolved:
            required_fields = (
                "contract_identifier",
                "underlying_symbol",
                "occ_search_symbol",
                "expiration",
                "right",
                "strike",
                "reconstructed_osi_symbol",
                "standard_adjusted_classification",
                "authority_source",
                "source_url",
                "source_sha256",
            )
        else:
            required_fields = REQUIRED_AUTHORITY_FIELDS
        missing = [field for field in required_fields if row.get(field) in (None, "")]
        if missing:
            raise ValueError(f"authority_missing_fields:{identifier}:{','.join(missing)}")
        identity = identity_by_key.get(identifier)
        if identity is None:
            raise ValueError(f"unexpected_authority_contract:{identifier}")
        for field in ("underlying_symbol", "occ_search_symbol", "expiration", "right", "reconstructed_osi_symbol"):
            if str(row[field]) != str(identity[field]):
                raise ValueError(f"authority_identity_mismatch:{identifier}:{field}")
        try:
            if abs(float(row["strike"]) - float(identity["strike"])) > 1e-9:
                raise ValueError(f"authority_identity_mismatch:{identifier}:strike")
        except (TypeError, ValueError) as exc:
            if str(exc).startswith("authority_identity_mismatch"):
                raise
            raise ValueError(f"authority_invalid_strike:{identifier}") from exc
        effective = _parse_date(row["memo_effective_date"], "memo_effective_date", identifier)
        posted = _parse_date(row["memo_post_date"], "memo_post_date", identifier)
        if posted is not None and posted > DECISION_DATE:
            raise ValueError(f"future_posted_memo_rejected:{identifier}:{posted.isoformat()}")
        if effective is not None and effective > DECISION_DATE:
            raise ValueError(f"future_effective_memo_rejected:{identifier}:{effective.isoformat()}")
        if "alpaca" in str(row["source_url"]).lower() or "alpaca" in str(row.get("authority_source", "")).lower():
            raise ValueError(f"current_alpaca_authority_forbidden:{identifier}")
        if explicit_unresolved:
            if any(row.get(field) not in (None, "") for field in ("multiplier", "premium_strike_multiplier", "deliverable_semantics")):
                raise ValueError(f"unresolved_row_contains_economics:{identifier}")
            if classification in {"ambiguous", "unknown", "uncertain"}:
                ambiguous.append(identifier)
            unresolved_ids.add(identifier)
            continue
        try:
            multiplier = float(row["multiplier"])
            premium_multiplier = float(row["premium_strike_multiplier"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid_multiplier:{identifier}") from exc
        if (
            not math.isfinite(multiplier)
            or multiplier <= 0.0
            or not math.isfinite(premium_multiplier)
            or premium_multiplier <= 0.0
            or abs(multiplier - premium_multiplier) > 1e-12
        ):
            raise ValueError(f"premium_multiplier_mismatch_or_invalid:{identifier}")
        if not math.isfinite(multiplier) or multiplier <= 0.0:
            raise ValueError(f"invalid_multiplier:{identifier}")
        resolved[identifier] = row

    missing = sorted(required - resolved.keys())
    unexpected = sorted(resolved.keys() - required)
    if unexpected:
        raise ValueError(f"unexpected_authority_contracts:{len(unexpected)}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for identifier in sorted(resolved):
            handle.write(json.dumps(resolved[identifier], sort_keys=True) + "\n")
    missing = sorted(set(missing) | unresolved_ids)
    standard_100_count = sum(
        1 for row in resolved.values()
        if str(row.get("standard_adjusted_classification", "")).strip().lower() == "standard"
        and abs(float(row["multiplier"]) - 100.0) <= 1e-12
    )
    adjusted_count = sum(
        1 for row in resolved.values()
        if str(row.get("standard_adjusted_classification", "")).strip().lower() in {"adjusted", "nonstandard"}
    )
    multiplier_distribution: dict[str, int] = {}
    deliverable_distribution: dict[str, int] = {}
    for row in resolved.values():
        multiplier_key = str(float(row["multiplier"]))
        multiplier_distribution[multiplier_key] = multiplier_distribution.get(multiplier_key, 0) + 1
        deliverable = str(row.get("deliverable_semantics", ""))
        deliverable_distribution[deliverable] = deliverable_distribution.get(deliverable, 0) + 1
    result = {
        "artifact_type": "signalforge_bounded_occ_multiplier_authority_import_result",
        "schema_version": "1.0.445mftfidbambra",
        "decision_date": DECISION_DATE.isoformat(),
        "is_ready": not missing,
        "decision": "OCC_MULTIPLIER_AUTHORITY_IMPORT_ACCEPTED" if not missing else "OCC_MULTIPLIER_AUTHORITY_IMPORT_INCOMPLETE",
        "required_contract_count": len(required),
        "imported_authority_row_count": len(imported),
        "resolved_contract_count": len(resolved),
        "unresolved_contract_count": len(missing),
        "duplicate_contract_key_count": 0,
        "future_posted_memo_rejected_count": future_posted_count,
        "future_effective_memo_rejected_count": future_effective_count,
        "future_posted_detail_rejected_count": detail_future_posted_count,
        "future_effective_detail_rejected_count": detail_future_effective_count,
        "memo_detail_ambiguous_record_count": memo_detail_ambiguous_count,
        "standard_specification_files_used": standard_spec_files_used,
        "memo_detail_files_used": memo_detail_files_used,
        "standard_spec_resolved_count": sum(1 for row in resolved.values() if str(row.get("resolution_status", "")).startswith("RESOLVED_OCC_STANDARD")),
        "memo_detail_resolved_count": sum(1 for row in resolved.values() if str(row.get("resolution_status", "")).startswith("RESOLVED_OCC_MEMO_DETAIL")),
        "ambiguous_adjusted_series_count": len(ambiguous),
        "standard_100_contract_count": standard_100_count,
        "adjusted_nonstandard_contract_count": adjusted_count,
        "multiplier_distribution": multiplier_distribution,
        "deliverable_distribution": deliverable_distribution,
        "memo_csv_file_count": memo_file_count,
        "memo_rows_read_count": memo_rows_read_count,
        "memo_duplicate_row_count": memo_duplicate_count,
        "memo_unique_row_count": len(memo_rows),
        "memo_evidence_path": str(memo_evidence_path) if memo_evidence_path else None,
        "memo_evidence_sha256": sha256(memo_evidence_path) if memo_evidence_path else None,
        "authority_input": str(authority_path),
        "authority_input_sha256": sha256(authority_path),
        "current_alpaca_used": False,
        "default_multiplier_applied": False,
        "blocker_count": 1 if missing else 0,
        "blockers": [f"unresolved_historical_multiplier_or_deliverable_authority:{len(missing)}"] if missing else [],
        "authority_output": str(output_path),
        "authority_output_sha256": sha256(output_path),
        "unresolved_contracts": missing,
        "next_gate": "RUN_SINGLE_DATE_HISTORICAL_VALUATION_MULTIPLIER_PARITY_REVALIDATION" if not missing else "ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY",
    }
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def _main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    manifest = sub.add_parser("build-manifest")
    manifest.add_argument("--identity", type=Path, required=True)
    manifest.add_argument("--output", type=Path, required=True)
    batches = sub.add_parser("build-batches")
    batches.add_argument("--frozen-manifest", type=Path, required=True)
    batches.add_argument("--output", type=Path, required=True)
    batches.add_argument("--batch-size", type=int, default=10)
    build_authority = sub.add_parser("build-authority")
    build_authority.add_argument("--identity", type=Path, required=True)
    build_authority.add_argument("--memo-dir", type=Path, required=True)
    build_authority.add_argument("--output", type=Path, required=True)
    build_authority.add_argument("--provenance", type=Path, required=False)
    detail_manifest = sub.add_parser("build-detail-manifest")
    detail_manifest.add_argument("--identity", type=Path, required=True)
    detail_manifest.add_argument("--authority", type=Path, required=True)
    detail_manifest.add_argument("--memo-dir", type=Path, required=True)
    detail_manifest.add_argument("--output", type=Path, required=True)
    detail_manifest.add_argument("--standard-contract", type=Path, required=True)
    detail_manifest.add_argument("--detail-directory", type=Path, required=True)
    validate = sub.add_parser("validate-authority")
    validate.add_argument("--identity", type=Path, required=True)
    validate.add_argument("--authority", type=Path, required=True)
    validate.add_argument("--memo-dir", type=Path, required=False)
    validate.add_argument("--standard-spec-directory", type=Path, required=False)
    validate.add_argument("--memo-detail-directory", type=Path, required=False)
    validate.add_argument("--detail-manifest", type=Path, required=False)
    validate.add_argument("--evidence-inventory", type=Path, required=False)
    validate.add_argument("--output", type=Path, required=True)
    validate.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "build-manifest":
        result = build_symbol_manifest(args.identity, args.output)
        print(json.dumps({"symbol_count": result["unique_search_symbol_count"], "contract_count": result["required_contract_count"]}, sort_keys=True))
        return 0
    if args.command == "build-batches":
        result = build_batch_manifest(args.frozen_manifest, args.output, args.batch_size)
        print(json.dumps({"batch_count": result["batch_count"], "symbols_per_batch": result["symbols_per_batch"]}, sort_keys=True))
        return 0
    if args.command == "build-authority":
        result = build_manual_authority(args.identity, args.memo_dir, args.output, args.provenance)
        print(json.dumps(result, sort_keys=True))
        return 0
    if args.command == "build-detail-manifest":
        result = build_detail_acquisition_manifest(
            args.identity,
            args.authority,
            args.memo_dir,
            args.output,
            args.standard_contract,
            args.detail_directory,
        )
        print(
            json.dumps(
                {
                    "candidate_standard_contract_count": result["candidate_standard_contract_count"],
                    "ambiguous_contract_count": result["ambiguous_contract_count"],
                    "distinct_relevant_memo_count": result["distinct_relevant_memo_count"],
                    "manual_import_directory": result["manual_import_directory"],
                },
                sort_keys=True,
            )
        )
        return 0
    result = validate_authority_import(
        args.identity,
        args.authority,
        args.output,
        args.result,
        args.memo_dir,
        args.standard_spec_directory,
        args.memo_detail_directory,
        args.detail_manifest,
        args.evidence_inventory,
    )
    print(json.dumps(result, sort_keys=True))
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())
