from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from signalforge.engines.behavior.market_price_behavior import (
    build_signalforge_asset_behavior_from_market_price_history,
)


SCHEMA_VERSION = "signalforge_daily_asset_behavior_refresh.v1"
DEFAULT_MARKET_PRICE_CANONICAL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_raw/market_price/"
    "signalforge_qc_replay_market_price_behavior_input.json"
)
DEFAULT_ASSET_BEHAVIOR_CANONICAL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_support/asset_behavior/"
    "signalforge_historical_asset_behavior_rows.jsonl"
)
DEFAULT_OUTPUT_ROOT = Path("artifacts/signalforge_daily_refresh/asset_behavior")

_PRICE_ROW_KEYS = (
    "normalized_payloads",
    "market_price_history",
    "price_rows",
    "rows",
    "payload",
)
_DATE_FIELDS = (
    "as_of_date",
    "source_price_date",
    "date",
    "timestamp",
    "datetime",
)
_SYMBOL_FIELDS = (
    "symbol",
    "ticker",
    "underlying",
    "underlying_symbol",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        path.name + f".tmp.{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
    )
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")
    return value


def _extract_price_rows(source: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    if isinstance(source.get("import_result"), Mapping):
        source = source["import_result"]

    for key in _PRICE_ROW_KEYS:
        if key not in source:
            continue
        value = source.get(key)
        if isinstance(value, Mapping):
            return [value]
        if isinstance(value, Sequence) and not isinstance(
            value,
            (str, bytes, bytearray),
        ):
            return [item for item in value if isinstance(item, Mapping)]
    return []


def _row_date(row: Mapping[str, Any]) -> str | None:
    for field in _DATE_FIELDS:
        value = row.get(field)
        if value not in (None, ""):
            return str(value)[:10]
    return None


def _row_symbol(row: Mapping[str, Any]) -> str | None:
    for field in _SYMBOL_FIELDS:
        value = row.get(field)
        if value not in (None, ""):
            text = str(value).strip().upper()
            return text or None
    return None


def _read_jsonl_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            text = line.strip()
            if not text:
                continue
            try:
                value = json.loads(text)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"Invalid JSONL at {path}:{line_number}"
                ) from error
            if not isinstance(value, dict):
                raise RuntimeError(
                    f"Expected JSON object at {path}:{line_number}"
                )
            rows.append(value)
    return rows


def _normalize_behavior_row(
    row: Mapping[str, Any],
    *,
    decision_date: str,
) -> dict[str, Any]:
    normalized = dict(row)
    normalized["date"] = decision_date
    normalized["as_of_date"] = decision_date
    normalized["source_price_date"] = decision_date
    normalized["asset_behavior_state"] = (
        normalized.get("asset_behavior_state")
        or normalized.get("behavior_state")
        or normalized.get("state")
    )
    normalized["source_state"] = "derived_from_canonical_market_price_history"
    return normalized


def _append_rows_atomically(
    *,
    canonical_path: Path,
    rows: Sequence[Mapping[str, Any]],
    backup_path: Path,
) -> dict[str, Any]:
    pre_size = canonical_path.stat().st_size
    pre_sha = _sha256_path(canonical_path)

    backup_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(canonical_path, backup_path)

    encoded_rows = "".join(
        json.dumps(
            dict(row),
            separators=(",", ":"),
            sort_keys=True,
            default=str,
        )
        + "\n"
        for row in rows
    ).encode("utf-8")

    temporary = canonical_path.with_name(
        canonical_path.name
        + f".tmp.{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
    )

    with canonical_path.open("rb") as source, temporary.open("wb") as target:
        shutil.copyfileobj(source, target, length=1024 * 1024)
        if pre_size:
            source.seek(-1, os.SEEK_END)
            if source.read(1) != b"\n":
                target.write(b"\n")
        target.write(encoded_rows)
        target.flush()
        os.fsync(target.fileno())

    temporary.replace(canonical_path)

    return {
        "promotion_action": "atomic_append",
        "pre_row_file_size_bytes": pre_size,
        "pre_sha256": pre_sha,
        "post_row_file_size_bytes": canonical_path.stat().st_size,
        "post_sha256": _sha256_path(canonical_path),
        "backup_path": str(backup_path),
        "appended_row_count": len(rows),
    }


