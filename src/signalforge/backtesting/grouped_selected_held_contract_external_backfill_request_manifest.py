from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import os
import re
import time
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


SCHEMA_VERSION = (
    "signalforge_grouped_selected_held_contract_external_"
    "backfill_request_manifest.v1_0_1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_held_contract_external_"
    "backfill_request_manifest"
)

EXPECTED_SOURCE_AUDIT_SUMMARY_SHA256 = (
    "54c73a0b56c20888bf67fa4cf11fb399ce6017f324dfdc5ef1fc5c4840daffac"
)
EXPECTED_SOURCE_AUDIT_SOURCE_SHA256 = (
    "02ff4b2f11b9d30ba08e8c21847d7462562b5e34d3d950b9c5e0737f45f39046"
)
EXPECTED_LEG_AUDIT_SHA256 = (
    "78dd48f447af0214100a61ef744893f61a711820471b429eea666cbe03d33ebb"
)
EXPECTED_STRUCTURE_AUDIT_SHA256 = (
    "8071fd694dedd6c2ea812f531543dd25bd40b88e46178221642269b31b781b83"
)
EXPECTED_LAYER_SCAN_RESULTS_SHA256 = (
    "37091fc5d6e10bb6bf25adc1b7c003357b51a5bdcfff57d548f37b6e5e7fa664"
)

EXPECTED_STRUCTURE_COUNT = 1_544
EXPECTED_HISTORY_ENDED_LEG_COUNT = 2_392
EXPECTED_TARGET_OPTION_SYMBOL_COUNT = 2_107
EXPECTED_DIRECT_RAW_RECOVERY_COUNT = 0
EXPECTED_ABSENT_STRUCTURE_COUNT = 1_394
EXPECTED_INVALID_OR_EARLY_STRUCTURE_COUNT = 150

REQUIRED_QUOTE_FIELDS = (
    "option_symbol",
    "quote_date",
    "bid",
    "ask",
)
OPTIONAL_QUOTE_FIELDS = (
    "mid",
    "underlying_symbol",
    "expiration",
    "strike",
    "option_right",
    "open_interest",
    "volume",
    "source_timestamp",
)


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
        writer = csv.DictWriter(
            handle,
            fieldnames=fields,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
        newline="",
    ) as handle:
        return list(csv.DictReader(handle))


def as_int(value: Any) -> int:
    text = clean(value)
    if not text:
        return 0
    return int(float(text))


def as_date(value: Any) -> dt.date:
    text = clean(value)[:10]
    try:
        return dt.date.fromisoformat(text)
    except ValueError as error:
        raise ValueError(f"Invalid required date: {value!r}") from error


def normalize_option_symbol(value: Any) -> str:
    return re.sub(r"\s+", "", clean(value).upper())


def _latest_exact_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_held_contract_truncation_"
        "source_audit_summary.json"
    )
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
        metrics = value.get("metrics") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and sha256(path) == EXPECTED_SOURCE_AUDIT_SUMMARY_SHA256
            and int(metrics.get("structure_count") or 0)
            == EXPECTED_STRUCTURE_COUNT
            and int(metrics.get("history_ended_leg_count") or 0)
            == EXPECTED_HISTORY_ENDED_LEG_COUNT
            and int(metrics.get("target_option_symbol_count") or 0)
            == EXPECTED_TARGET_OPTION_SYMBOL_COUNT
            and int(
                metrics.get(
                    "direct_raw_recovery_feasible_structure_count"
                )
                or 0
            )
            == EXPECTED_DIRECT_RAW_RECOVERY_COUNT
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready exact {filename} satisfied the request-manifest contract."
    )


