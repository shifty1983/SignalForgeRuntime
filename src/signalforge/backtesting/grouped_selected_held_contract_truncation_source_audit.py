from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import os
import re
import time
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


SCHEMA_VERSION = (
    "signalforge_grouped_selected_held_contract_truncation_source_audit.v1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_held_contract_truncation_source_audit"
)

EXPECTED_RIGHT_CENSOR_SUMMARY_SHA256 = (
    "de2fbd563f3371c2da68eb3b6a15723732e96ac9dfd577a525163102270f3970"
)
EXPECTED_RIGHT_CENSOR_SOURCE_SHA256 = (
    "5c81e35b92b01bfbf99a0339426d2cc6df9cf38a1fcdc8ec92f473e16a742032"
)
EXPECTED_STRUCTURE_CLASSIFICATION_SHA256 = (
    "de6f049448541f456f8237dcf0baa6139b502588d20afdee75e0bd0572ba05e4"
)
EXPECTED_LEG_SCOPE_SHA256 = (
    "acab98f643e69f3e71143fd37451ce9ce3ef8c5a1bc0c8595fb4083b2f976ded"
)
EXPECTED_CONTINUITY_SUMMARY_SHA256 = (
    "796bf181617a86ff0d032ba3af270eeb507df8f015ac329095403c7180b8be7d"
)
EXPECTED_LAYER_SCAN_SHA256 = (
    "1f1b5d52f1b7ce0d4d69532f822c6b716c6c05a07fc405502c3333c602e787c1"
)

EXPECTED_STRUCTURE_COUNT = 1_544
EXPECTED_LEG_ROW_COUNT = 3_623
EXPECTED_HISTORY_ENDED_LEG_COUNT = 2_392
EXPECTED_CLASS = "contract_history_truncated_while_source_continued"

SYMBOL_FIELDS = (
    "option_symbol",
    "contract_symbol",
    "occ_symbol",
    "canonical_contract_symbol",
    "requested_option_symbol",
    "contract",
)
DATE_FIELDS = (
    "quote_date",
    "date",
    "as_of_date",
    "asof_date",
    "trade_date",
    "decision_date",
)
BID_FIELDS = ("bid", "bid_price")
ASK_FIELDS = ("ask", "ask_price")
MID_FIELDS = ("mid", "mid_price", "mark", "mark_price")


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def normalize_option_symbol(value: Any) -> str:
    return re.sub(r"\s+", "", clean(value).upper())


def first_scalar(row: Mapping[str, Any], fields: Sequence[str]) -> Any:
    for field in fields:
        value = row.get(field)
        if value is None or isinstance(value, (dict, list, tuple, set)):
            continue
        if clean(value):
            return value
    return None


def as_number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def as_date(value: Any) -> dt.date | None:
    text = clean(value)[:10]
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def raw_quote_validity(row: Mapping[str, Any]) -> tuple[bool, tuple[str, ...]]:
    reasons: list[str] = []
    quote_date = as_date(first_scalar(row, DATE_FIELDS))
    if quote_date is None:
        reasons.append("missing_or_invalid_quote_date")

    bid = as_number(first_scalar(row, BID_FIELDS))
    ask = as_number(first_scalar(row, ASK_FIELDS))
    mid = as_number(first_scalar(row, MID_FIELDS))
    if mid is None and bid is not None and ask is not None:
        mid = (bid + ask) / 2.0

    if bid is None:
        reasons.append("missing_or_invalid_bid")
    if ask is None:
        reasons.append("missing_or_invalid_ask")
    if mid is None:
        reasons.append("missing_or_invalid_mid")
    if bid is not None and bid < 0:
        reasons.append("negative_bid")
    if bid is not None and ask is not None and ask < bid:
        reasons.append("ask_below_bid")

    explicit_complete = row.get("quote_complete")
    if explicit_complete is not None and clean(explicit_complete).lower() in {
        "false",
        "0",
        "no",
    }:
        reasons.append("explicit_quote_incomplete")

    return not reasons, tuple(sorted(set(reasons)))


def source_symbols(row: Mapping[str, Any]) -> set[str]:
    return {
        symbol
        for field in SYMBOL_FIELDS
        for symbol in [normalize_option_symbol(row.get(field))]
        if symbol
    }


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        return list(csv.DictReader(handle))


