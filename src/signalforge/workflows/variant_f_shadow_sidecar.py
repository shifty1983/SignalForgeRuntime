from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .variant_f_shadow_skip_adapter import AtomicJsonlLogger, VariantFShadowSkipAdapter

PAPER_VALIDATION_CANDIDATE_ID = "variant_f_skip_persistent_negative_strategies_shadow_v1"
CANDIDATE_DEFINITION_SHA256 = "69fd53b58ebc89ee3a40e80bb2eac2f26ad44392b1e3833b0964e78269ef130f"
EXCLUDED_STRATEGIES = ("iron_butterfly", "iron_condor")
ENABLE_ENV = "SIGNALFORGE_VARIANT_F_SHADOW_ENABLED"
OUTPUT_ENV = "SIGNALFORGE_VARIANT_F_SHADOW_OUTPUT_DIR"
SOURCE_ARTIFACT_ENV = "SIGNALFORGE_VARIANT_F_SOURCE_DECISION_ARTIFACT_ID"

_KEY_ALIASES = (
    "native_winner_candidate_key", "__candidate_key_token", "candidate_key_token",
    "candidate_key", "trade_key_token", "selected_candidate_key",
)
_STRATEGY_ALIASES = (
    "native_winner_strategy", "__strategy", "strategy", "strategy_name",
    "strategy_family", "selected_strategy",
)
_DATE_ALIASES = ("decision_date", "__decision_date", "entry_date", "trade_date", "as_of_date")
_SYMBOL_ALIASES = ("symbol", "__symbol", "underlying_symbol", "asset", "ticker")


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _enabled_from_environment() -> bool:
    return os.environ.get(ENABLE_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _get_value(record: Mapping[str, Any], aliases: Iterable[str]) -> Any:
    lower = {str(key).lower(): key for key in record}
    for alias in aliases:
        if alias in record:
            return record[alias]
        key = lower.get(alias.lower())
        if key is not None:
            return record[key]
    return None


def _mapping_from_object(value: Any) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "_asdict"):
        try:
            converted = value._asdict()
            return converted if isinstance(converted, Mapping) else None
        except Exception:
            return None
    if hasattr(value, "__dict__"):
        try:
            converted = vars(value)
            return converted if isinstance(converted, Mapping) else None
        except Exception:
            return None
    return None


def _iter_selection_records(selection_rows: Any) -> list[Mapping[str, Any]]:
    if selection_rows is None:
        return []
    if hasattr(selection_rows, "to_dict"):
        try:
            records = selection_rows.to_dict(orient="records")
            if isinstance(records, list):
                return [record for record in records if isinstance(record, Mapping)]
        except TypeError:
            pass
        except Exception:
            return []
    if isinstance(selection_rows, Mapping):
        for key in ("selection_rows", "selected_rows", "rows", "records", "data"):
            nested = selection_rows.get(key)
            if isinstance(nested, (list, tuple)):
                return [record for item in nested if (record := _mapping_from_object(item)) is not None]
        return [selection_rows]
    if isinstance(selection_rows, (str, bytes, bytearray)):
        return []
    try:
        return [record for item in selection_rows if (record := _mapping_from_object(item)) is not None]
    except TypeError:
        return []