def _verify(
    path: Path,
    expected_sha256: str,
    label: str,
) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {label}: {path}")
    actual = sha256(path)
    if actual != expected_sha256:
        raise ValueError(
            f"{label} changed.\nExpected: {expected_sha256}\nActual:   {actual}"
        )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_exact_summary(repo_root)
    source_path = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_held_contract_truncation_source_audit.py"
    )
    _verify(
        source_path,
        EXPECTED_SOURCE_AUDIT_SOURCE_SHA256,
        "passing held-contract source-audit module",
    )

    paths = summary.get("paths") or {}
    leg_path = Path(clean(paths.get("leg_audit")))
    structure_path = Path(clean(paths.get("structure_audit")))
    layer_path = Path(clean(paths.get("source_layers")))
    _verify(
        leg_path,
        EXPECTED_LEG_AUDIT_SHA256,
        "passing held-contract leg audit",
    )
    _verify(
        structure_path,
        EXPECTED_STRUCTURE_AUDIT_SHA256,
        "passing held-contract structure audit",
    )
    _verify(
        layer_path,
        EXPECTED_LAYER_SCAN_RESULTS_SHA256,
        "passing source-layer scan results",
    )
    return {
        "source_audit_summary_path": summary_path,
        "source_audit_summary": summary,
        "source_audit_source_path": source_path,
        "leg_audit_path": leg_path,
        "structure_audit_path": structure_path,
        "layer_scan_path": layer_path,
    }


def priority_for_leg(source_gap_class: str) -> tuple[int, str]:
    if source_gap_class == (
        "raw_rows_present_in_outcome_window_but_quote_invalid"
    ):
        return 1, "replace_invalid_outcome_window_quotes"
    if source_gap_class == (
        "raw_invalid_rows_continue_but_stop_before_target"
    ):
        return 2, "replace_invalid_partial_history_and_extend"
    if source_gap_class == (
        "source_contract_history_ends_at_valid_cache"
    ):
        return 3, "acquire_missing_contract_lifecycle_quotes"
    raise ValueError(
        f"Unexpected leg source-gap class: {source_gap_class}"
    )


def merge_intervals(
    intervals: Sequence[tuple[dt.date, dt.date]],
) -> list[tuple[dt.date, dt.date]]:
    ordered = sorted(intervals)
    if not ordered:
        return []
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        previous_start, previous_end = merged[-1]
        if start <= previous_end + dt.timedelta(days=1):
            merged[-1] = (
                previous_start,
                max(previous_end, end),
            )
        else:
            merged.append((start, end))
    return merged


def parse_occ_symbol(
    option_symbol: str,
) -> dict[str, Any]:
    match = re.fullmatch(
        r"([A-Z0-9._-]+?)(\d{6})([CP])(\d{8})",
        option_symbol,
    )
    if not match:
        return {
            "contract_root": "",
            "expiration": "",
            "option_right": "",
            "strike": "",
            "occ_parse_state": "unparsed",
        }
    root, yymmdd, right, strike_raw = match.groups()
    try:
        expiration = dt.datetime.strptime(
            yymmdd,
            "%y%m%d",
        ).date()
    except ValueError:
        expiration = None
    return {
        "contract_root": root,
        "expiration":
            expiration.isoformat() if expiration is not None else "",
        "option_right": "call" if right == "C" else "put",
        "strike": int(strike_raw) / 1000.0,
        "occ_parse_state":
            "parsed" if expiration is not None else "invalid_expiration",
    }



def format_optional_window(
    start: dt.date,
    end: dt.date,
) -> tuple[bool, int, str]:
    if end < start:
        return False, 0, ""
    days = (end - start).days + 1
    return True, days, f"{start.isoformat()}..{end.isoformat()}"