def _latest_exact_summary(
    repo_root: Path,
    filename: str,
    expected_sha256: str,
) -> tuple[Path, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob(filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            value = read_json(path)
        except Exception:
            continue
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and sha256(path) == expected_sha256
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready exact {filename} matched {expected_sha256}."
    )


def _verify(path: Path, expected_sha256: str, label: str) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {label}: {path}")
    actual = sha256(path)
    if actual != expected_sha256:
        raise ValueError(
            f"{label} changed.\nExpected: {expected_sha256}\nActual:   {actual}"
        )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    right_path, right = _latest_exact_summary(
        repo_root,
        "signalforge_grouped_selected_winner_right_censoring_"
        "construction_audit_summary.json",
        EXPECTED_RIGHT_CENSOR_SUMMARY_SHA256,
    )
    source_path = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_winner_right_censoring_construction_audit.py"
    )
    _verify(
        source_path,
        EXPECTED_RIGHT_CENSOR_SOURCE_SHA256,
        "passing right-censoring source",
    )

    paths = right.get("paths") or {}
    structure_path = Path(clean(paths.get("structure_classification")))
    leg_path = Path(clean(paths.get("leg_quote_scope")))
    _verify(
        structure_path,
        EXPECTED_STRUCTURE_CLASSIFICATION_SHA256,
        "passing structure classification",
    )
    _verify(
        leg_path,
        EXPECTED_LEG_SCOPE_SHA256,
        "passing leg quote scope",
    )

    continuity_path, continuity = _latest_exact_summary(
        repo_root,
        "signalforge_option_contract_continuity_identity_retention_"
        "audit_summary.json",
        EXPECTED_CONTINUITY_SUMMARY_SHA256,
    )
    continuity_paths = continuity.get("paths") or {}
    layer_scan_path = Path(clean(continuity_paths.get("layer_scan_summary_path")))
    _verify(
        layer_scan_path,
        EXPECTED_LAYER_SCAN_SHA256,
        "continuity source-layer scan",
    )

    layers = []
    for row in _read_csv(layer_scan_path):
        source_path_value = Path(clean(row.get("path")))
        if not source_path_value.is_file():
            continue
        layers.append(
            {
                "layer_id": clean(row.get("layer_id")),
                "layer_type": clean(row.get("layer_type")),
                "path": source_path_value,
                "bytes": int(float(row.get("bytes") or source_path_value.stat().st_size)),
                "sha256_first_64mb": clean(row.get("sha256_first_64mb")),
            }
        )
    if not layers:
        raise FileNotFoundError("No original option source layers are available.")

    return {
        "right_summary_path": right_path,
        "right_summary": right,
        "right_source_path": source_path,
        "structure_path": structure_path,
        "leg_path": leg_path,
        "continuity_summary_path": continuity_path,
        "continuity_summary": continuity,
        "layer_scan_path": layer_scan_path,
        "layers": layers,
    }


def _cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "right_summary_sha256": sha256(inputs["right_summary_path"]),
        "right_source_sha256": sha256(inputs["right_source_path"]),
        "structure_sha256": sha256(inputs["structure_path"]),
        "leg_sha256": sha256(inputs["leg_path"]),
        "continuity_summary_sha256": sha256(
            inputs["continuity_summary_path"]
        ),
        "layer_scan_sha256": sha256(inputs["layer_scan_path"]),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]


