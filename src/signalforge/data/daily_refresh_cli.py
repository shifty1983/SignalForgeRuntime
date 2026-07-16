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
from signalforge.data import asset_behavior_daily_refresh as asset_behavior_refresh
from signalforge.data import paper_account_state_daily_refresh as account_state_refresh
from signalforge.data import fred_regime_refresh_cli as fred
from signalforge.workflows import daily_core_decision as daily_core


SCHEMA_VERSION = "signalforge_daily_refresh.v3"
DEFAULT_BATCH_SIZE = 1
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


def previous_daily_state() -> dict[str, Any] | None:
    if not DAILY_POINTER.exists():
        return None
    try:
        return read_json(DAILY_POINTER)
    except Exception:
        return None


def persisted_date(
    *,
    explicit_value: str | None,
    previous: dict[str, Any] | None,
    field: str,
    label: str,
    fallback: date,
) -> date:
    if explicit_value:
        return normalize_date(explicit_value, label=label)

    if isinstance(previous, dict):
        value = previous.get(field)
        if value:
            return normalize_date(str(value), label=label)

    return fallback


def promoted_eod_dates(
    *,
    queue: dict[str, Any] | None = None,
    through_date: date | None = None,
) -> list[date]:
    if queue is None:
        if not eod.QUEUE_PATH.exists():
            return []
        queue = eod.load_queue()

    values: list[date] = []
    for entry in queue.get("sessions", []):
        if not isinstance(entry, dict):
            continue
        if str(entry.get("state") or "") != "promoted_and_verified":
            continue

        run_date_value = entry.get("run_date")
        if not run_date_value:
            continue

        parsed = normalize_date(str(run_date_value), label="PromotedEodDate")
        if through_date is not None and parsed > through_date:
            continue
        values.append(parsed)

    return sorted(set(values))


def latest_promoted_eod_date(
    *,
    queue: dict[str, Any] | None = None,
    through_date: date | None = None,
) -> date | None:
    values = promoted_eod_dates(
        queue=queue,
        through_date=through_date,
    )
    return values[-1] if values else None


def _execution_context_from_closure(
    closure: dict[str, Any],
) -> dict[str, Any] | None:
    summaries = closure.get("stage_summaries")
    if not isinstance(summaries, dict):
        return None
    value = summaries.get("execution_context")
    return dict(value) if isinstance(value, dict) else None


def _execution_context_from_daily_core_status(
    status: dict[str, Any],
) -> dict[str, Any] | None:
    closure_path_value = status.get("closure")
    if not closure_path_value:
        return None

    closure_path = Path(str(closure_path_value))
    if not closure_path.is_file():
        return None

    try:
        return _execution_context_from_closure(read_json(closure_path))
    except Exception:
        return None


def _resolved_input_paths_from_manifest(
    manifest: dict[str, Any],
) -> list[Path]:
    # daily_core_input_freshness_v1
    roots: list[Any] = []

    for field in (
        "resolved_input_paths",
        "input_paths",
    ):
        value = manifest.get(field)
        if isinstance(value, (dict, list)):
            roots.append(value)

    paths: list[Path] = []

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for child in value.values():
                collect(child)
            return

        if isinstance(value, list):
            for child in value:
                collect(child)
            return

        if not isinstance(value, str):
            return

        text = value.strip()
        if not text:
            return

        candidate = Path(text)
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate

        if candidate.is_file():
            paths.append(candidate.resolve())

    for root in roots:
        collect(root)

    return sorted(set(paths))


