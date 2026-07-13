from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from signalforge.data import daily_eod_backfill_cli as eod
from signalforge.data import fred_regime_refresh_cli as fred


SCHEMA_VERSION = "signalforge_daily_refresh.v1"
DEFAULT_BATCH_SIZE = 40
DEFAULT_FRED_LOOKBACK_DAYS = 450
DEFAULT_TIMEOUT_SECONDS = 60
DAILY_ROOT = Path("artifacts/signalforge_daily_refresh")
DAILY_POINTER = DAILY_ROOT / "latest_run.json"
DAILY_CLOSURE = DAILY_ROOT / "latest_closure.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        path.name + f".tmp.{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
    )
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")
    return value


def normalize_date(value: str, *, label: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as error:
        raise RuntimeError(f"{label} must use YYYY-MM-DD: {value!r}") from error


def is_nyse_session(value: date) -> bool:
    if value.weekday() >= 5:
        return False
    return value.isoformat() not in eod.nyse_holidays(value.year - 1, value.year + 1)


def latest_completed_nyse_session(now_utc: datetime | None = None) -> date:
    current = now_utc or datetime.now(timezone.utc)
    eastern = current.astimezone(ZoneInfo("America/New_York"))
    candidate = eastern.date()

    # Six PM Eastern is deliberately conservative. It allows the regular or
    # early-close session, end-of-day vendor processing, and QC availability
    # to settle before the date is considered complete.
    if not (
        is_nyse_session(candidate)
        and eastern.time() >= time(hour=18)
    ):
        candidate -= timedelta(days=1)

    while not is_nyse_session(candidate):
        candidate -= timedelta(days=1)

    return candidate


def queue_status_or_none() -> dict[str, Any] | None:
    if not eod.QUEUE_PATH.exists():
        return None
    queue = eod.load_queue()
    return eod.status_payload(queue)


def extend_and_generate_eod(
    *,
    through_date: date,
    batch_size: int,
) -> dict[str, Any]:
    if not 1 <= batch_size <= eod.MAX_BATCH_SIZE:
        raise RuntimeError(
            f"BatchSize must be between 1 and {eod.MAX_BATCH_SIZE}."
        )

    target_text = through_date.isoformat()

    if not eod.QUEUE_PATH.exists():
        queue = eod.initialize_queue(
            start_date=target_text,
            end_date=target_text,
            batch_size=batch_size,
            excluded_dates=[],
            force=False,
        )
        return eod.status_payload(queue)

    queue = eod.load_queue(batch_size=batch_size)
    existing_end = normalize_date(str(queue["end_date"]), label="QueueEndDate")

    if through_date > existing_end:
        new_start = existing_end + timedelta(days=1)
        sessions, skipped = eod.build_sessions(
            start_date=new_start.isoformat(),
            end_date=target_text,
            excluded_dates=[],
        )

        existing_dates = {
            str(item.get("run_date"))
            for item in queue.get("sessions", [])
            if isinstance(item, dict)
        }
        duplicate_dates = [
            str(item["run_date"])
            for item in sessions
            if str(item["run_date"]) in existing_dates
        ]
        if duplicate_dates:
            raise RuntimeError(
                "Queue extension would create duplicate session dates: "
                + ", ".join(duplicate_dates)
            )

        queue["sessions"].extend(sessions)
        queue.setdefault("skipped_dates", []).extend(skipped)
        queue["end_date"] = target_text
        queue["session_count"] = len(queue["sessions"])
        queue["state"] = "active"
        eod.save_queue(queue)

    pending_to_target = [
        entry
        for entry in eod.active_entries(queue)
        if str(entry.get("run_date")) <= target_text
    ]

    if isinstance(queue.get("current_batch"), dict):
        return eod.status_payload(queue)

    if pending_to_target:
        queue = eod.generate_batch(
            queue,
            trading_days=min(batch_size, len(pending_to_target)),
        )
    else:
        queue["state"] = (
            "backfill_complete" if not eod.active_entries(queue) else "active"
        )
        eod.save_queue(queue)

    return eod.status_payload(queue)


def fred_namespace(
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    allow_revisions: bool = False,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> SimpleNamespace:
    return SimpleNamespace(
        canonical_root=str(fred.DEFAULT_CANONICAL_ROOT),
        config=str(fred.DEFAULT_CONFIG_PATH),
        artifact_root=str(fred.DEFAULT_ARTIFACT_ROOT),
        start_date=start_date.isoformat() if start_date else None,
        end_date=end_date.isoformat() if end_date else None,
        allow_revisions=allow_revisions,
        timeout_seconds=timeout_seconds,
    )


def revision_review_required(report: dict[str, Any]) -> bool:
    return any(
        "revisions detected" in str(value).lower()
        for value in report.get("blockers", [])
    )


def prepare_and_maybe_promote_fred(
    *,
    end_date: date,
    lookback_days: int,
    allow_revisions: bool,
    timeout_seconds: int,
) -> dict[str, Any]:
    start_date = end_date - timedelta(days=lookback_days)
    prepare_args = fred_namespace(
        start_date=start_date,
        end_date=end_date,
        allow_revisions=allow_revisions,
        timeout_seconds=timeout_seconds,
    )
    report = fred.prepare_refresh(prepare_args)

    if report.get("is_ready") is True:
        closure = fred.promote_refresh(fred_namespace())
        return {
            "state": "promoted_and_verified",
            "is_ready": True,
            "requires_revision_approval": False,
            "requested_start_date": start_date.isoformat(),
            "requested_end_date": end_date.isoformat(),
            "report": report.get("paths", {}).get("report"),
            "closure": closure.get("closure_path"),
            "new_observation_count": report.get("new_observation_count"),
            "revision_count": report.get("revision_count"),
        }

    requires_approval = revision_review_required(report)
    return {
        "state": (
            "revision_review_required"
            if requires_approval
            else "prepare_failed"
        ),
        "is_ready": False,
        "requires_revision_approval": requires_approval,
        "requested_start_date": start_date.isoformat(),
        "requested_end_date": end_date.isoformat(),
        "report": report.get("paths", {}).get("report"),
        "closure": None,
        "new_observation_count": report.get("new_observation_count"),
        "revision_count": report.get("revision_count"),
        "blockers": report.get("blockers", []),
    }


def existing_fred_status() -> dict[str, Any]:
    pointer_path = fred.DEFAULT_ARTIFACT_ROOT / "latest_run.json"
    if not pointer_path.exists():
        return {
            "state": "no_prepared_run",
            "latest_pointer": str(pointer_path.resolve()),
        }
    pointer = read_json(pointer_path)
    return {
        "state": pointer.get("state"),
        "run_id": pointer.get("run_id"),
        "requested_start_date": pointer.get("requested_start_date"),
        "requested_end_date": pointer.get("requested_end_date"),
        "prepare_is_ready": pointer.get("prepare_is_ready"),
        "prepare_readiness_state": pointer.get("prepare_readiness_state"),
        "promotion_is_ready": pointer.get("promotion_is_ready"),
        "promotion_readiness_state": pointer.get("promotion_readiness_state"),
        "report": pointer.get("report"),
        "closure": pointer.get("closure"),
        "latest_pointer": str(pointer_path.resolve()),
    }


def start_daily(args: argparse.Namespace) -> dict[str, Any]:
    market_target = (
        normalize_date(args.through_date, label="ThroughDate")
        if args.through_date
        else latest_completed_nyse_session()
    )
    fred_end = (
        normalize_date(args.fred_end_date, label="FredEndDate")
        if args.fred_end_date
        else date.today()
    )

    eod_status = (
        {"state": "skipped"}
        if args.skip_eod
        else extend_and_generate_eod(
            through_date=market_target,
            batch_size=args.batch_size,
        )
    )
    fred_status = (
        {"state": "skipped"}
        if args.skip_fred
        else prepare_and_maybe_promote_fred(
            end_date=fred_end,
            lookback_days=args.fred_lookback_days,
            allow_revisions=args.allow_fred_revisions,
            timeout_seconds=args.timeout_seconds,
        )
    )

    current_batch = eod_status.get("current_batch")
    qc_required = isinstance(current_batch, dict)
    requires_revision_approval = bool(
        fred_status.get("requires_revision_approval")
    )
    state = (
        "awaiting_quantconnect_and_fred_revision_approval"
        if qc_required and requires_revision_approval
        else "awaiting_quantconnect"
        if qc_required
        else "fred_revision_approval_required"
        if requires_revision_approval
        else "daily_refresh_complete"
    )

    result = {
        "artifact_type": "signalforge_daily_refresh_report",
        "schema_version": SCHEMA_VERSION,
        "action": "start",
        "state": state,
        "is_ready": state == "daily_refresh_complete",
        "market_target_date": market_target.isoformat(),
        "fred_end_date": fred_end.isoformat(),
        "fred_lookback_days": args.fred_lookback_days,
        "quantconnect_action_required": qc_required,
        "fred_revision_approval_required": requires_revision_approval,
        "eod": eod_status,
        "fred": fred_status,
        "started_at_utc": utc_now(),
    }
    write_json_atomic(DAILY_POINTER, result)
    print("\n--- SignalForge daily refresh start ---")
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return result


def finish_fred_if_needed(
    *,
    allow_revisions: bool,
    lookback_days: int,
    fred_end_date: date,
    timeout_seconds: int,
    skip_fred: bool,
) -> dict[str, Any]:
    if skip_fred:
        return {"state": "skipped"}

    current = existing_fred_status()
    if (
        current.get("state") == "promoted_and_verified"
        and str(current.get("requested_end_date")) == fred_end_date.isoformat()
    ):
        return current

    if not allow_revisions:
        return current

    return prepare_and_maybe_promote_fred(
        end_date=fred_end_date,
        lookback_days=lookback_days,
        allow_revisions=True,
        timeout_seconds=timeout_seconds,
    )


def finish_daily(args: argparse.Namespace) -> dict[str, Any]:
    market_target = (
        normalize_date(args.through_date, label="ThroughDate")
        if args.through_date
        else latest_completed_nyse_session()
    )
    fred_end = (
        normalize_date(args.fred_end_date, label="FredEndDate")
        if args.fred_end_date
        else date.today()
    )

    if args.skip_eod:
        eod_status: dict[str, Any] = {"state": "skipped"}
    elif eod.QUEUE_PATH.exists():
        queue = eod.load_queue(batch_size=args.batch_size)
        if isinstance(queue.get("current_batch"), dict):
            if args.clipboard_file is None:
                raise RuntimeError(
                    "A QuantConnect batch is pending; finish requires --clipboard-file."
                )
            if not args.clipboard_file.exists():
                raise FileNotFoundError(args.clipboard_file)
            queue = eod.ingest_current_batch(
                clipboard_path=args.clipboard_file,
                batch_size=args.batch_size,
            )
        eod_status = eod.status_payload(queue)
    else:
        eod_status = {"state": "no_queue"}

    fred_status = finish_fred_if_needed(
        allow_revisions=args.allow_fred_revisions,
        lookback_days=args.fred_lookback_days,
        fred_end_date=fred_end,
        timeout_seconds=args.timeout_seconds,
        skip_fred=args.skip_fred,
    )

    eod_complete = eod_status.get("remaining_count") in {0, None}
    fred_complete = fred_status.get("state") in {
        "promoted_and_verified",
        "skipped",
    }
    requires_revision_approval = (
        fred_status.get("state") in {"prepare_failed", "revision_review_required"}
        or fred_status.get("prepare_is_ready") is False
    )
    state = (
        "daily_refresh_complete"
        if eod_complete and fred_complete
        else "fred_revision_approval_required"
        if eod_complete and requires_revision_approval
        else "daily_refresh_incomplete"
    )

    result = {
        "artifact_type": "signalforge_daily_refresh_closure",
        "schema_version": SCHEMA_VERSION,
        "action": "finish",
        "state": state,
        "is_ready": state == "daily_refresh_complete",
        "market_target_date": market_target.isoformat(),
        "fred_end_date": fred_end.isoformat(),
        "fred_lookback_days": args.fred_lookback_days,
        "fred_revision_approval_required": requires_revision_approval,
        "eod": eod_status,
        "fred": fred_status,
        "completed_at_utc": utc_now(),
    }
    write_json_atomic(DAILY_CLOSURE, result)
    write_json_atomic(DAILY_POINTER, result)
    print("\n--- SignalForge daily refresh finish ---")
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return result


def show_status(_: argparse.Namespace) -> dict[str, Any]:
    result = {
        "artifact_type": "signalforge_daily_refresh_status",
        "schema_version": SCHEMA_VERSION,
        "daily": read_json(DAILY_POINTER) if DAILY_POINTER.exists() else None,
        "eod": queue_status_or_none(),
        "fred": existing_fred_status(),
        "latest_pointer": str(DAILY_POINTER.resolve()),
        "latest_closure": str(DAILY_CLOSURE.resolve()),
    }
    print("\n--- SignalForge daily refresh status ---")
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Coordinate the guarded QuantConnect EOD and FRED regime refresh "
            "workflows as one daily operating procedure."
        )
    )
    parser.add_argument("action", choices=("start", "finish", "status"))
    parser.add_argument("--through-date")
    parser.add_argument("--fred-end-date")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument(
        "--fred-lookback-days",
        type=int,
        default=DEFAULT_FRED_LOOKBACK_DAYS,
    )
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
    )
    parser.add_argument("--allow-fred-revisions", action="store_true")
    parser.add_argument("--clipboard-file", type=Path)
    parser.add_argument("--skip-eod", action="store_true")
    parser.add_argument("--skip-fred", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not 1 <= args.batch_size <= eod.MAX_BATCH_SIZE:
        raise RuntimeError(
            f"--batch-size must be between 1 and {eod.MAX_BATCH_SIZE}."
        )
    if args.fred_lookback_days < 1:
        raise RuntimeError("--fred-lookback-days must be positive.")
    if args.timeout_seconds < 1:
        raise RuntimeError("--timeout-seconds must be positive.")

    try:
        if args.action == "start":
            start_daily(args)
            return 0
        if args.action == "finish":
            result = finish_daily(args)
            return 0 if result.get("state") != "daily_refresh_incomplete" else 1
        if args.action == "status":
            show_status(args)
            return 0
        raise RuntimeError(f"Unsupported action: {args.action}")
    except Exception as error:
        print(
            json.dumps(
                {
                    "is_ready": False,
                    "readiness_state": "signalforge_daily_refresh_action_failed",
                    "action": args.action,
                    "error_type": type(error).__name__,
                    "error": str(error),
                },
                indent=2,
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
