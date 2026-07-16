from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "signalforge_paper_account_state_daily_refresh.v1"
DEFAULT_ACCOUNT_STATE_PATH = Path(
    "data/incoming/daily_core/current_paper_account_state.json"
)
DEFAULT_OUTPUT_ROOT = Path(
    "artifacts/signalforge_daily_refresh/account_state_rollforward"
)
DEFAULT_ROLLFORWARD_UTC_TIME = time(hour=21)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")
    return value


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        path.name
        + ".tmp."
        + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
    )
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def parse_as_of_utc(value: Any) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise RuntimeError("account_state_as_of_utc_missing")

    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise RuntimeError(
            f"account_state_as_of_utc_invalid:{value!r}"
        ) from error

    if parsed.tzinfo is None:
        raise RuntimeError("account_state_as_of_utc_timezone_missing")

    return parsed.astimezone(timezone.utc)


def validate_account_metrics(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        raise RuntimeError("account_metrics_missing_or_invalid")

    required = (
        "available_funds",
        "buying_power",
        "net_liquidation_value",
    )
    result: dict[str, float] = {}

    for field in required:
        raw = value.get(field)
        try:
            number = float(raw)
        except (TypeError, ValueError) as error:
            raise RuntimeError(
                f"account_metric_not_numeric:{field}"
            ) from error

        if not math.isfinite(number) or number < 0:
            raise RuntimeError(
                f"account_metric_invalid:{field}"
            )

        result[field] = number

    return result


def account_state_id_for_date(decision_date: date) -> str:
    return "paper_flat_rollforward_" + decision_date.strftime("%Y%m%d")


def rollforward_timestamp(decision_date: date) -> str:
    value = datetime.combine(
        decision_date,
        DEFAULT_ROLLFORWARD_UTC_TIME,
        tzinfo=timezone.utc,
    )
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _failure(
    *,
    decision_date: date,
    account_state_path: Path,
    output_dir: Path,
    blockers: list[str],
    source_as_of_date: str | None = None,
) -> dict[str, Any]:
    result = {
        "artifact_type": "signalforge_paper_account_state_daily_refresh",
        "schema_version": SCHEMA_VERSION,
        "state": "paper_account_state_refresh_failed",
        "is_ready": False,
        "decision_date": decision_date.isoformat(),
        "source_as_of_date": source_as_of_date,
        "account_state_path": str(account_state_path),
        "output_dir": str(output_dir),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "completed_at_utc": utc_now(),
    }
    write_json_atomic(output_dir / "signalforge_paper_account_state_refresh.json", result)
    return result


def refresh_paper_account_state_for_date(
    *,
    decision_date: date,
    account_state_path: Path = DEFAULT_ACCOUNT_STATE_PATH,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
) -> dict[str, Any]:
    decision_date = date.fromisoformat(decision_date.isoformat())
    account_state_path = Path(account_state_path)
    output_dir = Path(output_root) / decision_date.strftime("%Y%m%d")
    output_dir.mkdir(parents=True, exist_ok=True)

    if not account_state_path.is_file():
        return _failure(
            decision_date=decision_date,
            account_state_path=account_state_path,
            output_dir=output_dir,
            blockers=["paper_account_state_file_missing"],
        )

    try:
        source = read_json(account_state_path)
        source_as_of = parse_as_of_utc(source.get("as_of_utc"))
        metrics = validate_account_metrics(source.get("account_metrics"))
    except Exception as error:
        return _failure(
            decision_date=decision_date,
            account_state_path=account_state_path,
            output_dir=output_dir,
            blockers=[str(error)],
        )

    source_date = source_as_of.date()

    open_positions = source.get("open_positions")
    pending_orders = source.get("pending_orders")

    if not isinstance(open_positions, list):
        return _failure(
            decision_date=decision_date,
            account_state_path=account_state_path,
            output_dir=output_dir,
            source_as_of_date=source_date.isoformat(),
            blockers=["open_positions_missing_or_invalid"],
        )

    if not isinstance(pending_orders, list):
        return _failure(
            decision_date=decision_date,
            account_state_path=account_state_path,
            output_dir=output_dir,
            source_as_of_date=source_date.isoformat(),
            blockers=["pending_orders_missing_or_invalid"],
        )

    if source_date > decision_date:
        return _failure(
            decision_date=decision_date,
            account_state_path=account_state_path,
            output_dir=output_dir,
            source_as_of_date=source_date.isoformat(),
            blockers=["account_state_postdates_decision_date"],
        )

    if source_date == decision_date:
        result = {
            "artifact_type": "signalforge_paper_account_state_daily_refresh",
            "schema_version": SCHEMA_VERSION,
            "state": "paper_account_state_already_current",
            "is_ready": True,
            "decision_date": decision_date.isoformat(),
            "source_as_of_date": source_date.isoformat(),
            "account_state_id": source.get("account_state_id"),
            "account_state_path": str(account_state_path),
            "account_state_sha256": sha256_path(account_state_path),
            "open_position_count": len(open_positions),
            "pending_order_count": len(pending_orders),
            "account_metrics": metrics,
            "rollforward_performed": False,
            "blocker_count": 0,
            "blockers": [],
            "completed_at_utc": utc_now(),
        }
        write_json_atomic(
            output_dir / "signalforge_paper_account_state_refresh.json",
            result,
        )
        return result

    # A stale non-flat paper account cannot be advanced without applying fills,
    # closes, expirations, assignments, and cash movements from a ledger.
    if open_positions or pending_orders:
        blockers = []
        if open_positions:
            blockers.append(
                "open_positions_require_paper_ledger_reconciliation"
            )
        if pending_orders:
            blockers.append(
                "pending_orders_require_paper_ledger_reconciliation"
            )
        return _failure(
            decision_date=decision_date,
            account_state_path=account_state_path,
            output_dir=output_dir,
            source_as_of_date=source_date.isoformat(),
            blockers=blockers,
        )

    before_sha256 = sha256_path(account_state_path)
    backup_path = output_dir / (
        "current_paper_account_state.pre_rollforward.json"
    )

    if not backup_path.exists():
        backup_path.write_bytes(account_state_path.read_bytes())

    updated = dict(source)
    updated["account_state_id"] = account_state_id_for_date(decision_date)
    updated["as_of_utc"] = rollforward_timestamp(decision_date)

    write_json_atomic(account_state_path, updated)

    post = read_json(account_state_path)
    post_as_of = parse_as_of_utc(post.get("as_of_utc"))
    post_metrics = validate_account_metrics(post.get("account_metrics"))

    blockers: list[str] = []

    if post_as_of.date() != decision_date:
        blockers.append("postverify_account_state_date_mismatch")

    if post.get("open_positions") != []:
        blockers.append("postverify_open_positions_not_flat")

    if post.get("pending_orders") != []:
        blockers.append("postverify_pending_orders_not_flat")

    if post_metrics != metrics:
        blockers.append("postverify_account_metrics_changed")

    if post.get("account_state_id") != account_state_id_for_date(decision_date):
        blockers.append("postverify_account_state_id_mismatch")

    after_sha256 = sha256_path(account_state_path)

    result = {
        "artifact_type": "signalforge_paper_account_state_daily_refresh",
        "schema_version": SCHEMA_VERSION,
        "state": (
            "paper_account_state_rolled_forward_and_verified"
            if not blockers
            else "paper_account_state_postverify_failed"
        ),
        "is_ready": not blockers,
        "decision_date": decision_date.isoformat(),
        "source_as_of_date": source_date.isoformat(),
        "postverify_as_of_date": post_as_of.date().isoformat(),
        "account_state_id": post.get("account_state_id"),
        "account_state_path": str(account_state_path),
        "backup_path": str(backup_path),
        "before_sha256": before_sha256,
        "after_sha256": after_sha256,
        "open_position_count": 0,
        "pending_order_count": 0,
        "account_metrics": post_metrics,
        "rollforward_performed": True,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "completed_at_utc": utc_now(),
    }
    write_json_atomic(
        output_dir / "signalforge_paper_account_state_refresh.json",
        result,
    )
    return result