def daily_core_input_freshness(
    status: dict[str, Any],
) -> dict[str, Any]:
    closure_value = status.get("closure")
    manifest_value = status.get("manifest")

    if not closure_value or not manifest_value:
        return {
            "state": "freshness_metadata_missing",
            "is_current": False,
            "closure": closure_value,
            "manifest": manifest_value,
            "input_path_count": 0,
            "stale_path_count": 0,
            "stale_paths": [],
        }

    closure_path = Path(str(closure_value))
    manifest_path = Path(str(manifest_value))

    if not closure_path.is_absolute():
        closure_path = Path.cwd() / closure_path

    if not manifest_path.is_absolute():
        manifest_path = Path.cwd() / manifest_path

    if not closure_path.is_file() or not manifest_path.is_file():
        return {
            "state": "freshness_artifact_missing",
            "is_current": False,
            "closure": str(closure_path),
            "manifest": str(manifest_path),
            "input_path_count": 0,
            "stale_path_count": 0,
            "stale_paths": [],
        }

    manifest = read_json(manifest_path)
    input_paths = _resolved_input_paths_from_manifest(manifest)

    closure_mtime_ns = closure_path.stat().st_mtime_ns
    stale_paths = [
        {
            "path": str(path),
            "input_mtime_ns": path.stat().st_mtime_ns,
            "closure_mtime_ns": closure_mtime_ns,
        }
        for path in input_paths
        if path.stat().st_mtime_ns > closure_mtime_ns
    ]

    return {
        "state": (
            "daily_core_inputs_current"
            if not stale_paths
            else "daily_core_inputs_newer_than_closure"
        ),
        "is_current": not stale_paths,
        "closure": str(closure_path),
        "manifest": str(manifest_path),
        "input_path_count": len(input_paths),
        "stale_path_count": len(stale_paths),
        "stale_paths": stale_paths,
    }


def daily_core_ready_for_date(decision_date: date) -> dict[str, Any]:
    status = daily_core.daily_core_status()
    date_and_run_ready = (
        status.get("is_ready") is True
        and str(status.get("decision_date") or "") == decision_date.isoformat()
        and str(status.get("run_id") or "").startswith(
            decision_date.strftime("%Y%m%d") + "_"
        )
    )

    freshness = (
        daily_core_input_freshness(status)
        if date_and_run_ready
        else {
            "state": "freshness_not_checked",
            "is_current": False,
            "input_path_count": 0,
            "stale_path_count": 0,
            "stale_paths": [],
        }
    )

    ready = date_and_run_ready and freshness.get("is_current") is True

    if ready:
        state = "ready_for_date"
    elif date_and_run_ready:
        state = "stale_inputs_for_date"
    else:
        state = "not_ready_for_date"

    return {
        "state": state,
        "is_ready": ready,
        "decision_date": status.get("decision_date"),
        "run_id": status.get("run_id"),
        "daily_decision_state": status.get("daily_decision_state"),
        "closure": status.get("closure"),
        "run_dir": status.get("run_dir"),
        "input_freshness": freshness,
        "status": status,
    }