def _layer_cache_path(cache_root: Path, layer_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", layer_id)
    return cache_root / "layers" / f"{safe}.json"


def _load_layer_cache(
    path: Path,
    source: Mapping[str, Any],
) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = read_json(path)
    except Exception:
        return None
    if (
        clean(value.get("source_path")) == str(source["path"])
        and int(value.get("source_bytes") or -1)
        == int(source["path"].stat().st_size)
        and clean(value.get("sha256_first_64mb"))
        == clean(source.get("sha256_first_64mb"))
        and clean(value.get("state")) == "complete"
    ):
        return value
    return None


def scan_layer(
    *,
    source: Mapping[str, Any],
    target_symbols: set[str],
    cache_path: Path,
) -> dict[str, Any]:
    started = time.monotonic()
    source_path = Path(source["path"])
    observations: dict[str, dict[str, dict[str, Any]]] = {}
    source_rows = 0
    parsed_rows = 0
    malformed_rows = 0
    target_rows = 0
    target_symbols_found: set[str] = set()
    invalid_reasons: Counter[str] = Counter()

    with source_path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            if not line.strip():
                continue
            source_rows += 1
            try:
                row = json.loads(line)
            except Exception:
                malformed_rows += 1
                continue
            if not isinstance(row, dict):
                malformed_rows += 1
                continue
            parsed_rows += 1
            matched = source_symbols(row).intersection(target_symbols)
            if not matched:
                continue
            target_rows += 1
            valid, reasons = raw_quote_validity(row)
            quote_date = as_date(first_scalar(row, DATE_FIELDS))
            date_key = quote_date.isoformat() if quote_date else "__invalid_date__"
            for symbol in matched:
                target_symbols_found.add(symbol)
                symbol_dates = observations.setdefault(symbol, {})
                entry = symbol_dates.setdefault(
                    date_key,
                    {
                        "raw_row_count": 0,
                        "valid_row_count": 0,
                        "invalid_row_count": 0,
                        "invalid_reason_counts": {},
                    },
                )
                entry["raw_row_count"] += 1
                if valid:
                    entry["valid_row_count"] += 1
                else:
                    entry["invalid_row_count"] += 1
                    counts = Counter(entry["invalid_reason_counts"])
                    counts.update(reasons)
                    entry["invalid_reason_counts"] = dict(sorted(counts.items()))
            invalid_reasons.update(reasons)

            if source_rows % 500_000 == 0:
                print(
                    f"[scan:{source['layer_id']}] rows={source_rows:,} "
                    f"target_rows={target_rows:,}",
                    flush=True,
                )

    result = {
        "state": "complete",
        "layer_id": clean(source["layer_id"]),
        "layer_type": clean(source["layer_type"]),
        "source_path": str(source_path),
        "source_bytes": source_path.stat().st_size,
        "sha256_first_64mb": clean(source.get("sha256_first_64mb")),
        "source_rows_scanned": source_rows,
        "parsed_object_rows": parsed_rows,
        "malformed_rows": malformed_rows,
        "target_identity_row_count": target_rows,
        "target_symbol_count": len(target_symbols_found),
        "invalid_reason_counts": dict(sorted(invalid_reasons.items())),
        "observations": observations,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(cache_path, result)
    return result


def _observation_dates(
    layer_results: Sequence[Mapping[str, Any]],
    symbol: str,
) -> tuple[dict[str, set[dt.date]], dict[str, set[dt.date]], Counter[str], int]:
    valid_by_layer: dict[str, set[dt.date]] = defaultdict(set)
    invalid_by_layer: dict[str, set[dt.date]] = defaultdict(set)
    invalid_reasons: Counter[str] = Counter()
    raw_rows = 0
    for layer in layer_results:
        layer_id = clean(layer.get("layer_id"))
        symbol_dates = (layer.get("observations") or {}).get(symbol) or {}
        for date_text, values in symbol_dates.items():
            raw_rows += int(values.get("raw_row_count") or 0)
            date_value = as_date(date_text)
            if date_value is None:
                invalid_reasons.update(
                    values.get("invalid_reason_counts") or {}
                )
                continue
            if int(values.get("valid_row_count") or 0) > 0:
                valid_by_layer[layer_id].add(date_value)
            if int(values.get("invalid_row_count") or 0) > 0:
                invalid_by_layer[layer_id].add(date_value)
                invalid_reasons.update(
                    values.get("invalid_reason_counts") or {}
                )
    return valid_by_layer, invalid_by_layer, invalid_reasons, raw_rows


def classify_leg_source_gap(
    *,
    current_last_date: dt.date,
    target_date: dt.date,
    original_end_date: dt.date,
    extension_end_date: dt.date,
    valid_dates: set[dt.date],
    invalid_dates: set[dt.date],
) -> str:
    if any(target_date <= value <= original_end_date for value in valid_dates):
        return "valid_raw_quote_omitted_original_window"
    if any(original_end_date < value <= extension_end_date for value in valid_dates):
        return "valid_raw_quote_omitted_extension_window"
    if any(current_last_date < value < target_date for value in valid_dates):
        return "raw_valid_rows_continue_but_stop_before_target"
    if any(target_date <= value <= extension_end_date for value in invalid_dates):
        return "raw_rows_present_in_outcome_window_but_quote_invalid"
    if any(current_last_date < value < target_date for value in invalid_dates):
        return "raw_invalid_rows_continue_but_stop_before_target"
    return "source_contract_history_ends_at_valid_cache"


def _common_dates(
    structure_legs: Sequence[Mapping[str, Any]],
    field: str,
    start_field: str,
    end_field: str,
) -> dict[str, set[dt.date]]:
    layer_sets: dict[str, list[set[dt.date]]] = defaultdict(list)
    for leg in structure_legs:
        start = leg[start_field]
        end = leg[end_field]
        dates_by_layer = leg[field]
        all_layers = set(dates_by_layer)
        for layer_id in all_layers:
            layer_sets[layer_id].append(
                {
                    value
                    for value in dates_by_layer[layer_id]
                    if start <= value <= end
                }
            )
    result: dict[str, set[dt.date]] = {}
    leg_count = len(structure_legs)
    for layer_id, sets in layer_sets.items():
        if len(sets) != leg_count:
            continue
        common = set.intersection(*sets) if sets else set()
        if common:
            result[layer_id] = common
    return result


def classify_structure_source_gap(
    structure_legs: Sequence[Mapping[str, Any]],
) -> tuple[str, str, str]:
    original = _common_dates(
        structure_legs,
        "valid_dates_by_layer",
        "target_date",
        "original_end_date",
    )
    if original:
        layer = sorted(original)[0]
        return (
            "raw_common_date_omitted_original_window",
            layer,
            min(original[layer]).isoformat(),
        )
    extension = _common_dates(
        structure_legs,
        "valid_dates_by_layer",
        "extension_start_date",
        "extension_end_date",
    )
    if extension:
        layer = sorted(extension)[0]
        return (
            "raw_common_date_omitted_extension_window",
            layer,
            min(extension[layer]).isoformat(),
        )

    if any(
        leg["leg_source_gap_class"].startswith("valid_raw_quote_omitted")
        or leg["leg_source_gap_class"]
        == "raw_valid_rows_continue_but_stop_before_target"
        for leg in structure_legs
    ):
        return "raw_valid_rows_exist_but_no_package_common_date", "", ""
    if any(
        "quote_invalid" in leg["leg_source_gap_class"]
        or "raw_invalid_rows" in leg["leg_source_gap_class"]
        for leg in structure_legs
    ):
        return "raw_rows_exist_but_are_invalid_or_end_before_target", "", ""
    return "original_sources_lack_contract_rows_in_outcome_window", "", ""


def run_audit(
    *,
    repo_root: Path,
    output_dir: Path,
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    inputs = discover_inputs(repo_root)
    structure_rows = _read_csv(inputs["structure_path"])
    leg_rows_all = _read_csv(inputs["leg_path"])
    if len(structure_rows) != EXPECTED_STRUCTURE_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_STRUCTURE_COUNT} structures, found {len(structure_rows)}."
        )
    if len(leg_rows_all) != EXPECTED_LEG_ROW_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_LEG_ROW_COUNT} leg rows, found {len(leg_rows_all)}."
        )
    if {
        clean(row.get("right_censoring_class"))
        for row in structure_rows
    } != {EXPECTED_CLASS}:
        raise ValueError("Passing structure classification changed.")

    structure_by_id = {
        clean(row["structure_id"]): row
        for row in structure_rows
    }
    target_legs = [
        dict(row)
        for row in leg_rows_all
        if int(float(row.get("contract_history_ended_before_target_flag") or 0))
        == 1
    ]
    if len(target_legs) != EXPECTED_HISTORY_ENDED_LEG_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_HISTORY_ENDED_LEG_COUNT} history-ended legs, "
            f"found {len(target_legs)}."
        )

    target_symbols = {
        normalize_option_symbol(row.get("option_symbol_norm"))
        for row in target_legs
        if normalize_option_symbol(row.get("option_symbol_norm"))
    }
    if not target_symbols:
        raise ValueError("No target option symbols were available.")

    cache_key = _cache_key(inputs)
    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_held_contract_truncation_source_audit_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    layer_results = []
    seen_physical: dict[tuple[int, str], str] = {}
    for source in inputs["layers"]:
        physical = (
            int(source["path"].stat().st_size),
            clean(source.get("sha256_first_64mb")),
        )
        if physical[1] and physical in seen_physical:
            layer_results.append(
                {
                    "state": "duplicate_physical_source_skipped",
                    "layer_id": clean(source["layer_id"]),
                    "layer_type": clean(source["layer_type"]),
                    "source_path": str(source["path"]),
                    "source_bytes": source["path"].stat().st_size,
                    "sha256_first_64mb": clean(source.get("sha256_first_64mb")),
                    "duplicate_of_layer_id": seen_physical[physical],
                    "source_rows_scanned": 0,
                    "target_identity_row_count": 0,
                    "target_symbol_count": 0,
                    "invalid_reason_counts": {},
                    "observations": {},
                    "runtime_seconds": 0.0,
                }
            )
            continue
        seen_physical[physical] = clean(source["layer_id"])

        cache_path = _layer_cache_path(cache_root, clean(source["layer_id"]))
        cached = _load_layer_cache(cache_path, source)
        if cached is not None:
            print(
                f"[scan:{source['layer_id']}] resumed "
                f"rows={int(cached.get('source_rows_scanned') or 0):,}",
                flush=True,
            )
            layer_results.append(cached)
            continue
        print(
            f"[scan:{source['layer_id']}] source={source['path']}",
            flush=True,
        )
        layer_results.append(
            scan_layer(
                source=source,
                target_symbols=target_symbols,
                cache_path=cache_path,
            )
        )

    analyzed_layers = [
        row
        for row in layer_results
        if clean(row.get("state")) == "complete"
    ]

    enriched_legs = []
    for row in target_legs:
        structure_id = clean(row["structure_id"])
        structure = structure_by_id[structure_id]
        symbol = normalize_option_symbol(row.get("option_symbol_norm"))
        current_last = as_date(row.get("last_valid_quote_date"))
        target = as_date(row.get("target_exit_date"))
        original_end = as_date(structure.get("original_end_date"))
        extension_end = as_date(structure.get("extension_end_date"))
        if not all((current_last, target, original_end, extension_end)):
            raise ValueError(
                f"Lifecycle dates are incomplete for structure {structure_id}."
            )

        valid_by_layer, invalid_by_layer, invalid_reasons, raw_rows = (
            _observation_dates(analyzed_layers, symbol)
        )
        valid_all = set().union(*valid_by_layer.values()) if valid_by_layer else set()
        invalid_all = set().union(*invalid_by_layer.values()) if invalid_by_layer else set()
        gap_class = classify_leg_source_gap(
            current_last_date=current_last,
            target_date=target,
            original_end_date=original_end,
            extension_end_date=extension_end,
            valid_dates=valid_all,
            invalid_dates=invalid_all,
        )
        enriched_legs.append(
            {
                **row,
                "original_end_date": original_end.isoformat(),
                "extension_end_date": extension_end.isoformat(),
                "raw_source_row_count_all_dates": raw_rows,
                "raw_valid_date_count_all_layers": len(valid_all),
                "raw_invalid_date_count_all_layers": len(invalid_all),
                "raw_valid_date_count_target_through_original_end": sum(
                    target <= value <= original_end
                    for value in valid_all
                ),
                "raw_valid_date_count_extension_window": sum(
                    original_end < value <= extension_end
                    for value in valid_all
                ),
                "raw_invalid_date_count_target_through_extension": sum(
                    target <= value <= extension_end
                    for value in invalid_all
                ),
                "raw_invalid_reason_counts":
                    json.dumps(dict(sorted(invalid_reasons.items()))),
                "raw_valid_layers":
                    "|".join(sorted(valid_by_layer)),
                "raw_invalid_layers":
                    "|".join(sorted(invalid_by_layer)),
                "leg_source_gap_class": gap_class,
                "_target_date": target,
                "_original_end_date": original_end,
                "_extension_start_date": original_end + dt.timedelta(days=1),
                "_extension_end_date": extension_end,
                "_valid_dates_by_layer": valid_by_layer,
            }
        )

    legs_by_structure: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in enriched_legs:
        legs_by_structure[clean(row["structure_id"])].append(
            {
                "leg_source_gap_class": row["leg_source_gap_class"],
                "target_date": row["_target_date"],
                "original_end_date": row["_original_end_date"],
                "extension_start_date": row["_extension_start_date"],
                "extension_end_date": row["_extension_end_date"],
                "valid_dates_by_layer": row["_valid_dates_by_layer"],
            }
        )

    structure_audit = []
    for structure_id, structure in structure_by_id.items():
        legs = legs_by_structure.get(structure_id) or []
        if not legs:
            raise ValueError(
                f"No history-ended legs remained for {structure_id}."
            )
        source_class, common_layer, common_date = (
            classify_structure_source_gap(legs)
        )
        structure_audit.append(
            {
                **structure,
                "history_ended_leg_count_audited": len(legs),
                "source_gap_class": source_class,
                "raw_common_layer_id": common_layer,
                "raw_common_quote_date": common_date,
                "direct_raw_recovery_feasible":
                    source_class.startswith("raw_common_date_omitted"),
            }
        )

    leg_class_counts = Counter(
        clean(row["leg_source_gap_class"])
        for row in enriched_legs
    )
    structure_class_counts = Counter(
        clean(row["source_gap_class"])
        for row in structure_audit
    )

    strategy_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in structure_audit:
        strategy_groups[
            (clean(row["strategy"]), clean(row["holding_period_days"]))
        ].append(row)
    strategy_rows = []
    for (strategy, holding), rows in strategy_groups.items():
        counts = Counter(clean(row["source_gap_class"]) for row in rows)
        strategy_rows.append(
            {
                "strategy": strategy,
                "holding_period_days": holding,
                "structure_count": len(rows),
                "direct_raw_recovery_feasible_count": sum(
                    bool(row["direct_raw_recovery_feasible"])
                    for row in rows
                ),
                "raw_valid_no_common_date_count":
                    counts.get(
                        "raw_valid_rows_exist_but_no_package_common_date",
                        0,
                    ),
                "raw_invalid_or_early_end_count":
                    counts.get(
                        "raw_rows_exist_but_are_invalid_or_end_before_target",
                        0,
                    ),
                "source_rows_absent_in_outcome_window_count":
                    counts.get(
                        "original_sources_lack_contract_rows_in_outcome_window",
                        0,
                    ),
            }
        )
    strategy_rows.sort(
        key=lambda row: (
            -int(row["structure_count"]),
            clean(row["strategy"]),
            int(row["holding_period_days"]),
        )
    )

    layer_rows = []
    invalid_reason_counts: Counter[str] = Counter()
    for row in layer_results:
        invalid_reason_counts.update(row.get("invalid_reason_counts") or {})
        layer_rows.append(
            {
                key: value
                for key, value in row.items()
                if key != "observations"
            }
        )

    found_symbols = {
        symbol
        for layer in analyzed_layers
        for symbol in (layer.get("observations") or {})
    }
    direct_recovery_count = sum(
        bool(row["direct_raw_recovery_feasible"])
        for row in structure_audit
    )

    checks = {
        "right_censor_summary_exact":
            sha256(inputs["right_summary_path"])
            == EXPECTED_RIGHT_CENSOR_SUMMARY_SHA256,
        "right_censor_source_exact":
            sha256(inputs["right_source_path"])
            == EXPECTED_RIGHT_CENSOR_SOURCE_SHA256,
        "structure_classification_exact":
            sha256(inputs["structure_path"])
            == EXPECTED_STRUCTURE_CLASSIFICATION_SHA256,
        "leg_scope_exact":
            sha256(inputs["leg_path"]) == EXPECTED_LEG_SCOPE_SHA256,
        "continuity_summary_exact":
            sha256(inputs["continuity_summary_path"])
            == EXPECTED_CONTINUITY_SUMMARY_SHA256,
        "layer_scan_exact":
            sha256(inputs["layer_scan_path"]) == EXPECTED_LAYER_SCAN_SHA256,
        "structure_count_exact":
            len(structure_audit) == EXPECTED_STRUCTURE_COUNT,
        "leg_row_count_exact":
            len(leg_rows_all) == EXPECTED_LEG_ROW_COUNT,
        "history_ended_leg_count_exact":
            len(enriched_legs) == EXPECTED_HISTORY_ENDED_LEG_COUNT,
        "structure_ids_unique":
            len({clean(row["structure_id"]) for row in structure_audit})
            == EXPECTED_STRUCTURE_COUNT,
        "target_symbols_found_in_original_sources":
            target_symbols.issubset(found_symbols),
        "structure_classification_exhaustive":
            sum(structure_class_counts.values()) == EXPECTED_STRUCTURE_COUNT,
        "leg_classification_exhaustive":
            sum(leg_class_counts.values()) == EXPECTED_HISTORY_ENDED_LEG_COUNT,
        "source_layers_scanned": len(analyzed_layers) > 0,
        "outcomes_not_recomputed": True,
        "outcome_stream_not_mutated": True,
        "recovery_policy_not_changed": True,
        "portfolio_replay_not_performed": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
        "commit_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    clean_leg_rows = [
        {
            key: value
            for key, value in row.items()
            if not key.startswith("_")
        }
        for row in enriched_legs
    ]
    class_rows = [
        {
            "scope": "structure",
            "source_gap_class": label,
            "row_count": count,
            "row_fraction": count / EXPECTED_STRUCTURE_COUNT,
        }
        for label, count in sorted(
            structure_class_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ] + [
        {
            "scope": "history_ended_leg",
            "source_gap_class": label,
            "row_count": count,
            "row_fraction": count / EXPECTED_HISTORY_ENDED_LEG_COUNT,
        }
        for label, count in sorted(
            leg_class_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]

    paths = {
        "source_layers":
            output_dir
            / "signalforge_held_contract_source_layer_scan_results.csv",
        "leg_audit":
            output_dir
            / "signalforge_held_contract_source_gap_leg_audit.csv",
        "structure_audit":
            output_dir
            / "signalforge_held_contract_source_gap_structure_audit.csv",
        "class_counts":
            output_dir
            / "signalforge_held_contract_source_gap_class_counts.csv",
        "strategy_horizon":
            output_dir
            / "signalforge_held_contract_source_gap_by_strategy_horizon.csv",
        "invalid_reasons":
            output_dir
            / "signalforge_held_contract_raw_invalid_reason_counts.csv",
        "report":
            output_dir
            / "signalforge_held_contract_truncation_source_audit_report.md",
    }
    write_csv(paths["source_layers"], layer_rows)
    write_csv(paths["leg_audit"], clean_leg_rows)
    write_csv(paths["structure_audit"], structure_audit)
    write_csv(paths["class_counts"], class_rows)
    write_csv(paths["strategy_horizon"], strategy_rows)
    write_csv(
        paths["invalid_reasons"],
        [
            {"invalid_reason": reason, "raw_row_occurrence_count": count}
            for reason, count in sorted(invalid_reason_counts.items())
        ],
    )

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_held_contract_truncation_"
        "source_audit_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_held_contract_truncation_source_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "right_censor_summary_path": str(inputs["right_summary_path"]),
            "right_censor_summary_sha256":
                sha256(inputs["right_summary_path"]),
            "right_censor_source_path": str(inputs["right_source_path"]),
            "right_censor_source_sha256":
                sha256(inputs["right_source_path"]),
            "structure_classification_path": str(inputs["structure_path"]),
            "structure_classification_sha256":
                sha256(inputs["structure_path"]),
            "leg_scope_path": str(inputs["leg_path"]),
            "leg_scope_sha256": sha256(inputs["leg_path"]),
            "continuity_summary_path":
                str(inputs["continuity_summary_path"]),
            "continuity_summary_sha256":
                sha256(inputs["continuity_summary_path"]),
            "layer_scan_path": str(inputs["layer_scan_path"]),
            "layer_scan_sha256": sha256(inputs["layer_scan_path"]),
        },
        "metrics": {
            "structure_count": len(structure_audit),
            "source_leg_row_count": len(leg_rows_all),
            "history_ended_leg_count": len(enriched_legs),
            "target_option_symbol_count": len(target_symbols),
            "target_symbols_found_in_original_sources": len(
                target_symbols.intersection(found_symbols)
            ),
            "source_layer_count_configured": len(inputs["layers"]),
            "source_layer_count_scanned": len(analyzed_layers),
            "duplicate_physical_layer_count": sum(
                clean(row.get("state"))
                == "duplicate_physical_source_skipped"
                for row in layer_results
            ),
            "direct_raw_recovery_feasible_structure_count":
                direct_recovery_count,
            "direct_raw_recovery_feasible_fraction":
                direct_recovery_count / EXPECTED_STRUCTURE_COUNT,
            "structure_source_gap_class_counts":
                dict(sorted(structure_class_counts.items())),
            "leg_source_gap_class_counts":
                dict(sorted(leg_class_counts.items())),
            "raw_invalid_reason_counts":
                dict(sorted(invalid_reason_counts.items())),
        },
        "assessment": {
            "question_answered": (
                "Whether the original source files contain usable held-contract "
                "quotes after the current validated contract history ends."
            ),
            "direct_raw_recovery_feasible":
                direct_recovery_count > 0,
            "warehouse_omission_detected":
                direct_recovery_count > 0,
            "external_or_new_source_backfill_required":
                direct_recovery_count < EXPECTED_STRUCTURE_COUNT,
            "construction_rule_defect_detected": False,
            "outcome_backfill_authorized": False,
            "recovery_policy_change_authorized": False,
            "complete_stream_performance_claim_authorized": False,
            "interpretation": (
                "Valid source rows found in the outcome window indicate a "
                "continuity-warehouse omission that can be repaired without "
                "changing lifecycle rules. Invalid-only or absent source rows "
                "mean the historical source itself is insufficient and require "
                "new quote acquisition or a separately authorized backfill."
            ),
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "layer_results_resumable": True,
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "Review direct raw recovery feasibility. If valid source rows were "
            "omitted, build a shadow continuity repair restricted to those "
            "exact rows and rerun outcome parity. For remaining absent or "
            "invalid rows, produce an exact external-backfill request manifest."
            if not blockers
            else "Resolve audit blockers before any data repair."
        ),
        "outcomes_recomputed": False,
        "outcome_stream_mutated": False,
        "recovery_policy_changed": False,
        "portfolio_replay_performed": False,
        "expectancy_trained": False,
        "training_authorized": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    report_lines = [
        "# SignalForge held-contract truncation source audit",
        "",
        f"- Structures audited: {len(structure_audit):,}",
        f"- History-ended legs audited: {len(enriched_legs):,}",
        f"- Unique option symbols: {len(target_symbols):,}",
        f"- Direct raw recovery feasible structures: {direct_recovery_count:,}",
        "",
        "## Structure classifications",
        "",
    ]
    report_lines.extend(
        f"- {label}: {count:,}"
        for label, count in sorted(
            structure_class_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    )
    report_lines.extend(
        [
            "",
            "## Interpretation",
            "",
            (
                "This audit distinguishes data already present in original "
                "source files but omitted from the continuity warehouse from "
                "data that the original source files never retained as valid "
                "held-contract quotes."
            ),
            (
                "No outcome is filled, no lifecycle rule is changed, and no "
                "portfolio or expectancy process is run."
            ),
            "",
        ]
    )
    paths["report"].write_text(
        "\n".join(report_lines),
        encoding="utf-8",
    )

    print("", flush=True)
    print(
        "--- held-contract truncation source audit compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"structure_count: {len(structure_audit):,}", flush=True)
    print(
        f"history_ended_leg_count: {len(enriched_legs):,}",
        flush=True,
    )
    print(
        f"target_option_symbol_count: {len(target_symbols):,}",
        flush=True,
    )
    print(
        "direct_raw_recovery_feasible_structure_count: "
        f"{direct_recovery_count:,}",
        flush=True,
    )
    print(
        "structure_source_gap_class_counts: "
        f"{json.dumps(dict(sorted(structure_class_counts.items())))}",
        flush=True,
    )
    print("outcome_stream_mutated: False", flush=True)
    print("portfolio_replay_performed: False", flush=True)
    print("expectancy_training_authorized: False", flush=True)
    return summary