def refresh_asset_behavior_for_date(
    *,
    decision_date: date,
    market_price_path: Path = DEFAULT_MARKET_PRICE_CANONICAL,
    asset_behavior_path: Path = DEFAULT_ASSET_BEHAVIOR_CANONICAL,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    builder: Callable[..., dict[str, Any]] = (
        build_signalforge_asset_behavior_from_market_price_history
    ),
) -> dict[str, Any]:
    decision_text = decision_date.isoformat()
    run_dir = output_root / decision_date.strftime("%Y%m%d")
    report_path = run_dir / "signalforge_daily_asset_behavior_refresh.json"

    blockers: list[str] = []
    warnings: list[str] = []

    if not market_price_path.is_file():
        blockers.append("market_price_canonical_missing")
    if not asset_behavior_path.is_file():
        blockers.append("asset_behavior_canonical_missing")

    if blockers:
        result = {
            "artifact_type": "signalforge_daily_asset_behavior_refresh",
            "schema_version": SCHEMA_VERSION,
            "state": "asset_behavior_refresh_blocked",
            "is_ready": False,
            "decision_date": decision_text,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": len(warnings),
            "warnings": warnings,
            "market_price_path": str(market_price_path),
            "asset_behavior_path": str(asset_behavior_path),
            "report_path": str(report_path),
        }
        _write_json_atomic(report_path, result)
        return result

    source = _read_json(market_price_path)
    price_rows = _extract_price_rows(source)
    expected_symbols = {
        symbol
        for row in price_rows
        if _row_date(row) == decision_text
        if (symbol := _row_symbol(row))
    }

    if not expected_symbols:
        blockers.append("no_exact_date_market_price_symbols")

    existing_rows = _read_jsonl_rows(asset_behavior_path)
    existing_target_rows = [
        row for row in existing_rows if _row_date(row) == decision_text
    ]
    existing_symbols = {
        symbol
        for row in existing_target_rows
        if (symbol := _row_symbol(row))
    }
    duplicate_existing_count = len(existing_target_rows) - len(existing_symbols)

    if duplicate_existing_count:
        blockers.append("duplicate_existing_asset_behavior_symbol_date_keys")

    if existing_target_rows:
        missing_existing = sorted(expected_symbols - existing_symbols)
        unexpected_existing = sorted(existing_symbols - expected_symbols)
        if not missing_existing and not unexpected_existing and not blockers:
            result = {
                "artifact_type": "signalforge_daily_asset_behavior_refresh",
                "schema_version": SCHEMA_VERSION,
                "state": "asset_behavior_already_applied_ready",
                "is_ready": True,
                "decision_date": decision_text,
                "expected_symbol_count": len(expected_symbols),
                "asset_behavior_symbol_count": len(existing_symbols),
                "appended_row_count": 0,
                "blocker_count": 0,
                "blockers": [],
                "warning_count": 0,
                "warnings": [],
                "market_price_path": str(market_price_path),
                "asset_behavior_path": str(asset_behavior_path),
                "canonical_sha256": _sha256_path(asset_behavior_path),
                "report_path": str(report_path),
            }
            _write_json_atomic(report_path, result)
            return result

        blockers.append("partial_existing_asset_behavior_date_collision")
        warnings.extend(
            [
                f"missing_existing_symbols:{len(missing_existing)}",
                f"unexpected_existing_symbols:{len(unexpected_existing)}",
            ]
        )

    if blockers:
        result = {
            "artifact_type": "signalforge_daily_asset_behavior_refresh",
            "schema_version": SCHEMA_VERSION,
            "state": "asset_behavior_refresh_blocked",
            "is_ready": False,
            "decision_date": decision_text,
            "expected_symbol_count": len(expected_symbols),
            "existing_symbol_count": len(existing_symbols),
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": len(warnings),
            "warnings": warnings,
            "market_price_path": str(market_price_path),
            "asset_behavior_path": str(asset_behavior_path),
            "report_path": str(report_path),
        }
        _write_json_atomic(report_path, result)
        return result

    built = builder(source, symbols=sorted(expected_symbols))
    raw_behavior_rows = built.get("asset_behaviors")
    if not isinstance(raw_behavior_rows, Sequence) or isinstance(
        raw_behavior_rows,
        (str, bytes, bytearray),
    ):
        raw_behavior_rows = []

    normalized_rows = [
        _normalize_behavior_row(row, decision_date=decision_text)
        for row in raw_behavior_rows
        if isinstance(row, Mapping)
    ]
    generated_symbols = {
        symbol
        for row in normalized_rows
        if (symbol := _row_symbol(row))
    }
    duplicate_generated_count = len(normalized_rows) - len(generated_symbols)
    missing_generated = sorted(expected_symbols - generated_symbols)
    unexpected_generated = sorted(generated_symbols - expected_symbols)

    if built.get("status") not in {"ready", "needs_review"}:
        blockers.append("asset_behavior_builder_not_ready")
    if duplicate_generated_count:
        blockers.append("duplicate_generated_asset_behavior_symbol_date_keys")
    if missing_generated:
        blockers.append("generated_asset_behavior_symbol_coverage_incomplete")
    if unexpected_generated:
        blockers.append("generated_asset_behavior_contains_unexpected_symbols")
    if any(_row_date(row) != decision_text for row in normalized_rows):
        blockers.append("generated_asset_behavior_date_mismatch")

    if blockers:
        result = {
            "artifact_type": "signalforge_daily_asset_behavior_refresh",
            "schema_version": SCHEMA_VERSION,
            "state": "asset_behavior_generation_failed",
            "is_ready": False,
            "decision_date": decision_text,
            "expected_symbol_count": len(expected_symbols),
            "generated_symbol_count": len(generated_symbols),
            "missing_generated_symbols": missing_generated,
            "unexpected_generated_symbols": unexpected_generated,
            "builder_status": built.get("status"),
            "builder_summary": built.get("asset_behavior_summary"),
            "builder_blocker_items": built.get("blocker_items", []),
            "builder_warning_items": built.get("warning_items", []),
            "builder_skipped_symbols": built.get("skipped_symbols", []),
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": len(warnings),
            "warnings": warnings,
            "market_price_path": str(market_price_path),
            "asset_behavior_path": str(asset_behavior_path),
            "report_path": str(report_path),
        }
        _write_json_atomic(report_path, result)
        return result

    run_dir.mkdir(parents=True, exist_ok=True)
    generated_path = run_dir / "signalforge_daily_asset_behavior_rows.jsonl"
    generated_path.write_text(
        "".join(
            json.dumps(row, separators=(",", ":"), sort_keys=True, default=str)
            + "\n"
            for row in normalized_rows
        ),
        encoding="utf-8",
    )
    backup_path = run_dir / (
        asset_behavior_path.name + ".pre_asset_behavior_refresh.backup"
    )
    promotion = _append_rows_atomically(
        canonical_path=asset_behavior_path,
        rows=normalized_rows,
        backup_path=backup_path,
    )

    post_rows = _read_jsonl_rows(asset_behavior_path)
    post_target_rows = [row for row in post_rows if _row_date(row) == decision_text]
    post_symbols = {
        symbol
        for row in post_target_rows
        if (symbol := _row_symbol(row))
    }
    post_duplicate_count = len(post_target_rows) - len(post_symbols)
    post_missing = sorted(expected_symbols - post_symbols)
    post_unexpected = sorted(post_symbols - expected_symbols)

    post_ready = (
        post_duplicate_count == 0
        and not post_missing
        and not post_unexpected
    )

    result = {
        "artifact_type": "signalforge_daily_asset_behavior_refresh",
        "schema_version": SCHEMA_VERSION,
        "state": (
            "asset_behavior_promoted_and_verified"
            if post_ready
            else "asset_behavior_postverify_failed"
        ),
        "is_ready": post_ready,
        "decision_date": decision_text,
        "expected_symbol_count": len(expected_symbols),
        "generated_symbol_count": len(generated_symbols),
        "postverify_symbol_count": len(post_symbols),
        "postverify_duplicate_key_count": post_duplicate_count,
        "postverify_missing_symbols": post_missing,
        "postverify_unexpected_symbols": post_unexpected,
        "builder_status": built.get("status"),
        "builder_summary": built.get("asset_behavior_summary"),
        "builder_warning_items": built.get("warning_items", []),
        "promotion": promotion,
        "generated_rows_path": str(generated_path),
        "market_price_path": str(market_price_path),
        "asset_behavior_path": str(asset_behavior_path),
        "blocker_count": 0 if post_ready else 1,
        "blockers": [] if post_ready else ["asset_behavior_postverify_failed"],
        "warning_count": len(warnings),
        "warnings": warnings,
        "report_path": str(report_path),
        "completed_at_utc": _utc_now(),
    }
    _write_json_atomic(report_path, result)
    return result