def run_or_reuse_daily_core(
    *,
    decision_date: date,
) -> dict[str, Any]:
    before = daily_core_ready_for_date(decision_date)
    if before["is_ready"]:
        before["state"] = "reused_ready_daily_core"
        before["execution_context"] = _execution_context_from_daily_core_status(
            before["status"]
        )
        return before

    closure = daily_core.run_daily_core_decision(
        decision_date=decision_date.isoformat(),
        config_path=daily_core.DEFAULT_CONFIG_PATH,
        input_overrides=None,
    )
    after = daily_core_ready_for_date(decision_date)
    return {
        "state": (
            "daily_core_rebuilt_and_ready"
            if after["is_ready"]
            else "daily_core_rebuild_failed"
        ),
        "is_ready": (
            after["is_ready"]
            or (
                closure.get("is_ready") is True
                and str(closure.get("decision_date") or "")
                == decision_date.isoformat()
            )
        ),
        "decision_date": decision_date.isoformat(),
        "run_id": after.get("run_id") or closure.get("run_id"),
        "daily_decision_state": (
            after.get("daily_decision_state")
            or closure.get("daily_decision_state")
        ),
        "closure": after.get("closure"),
        "run_dir": after.get("run_dir"),
        "blocker_count": closure.get("blocker_count"),
        "blockers": closure.get("blockers", []),
        "warning_count": closure.get("warning_count"),
        "warnings": closure.get("warnings", []),
        "execution_context": _execution_context_from_closure(closure),
        "status": after.get("status"),
    }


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

    current_batch = queue.get("current_batch")

    if isinstance(current_batch, dict):
        state = str(current_batch.get("state") or "")
        has_backtest = bool(current_batch.get("backtest_script"))
        regenerate_reason = None

        if state == "research_script_ready" and not has_backtest:
            regenerate_reason = "legacy_research_only_package"

        elif state == "backtest_research_ready" and has_backtest:
            manifest_value = current_batch.get("generation_manifest")
            manifest_path = Path(str(manifest_value or ""))

            if not manifest_path.is_absolute():
                manifest_path = Path.cwd() / manifest_path

            if not manifest_path.exists():
                regenerate_reason = "generation_manifest_missing"
            else:
                generation_manifest = eod.load_json(manifest_path)
                profile = generation_manifest.get("acquisition_profile")
                profile_version = (
                    profile.get("profile_version")
                    if isinstance(profile, dict)
                    else None
                )

                if profile_version != (
                    eod.PRODUCTION_ACQUISITION_PROFILE_VERSION
                ):
                    regenerate_reason = "stale_acquisition_profile"

        if regenerate_reason is not None:
            # A generated package is replaceable until local ingestion starts.
            # Regenerate stale Research-only or minute-streaming packages with
            # the production EOD snapshot acquisition profile.
            eod.clear_replaceable_current_batch(queue)
            queue = eod.load_queue(batch_size=batch_size)
            queue = eod.generate_batch(queue, trading_days=1)
            queue["last_generation_migration_reason"] = regenerate_reason
            eod.save_queue(queue)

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

    promoted_date = latest_promoted_eod_date(
        through_date=market_target,
    )
    daily_core_status = (
        daily_core_ready_for_date(promoted_date)
        if promoted_date is not None
        else {
            "state": "no_promoted_eod_date",
            "is_ready": False,
            "decision_date": None,
        }
    )

    state = (
        "awaiting_quantconnect_and_fred_revision_approval"
        if qc_required and requires_revision_approval
        else "awaiting_quantconnect"
        if qc_required
        else "fred_revision_approval_required"
        if requires_revision_approval
        else "awaiting_daily_core_finish"
        if promoted_date is not None and not daily_core_status["is_ready"]
        else "daily_refresh_complete"
    )

    result = {
        "artifact_type": "signalforge_daily_refresh_report",
        "schema_version": SCHEMA_VERSION,
        "action": "start",
        "state": state,
        "is_ready": state == "daily_refresh_complete",
        "market_target_date": market_target.isoformat(),
        "latest_promoted_eod_date": (
            promoted_date.isoformat()
            if promoted_date is not None
            else None
        ),
        "fred_end_date": fred_end.isoformat(),
        "fred_lookback_days": args.fred_lookback_days,
        "quantconnect_action_required": qc_required,
        "fred_revision_approval_required": requires_revision_approval,
        "eod": eod_status,
        "fred": fred_status,
        "daily_core": daily_core_status,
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
    previous = previous_daily_state()
    requested_market_target = persisted_date(
        explicit_value=args.through_date,
        previous=previous,
        field="market_target_date",
        label="ThroughDate",
        fallback=latest_completed_nyse_session(),
    )
    fred_end = persisted_date(
        explicit_value=args.fred_end_date,
        previous=previous,
        field="fred_end_date",
        label="FredEndDate",
        fallback=date.today(),
    )

    queue: dict[str, Any] | None = None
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

    promoted_date = latest_promoted_eod_date(
        queue=queue,
        through_date=requested_market_target,
    )
    if promoted_date is None and args.skip_eod:
        promoted_date = requested_market_target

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

    if eod_complete and fred_complete and promoted_date is not None:
        asset_behavior_status = (
            asset_behavior_refresh.refresh_asset_behavior_for_date(
                decision_date=promoted_date,
            )
        )
    elif promoted_date is None:
        asset_behavior_status = {
            "state": "no_promoted_eod_date",
            "is_ready": False,
            "decision_date": None,
        }
    else:
        asset_behavior_status = {
            "state": "waiting_for_upstream_refresh",
            "is_ready": False,
            "decision_date": promoted_date.isoformat(),
        }

    asset_behavior_complete = asset_behavior_status.get("is_ready") is True

    if (
        eod_complete
        and fred_complete
        and asset_behavior_complete
        and promoted_date is not None
    ):
        account_state_status = (
            account_state_refresh.refresh_paper_account_state_for_date(
                decision_date=promoted_date,
            )
        )
    elif promoted_date is None:
        account_state_status = {
            "state": "no_promoted_eod_date",
            "is_ready": False,
            "decision_date": None,
        }
    elif not asset_behavior_complete:
        account_state_status = {
            "state": "waiting_for_asset_behavior_refresh",
            "is_ready": False,
            "decision_date": promoted_date.isoformat(),
        }
    else:
        account_state_status = {
            "state": "waiting_for_upstream_refresh",
            "is_ready": False,
            "decision_date": promoted_date.isoformat(),
        }

    account_state_complete = account_state_status.get("is_ready") is True

    if (
        eod_complete
        and fred_complete
        and asset_behavior_complete
        and account_state_complete
        and promoted_date is not None
    ):
        daily_core_status = run_or_reuse_daily_core(
            decision_date=promoted_date,
        )
    elif promoted_date is None:
        daily_core_status = {
            "state": "no_promoted_eod_date",
            "is_ready": False,
            "decision_date": None,
        }
    elif not asset_behavior_complete:
        daily_core_status = {
            "state": "waiting_for_asset_behavior_refresh",
            "is_ready": False,
            "decision_date": promoted_date.isoformat(),
        }
    elif not account_state_complete:
        daily_core_status = {
            "state": "waiting_for_account_state_refresh",
            "is_ready": False,
            "decision_date": promoted_date.isoformat(),
        }
    else:
        daily_core_status = {
            "state": "waiting_for_upstream_refresh",
            "is_ready": False,
            "decision_date": promoted_date.isoformat(),
        }

    daily_core_complete = daily_core_status.get("is_ready") is True
    state = (
        "daily_refresh_complete"
        if (
            eod_complete
            and fred_complete
            and asset_behavior_complete
            and account_state_complete
            and daily_core_complete
        )
        else "fred_revision_approval_required"
        if eod_complete and requires_revision_approval
        else "asset_behavior_refresh_failed"
        if eod_complete and fred_complete and not asset_behavior_complete
        else "account_state_refresh_failed"
        if (
            eod_complete
            and fred_complete
            and asset_behavior_complete
            and not account_state_complete
        )
        else "daily_core_refresh_failed"
        if (
            eod_complete
            and fred_complete
            and asset_behavior_complete
            and account_state_complete
            and not daily_core_complete
        )
        else "daily_refresh_incomplete"
    )

    result = {
        "artifact_type": "signalforge_daily_refresh_closure",
        "schema_version": SCHEMA_VERSION,
        "action": "finish",
        "state": state,
        "is_ready": state == "daily_refresh_complete",
        "requested_market_target_date": requested_market_target.isoformat(),
        "market_target_date": (
            promoted_date.isoformat()
            if promoted_date is not None
            else requested_market_target.isoformat()
        ),
        "latest_promoted_eod_date": (
            promoted_date.isoformat()
            if promoted_date is not None
            else None
        ),
        "fred_end_date": fred_end.isoformat(),
        "fred_lookback_days": args.fred_lookback_days,
        "fred_revision_approval_required": requires_revision_approval,
        "eod": eod_status,
        "fred": fred_status,
        "asset_behavior": asset_behavior_status,
        "account_state": account_state_status,
        "daily_core": daily_core_status,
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
        "daily_core": daily_core.daily_core_status(),
        "latest_pointer": str(DAILY_POINTER.resolve()),
        "latest_closure": str(DAILY_CLOSURE.resolve()),
    }
    print("\n--- SignalForge daily refresh status ---")
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Coordinate guarded QuantConnect EOD, FRED regime, execution-context, "
            "and daily-core workflows as one daily operating procedure."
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
            return 1 if result.get("state") in {
                "daily_refresh_incomplete",
                "asset_behavior_refresh_failed",
                "account_state_refresh_failed",
                "daily_core_refresh_failed",
            } else 0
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