def _date_text(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    return text[:10] if len(text) >= 10 else text


def _default_output_dir() -> Path:
    configured = os.environ.get(OUTPUT_ENV, "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path.cwd() / "artifacts" / "paper_shadow" / PAPER_VALIDATION_CANDIDATE_ID).resolve()


def _batch_path(root: Path, kind: str) -> Path:
    return root / kind / f"{_utc_stamp()}_{os.getpid()}_{uuid.uuid4().hex}.jsonl"


def _write_integrity_event(root: Path, exc: BaseException) -> None:
    event = {
        "schema_version": "1.0.0",
        "recorded_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "paper_validation_candidate_id": PAPER_VALIDATION_CANDIDATE_ID,
        "candidate_definition_sha256": CANDIDATE_DEFINITION_SHA256,
        "runtime_integrity_state": "fail_closed",
        "error_type": type(exc).__name__,
        "error_message": str(exc)[:1000],
        "native_control_continues_unchanged": True,
        "candidate_order_created": False,
        "successor_replacement_attempted": False,
    }
    AtomicJsonlLogger.write_batch_atomic(_batch_path(root, "integrity_events"), [event])


def emit_variant_f_shadow_sidecar(
    *,
    selection_rows: Any,
    enabled: bool | None = None,
    output_dir: str | Path | None = None,
    source_decision_artifact_id: str | None = None,
) -> dict[str, Any]:
    """Emit shadow-only decisions without mutating or returning native control data.

    The daily-core hook intentionally ignores this function's return value. When
    disabled, it performs no file writes. Any enabled-path error is caught here so
    the native selector, selected-trade sequence, and order payload continue
    unchanged.
    """

    active = _enabled_from_environment() if enabled is None else bool(enabled)
    if not active:
        return {
            "paper_validation_candidate_id": PAPER_VALIDATION_CANDIDATE_ID,
            "shadow_enabled": False,
            "input_record_count": 0,
            "decision_event_count": 0,
            "candidate_skip_decision_count": 0,
            "candidate_retain_decision_count": 0,
            "runtime_integrity_state": "disabled",
            "native_control_mutated": False,
            "candidate_order_created": False,
            "successor_replacement_attempted": False,
        }

    root = Path(output_dir).expanduser().resolve() if output_dir is not None else _default_output_dir()
    try:
        records = _iter_selection_records(selection_rows)
        adapter = VariantFShadowSkipAdapter(
            paper_validation_candidate_id=PAPER_VALIDATION_CANDIDATE_ID,
            candidate_definition_sha256=CANDIDATE_DEFINITION_SHA256,
            excluded_strategies=EXCLUDED_STRATEGIES,
        )
        source_id = (
            source_decision_artifact_id
            or os.environ.get(SOURCE_ARTIFACT_ENV, "").strip()
            or "daily_core_decision"
        )
        events: list[dict[str, Any]] = []
        for record in records:
            events.append(
                adapter.build_decision_event(
                    decision_date=_date_text(_get_value(record, _DATE_ALIASES)),
                    symbol=_get_value(record, _SYMBOL_ALIASES),
                    native_winner_candidate_key=_get_value(record, _KEY_ALIASES),
                    native_winner_strategy=_get_value(record, _STRATEGY_ALIASES),
                    control_order_created=False,
                    source_decision_artifact_id=source_id,
                )
            )
        batch_file: Path | None = None
        if events:
            batch_file = _batch_path(root, "decision_events")
            AtomicJsonlLogger.write_batch_atomic(batch_file, events)
        skip_count = sum(event["candidate_decision"] == "skip" for event in events)
        fail_closed_count = sum(event["runtime_integrity_state"] != "pass" for event in events)
        return {
            "paper_validation_candidate_id": PAPER_VALIDATION_CANDIDATE_ID,
            "shadow_enabled": True,
            "input_record_count": len(records),
            "decision_event_count": len(events),
            "candidate_skip_decision_count": skip_count,
            "candidate_retain_decision_count": len(events) - skip_count,
            "fail_closed_decision_count": fail_closed_count,
            "runtime_integrity_state": "pass" if fail_closed_count == 0 else "fail_closed",
            "decision_batch_path": str(batch_file) if batch_file else None,
            "native_control_mutated": False,
            "candidate_order_created": False,
            "successor_replacement_attempted": False,
        }
    except BaseException as exc:  # fail closed for shadow; never interrupt native control
        try:
            _write_integrity_event(root, exc)
        except BaseException:
            pass
        return {
            "paper_validation_candidate_id": PAPER_VALIDATION_CANDIDATE_ID,
            "shadow_enabled": True,
            "input_record_count": 0,
            "decision_event_count": 0,
            "candidate_skip_decision_count": 0,
            "candidate_retain_decision_count": 0,
            "runtime_integrity_state": "fail_closed",
            "error_type": type(exc).__name__,
            "native_control_mutated": False,
            "candidate_order_created": False,
            "successor_replacement_attempted": False,
        }