def run_manifest(
    *,
    repo_root: Path,
    output_dir: Path,
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    inputs = discover_inputs(repo_root)
    leg_rows = _read_csv(inputs["leg_audit_path"])
    structure_rows = _read_csv(inputs["structure_audit_path"])
    layer_rows = _read_csv(inputs["layer_scan_path"])

    if len(leg_rows) != EXPECTED_HISTORY_ENDED_LEG_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_HISTORY_ENDED_LEG_COUNT} leg rows, "
            f"found {len(leg_rows)}."
        )
    if len(structure_rows) != EXPECTED_STRUCTURE_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_STRUCTURE_COUNT} structure rows, "
            f"found {len(structure_rows)}."
        )

    structure_by_id = {
        clean(row["structure_id"]): row
        for row in structure_rows
    }
    if len(structure_by_id) != EXPECTED_STRUCTURE_COUNT:
        raise ValueError("Structure IDs are not unique.")

    leg_requests = []
    symbol_windows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    invalid_review_rows = []
    priority_counts: Counter[str] = Counter()
    source_gap_counts: Counter[str] = Counter()

    for row in leg_rows:
        structure_id = clean(row["structure_id"])
        structure = structure_by_id.get(structure_id)
        if structure is None:
            raise ValueError(
                f"Leg references unknown structure: {structure_id}"
            )

        symbol = normalize_option_symbol(
            row.get("option_symbol_norm")
        )
        if not symbol:
            raise ValueError(
                f"Missing option symbol for structure {structure_id}."
            )
        last_valid = as_date(row["last_valid_quote_date"])
        target = as_date(row["target_exit_date"])
        original_end = as_date(row["original_end_date"])
        extension_end = as_date(row["extension_end_date"])
        request_start = last_valid + dt.timedelta(days=1)
        if not (
            request_start <= target
            <= original_end
            <= extension_end
        ):
            raise ValueError(
                "Invalid request-window order for "
                f"{structure_id} leg {row.get('leg_index')}."
            )

        source_gap_class = clean(row["leg_source_gap_class"])
        priority, request_reason = priority_for_leg(
            source_gap_class
        )
        priority_label = f"P{priority}_{request_reason}"
        parsed = parse_occ_symbol(symbol)
        request_id = hashlib.sha256(
            (
                f"{structure_id}|{clean(row.get('leg_index'))}|"
                f"{symbol}|{request_start}|{extension_end}"
            ).encode("utf-8")
        ).hexdigest()[:24]

        request = {
            "request_id": request_id,
            "request_priority": priority,
            "request_priority_label": priority_label,
            "request_reason": request_reason,
            "structure_id": structure_id,
            "leg_index": as_int(row.get("leg_index")),
            "underlying_symbol": clean(row.get("symbol")).upper(),
            "strategy": clean(row.get("strategy")),
            "holding_period_days": as_int(
                row.get("holding_period_days")
            ),
            "option_symbol": symbol,
            **parsed,
            "decision_date": clean(row.get("decision_date"))[:10],
            "last_valid_quote_date": last_valid.isoformat(),
            "target_exit_date": target.isoformat(),
            "original_window_end_date": original_end.isoformat(),
            "extension_window_end_date": extension_end.isoformat(),
            "request_start_date": request_start.isoformat(),
            "request_end_date": extension_end.isoformat(),
            "calendar_days_requested":
                (extension_end - request_start).days + 1,
            "source_gap_class": source_gap_class,
            "raw_invalid_reason_counts":
                clean(row.get("raw_invalid_reason_counts")),
            "required_quote_fields":
                "|".join(REQUIRED_QUOTE_FIELDS),
            "optional_quote_fields":
                "|".join(OPTIONAL_QUOTE_FIELDS),
            "minimum_acceptable_quote_contract": (
                "same exact option_symbol; quote_date inside request "
                "window; numeric bid>=0; numeric ask>=bid; mid supplied "
                "or derivable as (bid+ask)/2"
            ),
            "outcome_use_restriction": (
                "data acquisition request only; no outcome fill until "
                "separate ingestion, continuity, exact-date parity, "
                "economic validation, and shadow-merge authorization pass"
            ),
        }
        leg_requests.append(request)
        symbol_windows[symbol].append(request)
        priority_counts[priority_label] += 1
        source_gap_counts[source_gap_class] += 1

        if source_gap_class != (
            "source_contract_history_ends_at_valid_cache"
        ):
            invalid_review_rows.append(
                {
                    **request,
                    "raw_source_row_count_all_dates":
                        as_int(
                            row.get(
                                "raw_source_row_count_all_dates"
                            )
                        ),
                    "raw_invalid_date_count_all_layers":
                        as_int(
                            row.get(
                                "raw_invalid_date_count_all_layers"
                            )
                        ),
                    "raw_invalid_date_count_target_through_extension":
                        as_int(
                            row.get(
                                "raw_invalid_date_count_target_through_extension"
                            )
                        ),
                    "raw_invalid_layers":
                        clean(row.get("raw_invalid_layers")),
                }
            )

    unique_symbols = set(symbol_windows)
    if len(unique_symbols) != EXPECTED_TARGET_OPTION_SYMBOL_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_TARGET_OPTION_SYMBOL_COUNT} unique "
            f"symbols, found {len(unique_symbols)}."
        )

    contract_window_rows = []
    window_index = 0
    repeated_symbol_count = 0
    for symbol in sorted(symbol_windows):
        requests = symbol_windows[symbol]
        if len(requests) > 1:
            repeated_symbol_count += 1
        intervals = [
            (
                as_date(row["request_start_date"]),
                as_date(row["request_end_date"]),
            )
            for row in requests
        ]
        merged = merge_intervals(intervals)
        parsed = parse_occ_symbol(symbol)
        symbol_structure_ids = {
            clean(row["structure_id"])
            for row in requests
        }
        priorities = sorted(
            {
                int(row["request_priority"])
                for row in requests
            }
        )
        reasons = sorted(
            {
                clean(row["request_reason"])
                for row in requests
            }
        )
        source_classes = sorted(
            {
                clean(row["source_gap_class"])
                for row in requests
            }
        )
        for start, end in merged:
            window_index += 1
            covered = [
                row
                for row in requests
                if (
                    as_date(row["request_start_date"]) <= end
                    and as_date(row["request_end_date"]) >= start
                )
            ]
            contract_window_rows.append(
                {
                    "contract_window_id":
                        f"HCEXT-{window_index:06d}",
                    "request_priority": min(priorities),
                    "option_symbol": symbol,
                    **parsed,
                    "underlying_symbols":
                        "|".join(
                            sorted(
                                {
                                    clean(
                                        row[
                                            "underlying_symbol"
                                        ]
                                    )
                                    for row in covered
                                }
                            )
                        ),
                    "request_start_date": start.isoformat(),
                    "request_end_date": end.isoformat(),
                    "calendar_days_requested":
                        (end - start).days + 1,
                    "structure_count": len(
                        {
                            clean(row["structure_id"])
                            for row in covered
                        }
                    ),
                    "leg_request_count": len(covered),
                    "all_structure_count_for_contract":
                        len(symbol_structure_ids),
                    "request_reasons": "|".join(reasons),
                    "source_gap_classes":
                        "|".join(source_classes),
                    "required_quote_fields":
                        "|".join(REQUIRED_QUOTE_FIELDS),
                    "minimum_acceptable_quote_contract": (
                        "same exact option_symbol; quote_date inside "
                        "window; numeric bid>=0; numeric ask>=bid; mid "
                        "supplied or derivable"
                    ),
                }
            )

    structure_requests = []
    leg_requests_by_structure: dict[
        str,
        list[dict[str, Any]],
    ] = defaultdict(list)
    for row in leg_requests:
        leg_requests_by_structure[
            clean(row["structure_id"])
        ].append(row)

    for structure_id in sorted(structure_by_id):
        structure = structure_by_id[structure_id]
        requests = sorted(
            leg_requests_by_structure[structure_id],
            key=lambda row: int(row["leg_index"]),
        )
        extension_start = (
            as_date(structure["original_end_date"])
            + dt.timedelta(days=1)
        )
        extension_end = as_date(
            structure["extension_end_date"]
        )
        (
            extension_window_available,
            extension_window_days,
            acceptable_extension_window,
        ) = format_optional_window(
            extension_start,
            extension_end,
        )
        structure_requests.append(
            {
                "structure_id": structure_id,
                "source_strategy_candidate_id":
                    clean(
                        structure.get(
                            "source_strategy_candidate_id"
                        )
                    ),
                "decision_date":
                    clean(structure.get("decision_date"))[:10],
                "underlying_symbol":
                    clean(structure.get("symbol")).upper(),
                "strategy": clean(structure.get("strategy")),
                "holding_period_days":
                    as_int(
                        structure.get("holding_period_days")
                    ),
                "target_exit_date":
                    clean(
                        structure.get("target_exit_date")
                    )[:10],
                "original_window_end_date":
                    clean(
                        structure.get("original_end_date")
                    )[:10],
                "extension_window_end_date":
                    clean(
                        structure.get("extension_end_date")
                    )[:10],
                "selected_leg_count":
                    as_int(
                        structure.get("selected_leg_count")
                    ),
                "history_ended_leg_count":
                    len(requests),
                "option_symbols_requested":
                    "|".join(
                        row["option_symbol"]
                        for row in requests
                    ),
                "request_ids":
                    "|".join(
                        row["request_id"]
                        for row in requests
                    ),
                "highest_priority":
                    min(
                        int(row["request_priority"])
                        for row in requests
                    ),
                "structure_source_gap_class":
                    clean(
                        structure.get("source_gap_class")
                    ),
                "same_layer_common_date_required": True,
                "acceptable_primary_outcome_window": (
                    f"{clean(structure.get('target_exit_date'))[:10]}"
                    f".."
                    f"{clean(structure.get('original_end_date'))[:10]}"
                ),
                "extension_window_available":
                    extension_window_available,
                "extension_window_days":
                    extension_window_days,
                "acceptable_extension_window":
                    acceptable_extension_window,
                "direct_raw_recovery_previously_feasible":
                    clean(
                        structure.get(
                            "direct_raw_recovery_feasible"
                        )
                    ).lower()
                    == "true",
                "outcome_fill_authorized": False,
            }
        )

    strategy_groups: dict[
        tuple[str, int],
        list[dict[str, Any]],
    ] = defaultdict(list)
    for row in structure_requests:
        strategy_groups[
            (
                clean(row["strategy"]),
                int(row["holding_period_days"]),
            )
        ].append(row)

    strategy_rows = []
    for (strategy, holding), rows in strategy_groups.items():
        related_requests = [
            request
            for row in rows
            for request in leg_requests_by_structure[
                clean(row["structure_id"])
            ]
        ]
        strategy_rows.append(
            {
                "strategy": strategy,
                "holding_period_days": holding,
                "structure_count": len(rows),
                "history_ended_leg_request_count":
                    len(related_requests),
                "unique_option_symbol_count":
                    len(
                        {
                            request["option_symbol"]
                            for request in related_requests
                        }
                    ),
                "priority_1_invalid_replacement_leg_count":
                    sum(
                        int(request["request_priority"]) == 1
                        for request in related_requests
                    ),
                "priority_2_partial_extension_leg_count":
                    sum(
                        int(request["request_priority"]) == 2
                        for request in related_requests
                    ),
                "priority_3_missing_lifecycle_leg_count":
                    sum(
                        int(request["request_priority"]) == 3
                        for request in related_requests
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

    layer_inventory_rows = []
    for row in layer_rows:
        layer_inventory_rows.append(
            {
                "layer_id": clean(row.get("layer_id")),
                "layer_type": clean(row.get("layer_type")),
                "state": clean(row.get("state")),
                "source_path": clean(row.get("source_path")),
                "source_rows_scanned":
                    as_int(row.get("source_rows_scanned")),
                "target_identity_row_count":
                    as_int(row.get("target_identity_row_count")),
                "target_symbol_count":
                    as_int(row.get("target_symbol_count")),
                "invalid_reason_counts":
                    clean(row.get("invalid_reason_counts")),
                "role_in_backfill_request": (
                    "searched_and_insufficient; do not reuse as "
                    "new-source evidence"
                ),
            }
        )

    total_calendar_days = sum(
        int(row["calendar_days_requested"])
        for row in contract_window_rows
    )
    min_request_date = min(
        as_date(row["request_start_date"])
        for row in contract_window_rows
    )
    max_request_date = max(
        as_date(row["request_end_date"])
        for row in contract_window_rows
    )

    structure_class_counts = Counter(
        clean(row["structure_source_gap_class"])
        for row in structure_requests
    )
    checks = {
        "source_audit_summary_exact":
            sha256(inputs["source_audit_summary_path"])
            == EXPECTED_SOURCE_AUDIT_SUMMARY_SHA256,
        "source_audit_source_exact":
            sha256(inputs["source_audit_source_path"])
            == EXPECTED_SOURCE_AUDIT_SOURCE_SHA256,
        "leg_audit_exact":
            sha256(inputs["leg_audit_path"])
            == EXPECTED_LEG_AUDIT_SHA256,
        "structure_audit_exact":
            sha256(inputs["structure_audit_path"])
            == EXPECTED_STRUCTURE_AUDIT_SHA256,
        "layer_scan_results_exact":
            sha256(inputs["layer_scan_path"])
            == EXPECTED_LAYER_SCAN_RESULTS_SHA256,
        "structure_count_exact":
            len(structure_requests)
            == EXPECTED_STRUCTURE_COUNT,
        "leg_request_count_exact":
            len(leg_requests)
            == EXPECTED_HISTORY_ENDED_LEG_COUNT,
        "target_option_symbol_count_exact":
            len(unique_symbols)
            == EXPECTED_TARGET_OPTION_SYMBOL_COUNT,
        "structure_ids_unique":
            len(
                {
                    clean(row["structure_id"])
                    for row in structure_requests
                }
            )
            == EXPECTED_STRUCTURE_COUNT,
        "request_ids_unique":
            len(
                {
                    clean(row["request_id"])
                    for row in leg_requests
                }
            )
            == EXPECTED_HISTORY_ENDED_LEG_COUNT,
        "all_request_windows_ordered":
            all(
                as_date(row["request_start_date"])
                <= as_date(row["target_exit_date"])
                <= as_date(row["original_window_end_date"])
                <= as_date(row["extension_window_end_date"])
                for row in leg_requests
            ),
        "all_contract_windows_ordered":
            all(
                as_date(row["request_start_date"])
                <= as_date(row["request_end_date"])
                for row in contract_window_rows
            ),
        "all_extension_windows_valid_or_empty":
            all(
                (
                    bool(row["extension_window_available"])
                    and int(row["extension_window_days"]) > 0
                    and clean(row["acceptable_extension_window"])
                )
                or (
                    not bool(row["extension_window_available"])
                    and int(row["extension_window_days"]) == 0
                    and not clean(row["acceptable_extension_window"])
                )
                for row in structure_requests
            ),
        "no_reversed_extension_window_strings":
            all(
                not clean(row["acceptable_extension_window"])
                or (
                    as_date(
                        clean(
                            row["acceptable_extension_window"]
                        ).split("..", 1)[0]
                    )
                    <= as_date(
                        clean(
                            row["acceptable_extension_window"]
                        ).split("..", 1)[1]
                    )
                )
                for row in structure_requests
            ),
        "absent_structure_count_exact":
            structure_class_counts[
                "original_sources_lack_contract_rows_in_outcome_window"
            ]
            == EXPECTED_ABSENT_STRUCTURE_COUNT,
        "invalid_or_early_structure_count_exact":
            structure_class_counts[
                "raw_rows_exist_but_are_invalid_or_end_before_target"
            ]
            == EXPECTED_INVALID_OR_EARLY_STRUCTURE_COUNT,
        "direct_raw_recovery_count_zero":
            sum(
                bool(
                    row[
                        "direct_raw_recovery_previously_feasible"
                    ]
                )
                for row in structure_requests
            )
            == EXPECTED_DIRECT_RAW_RECOVERY_COUNT,
        "required_quote_fields_prescribed":
            REQUIRED_QUOTE_FIELDS
            == (
                "option_symbol",
                "quote_date",
                "bid",
                "ask",
            ),
        "outcome_fill_not_authorized": True,
        "data_acquisition_not_performed": True,
        "outcomes_not_recomputed": True,
        "outcome_stream_not_mutated": True,
        "recovery_policy_not_changed": True,
        "portfolio_replay_not_performed": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
        "commit_not_performed": True,
    }
    blockers = [
        name
        for name, passed in checks.items()
        if not passed
    ]

    paths = {
        "leg_requests":
            output_dir
            / "signalforge_held_contract_external_backfill_leg_requests.csv",
        "contract_windows":
            output_dir
            / "signalforge_held_contract_external_backfill_contract_windows.csv",
        "structure_requests":
            output_dir
            / "signalforge_held_contract_external_backfill_structure_requests.csv",
        "invalid_row_review":
            output_dir
            / "signalforge_held_contract_external_backfill_invalid_row_review.csv",
        "strategy_horizon":
            output_dir
            / "signalforge_held_contract_external_backfill_by_strategy_horizon.csv",
        "searched_source_inventory":
            output_dir
            / "signalforge_held_contract_searched_source_inventory.csv",
        "provider_contract":
            output_dir
            / "signalforge_held_contract_external_backfill_provider_contract.json",
        "report":
            output_dir
            / "signalforge_held_contract_external_backfill_request_report.md",
    }
    write_csv(paths["leg_requests"], leg_requests)
    write_csv(paths["contract_windows"], contract_window_rows)
    write_csv(paths["structure_requests"], structure_requests)
    write_csv(paths["invalid_row_review"], invalid_review_rows)
    write_csv(paths["strategy_horizon"], strategy_rows)
    write_csv(
        paths["searched_source_inventory"],
        layer_inventory_rows,
    )

    provider_contract = {
        "artifact_type":
            "signalforge_held_contract_external_backfill_provider_contract",
        "request_scope": {
            "structure_count": EXPECTED_STRUCTURE_COUNT,
            "leg_request_count": EXPECTED_HISTORY_ENDED_LEG_COUNT,
            "unique_option_symbol_count":
                EXPECTED_TARGET_OPTION_SYMBOL_COUNT,
            "contract_window_count":
                len(contract_window_rows),
            "minimum_request_date":
                min_request_date.isoformat(),
            "maximum_request_date":
                max_request_date.isoformat(),
        },
        "required_fields": list(REQUIRED_QUOTE_FIELDS),
        "optional_fields": list(OPTIONAL_QUOTE_FIELDS),
        "identity_contract": {
            "option_symbol": (
                "Exact OCC-style option contract identity matching "
                "the request manifest; substitutions are prohibited."
            ),
            "underlying_symbol": (
                "May be supplied for reconciliation but cannot replace "
                "exact option-symbol identity."
            ),
        },
        "quote_validity_contract": {
            "quote_date": (
                "Valid ISO calendar date inside the requested window."
            ),
            "bid": "Finite numeric value greater than or equal to zero.",
            "ask": (
                "Finite numeric value greater than or equal to bid."
            ),
            "mid": (
                "Finite numeric value or derivable as (bid + ask) / 2."
            ),
        },
        "delivery_contract": {
            "format": "CSV, JSONL, or Parquet with stable field names",
            "duplicate_policy": (
                "Multiple rows per contract/date are allowed only with "
                "source timestamps and deterministic latest-valid-row "
                "selection metadata."
            ),
            "timezone": (
                "Quote date must represent the US options trading date."
            ),
            "provenance_required": [
                "provider",
                "source_dataset",
                "retrieval_timestamp_utc",
                "license_or_usage_scope",
            ],
        },
        "prohibited_transformations": [
            "contract substitution",
            "underlying-price proxy",
            "synthetic option pricing",
            "assigned zero bid or zero pnl for absent quotes",
            "interpolation across missing contract dates",
            "post-outcome strategy or holding-period changes",
        ],
        "ingestion_authorized": False,
        "outcome_fill_authorized": False,
        "canonical_mutation_authorized": False,
    }
    write_json(paths["provider_contract"], provider_contract)

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_held_contract_external_"
        "backfill_request_manifest_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_held_contract_external_backfill_"
            "request_manifest_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "source_audit_summary_path":
                str(inputs["source_audit_summary_path"]),
            "source_audit_summary_sha256":
                sha256(inputs["source_audit_summary_path"]),
            "source_audit_source_path":
                str(inputs["source_audit_source_path"]),
            "source_audit_source_sha256":
                sha256(inputs["source_audit_source_path"]),
            "leg_audit_path": str(inputs["leg_audit_path"]),
            "leg_audit_sha256":
                sha256(inputs["leg_audit_path"]),
            "structure_audit_path":
                str(inputs["structure_audit_path"]),
            "structure_audit_sha256":
                sha256(inputs["structure_audit_path"]),
            "layer_scan_path":
                str(inputs["layer_scan_path"]),
            "layer_scan_sha256":
                sha256(inputs["layer_scan_path"]),
        },
        "metrics": {
            "structure_count": len(structure_requests),
            "leg_request_count": len(leg_requests),
            "unique_option_symbol_count": len(unique_symbols),
            "contract_window_count":
                len(contract_window_rows),
            "repeated_option_symbol_count":
                repeated_symbol_count,
            "invalid_or_partial_leg_review_count":
                len(invalid_review_rows),
            "structure_extension_window_available_count":
                sum(
                    bool(row["extension_window_available"])
                    for row in structure_requests
                ),
            "structure_extension_window_unavailable_count":
                sum(
                    not bool(row["extension_window_available"])
                    for row in structure_requests
                ),
            "total_consolidated_calendar_days_requested":
                total_calendar_days,
            "minimum_request_date":
                min_request_date,
            "maximum_request_date":
                max_request_date,
            "priority_leg_request_counts":
                dict(sorted(priority_counts.items())),
            "leg_source_gap_class_counts":
                dict(sorted(source_gap_counts.items())),
            "structure_source_gap_class_counts":
                dict(sorted(structure_class_counts.items())),
        },
        "assessment": {
            "external_backfill_request_manifest_ready":
                not blockers,
            "data_acquisition_required": True,
            "existing_searched_sources_sufficient": False,
            "direct_raw_recovery_feasible": False,
            "provider_neutral_contract_created": True,
            "ingestion_authorized": False,
            "outcome_fill_authorized": False,
            "recovery_policy_change_authorized": False,
            "complete_stream_performance_claim_authorized":
                False,
            "interpretation": (
                "The current historical sources do not contain valid "
                "same-contract outcome-window quotes for these selected "
                "structures. This manifest defines the exact contracts, "
                "dates, quote fields, validity rules, and provenance "
                "required from an external or newly acquired source. "
                "Receipt of data alone does not authorize outcome filling."
            ),
        },
        "paths": {
            **{
                name: str(path)
                for name, path in paths.items()
            },
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "Use the provider-neutral contract-window manifest to acquire "
            "exact held-contract quotes. After delivery, run a separate "
            "fail-closed ingestion and identity audit, then continuity and "
            "outcome-parity preflights before any shadow merge."
            if not blockers
            else "Resolve request-manifest blockers before acquiring data."
        ),
        "data_acquisition_performed": False,
        "ingestion_performed": False,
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
        "# SignalForge held-contract external backfill request",
        "",
        f"- Structures requiring data: {len(structure_requests):,}",
        f"- History-ended leg requests: {len(leg_requests):,}",
        f"- Unique option contracts: {len(unique_symbols):,}",
        f"- Consolidated contract windows: {len(contract_window_rows):,}",
        (
            f"- Requested date range: {min_request_date} through "
            f"{max_request_date}"
        ),
        (
            f"- Consolidated calendar-days requested: "
            f"{total_calendar_days:,}"
        ),
        "",
        "## Priority",
        "",
    ]
    report_lines.extend(
        f"- {label}: {count:,} leg requests"
        for label, count in sorted(priority_counts.items())
    )
    report_lines.extend(
        [
            "",
            "## Boundary",
            "",
            (
                "This package creates a provider-neutral request manifest. "
                "It does not download, ingest, validate, or use new data."
            ),
            (
                "No outcome is filled and no lifecycle, recovery, portfolio, "
                "expectancy, canonical, promotion, or commit state changes."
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
        "--- held-contract external backfill request compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"structure_count: {len(structure_requests):,}",
        flush=True,
    )
    print(
        f"leg_request_count: {len(leg_requests):,}",
        flush=True,
    )
    print(
        f"unique_option_symbol_count: {len(unique_symbols):,}",
        flush=True,
    )
    print(
        f"contract_window_count: {len(contract_window_rows):,}",
        flush=True,
    )
    print(
        f"request_date_range: {min_request_date} through "
        f"{max_request_date}",
        flush=True,
    )
    print(
        "external_backfill_request_manifest_ready: "
        f"{not blockers}",
        flush=True,
    )
    print("data_acquisition_performed: False", flush=True)
    print("ingestion_authorized: False", flush=True)
    print("outcome_fill_authorized: False", flush=True)
    return summary
