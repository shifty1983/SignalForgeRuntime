from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

from signalforge.data import daily_refresh_cli as refresh


def test_persisted_dates_survive_start_finish_boundary() -> None:
    previous = {
        "market_target_date": "2026-07-13",
        "fred_end_date": "2026-07-13",
    }

    assert refresh.persisted_date(
        explicit_value=None,
        previous=previous,
        field="market_target_date",
        label="ThroughDate",
        fallback=date(2026, 7, 14),
    ) == date(2026, 7, 13)

    assert refresh.persisted_date(
        explicit_value="2026-07-12",
        previous=previous,
        field="market_target_date",
        label="ThroughDate",
        fallback=date(2026, 7, 14),
    ) == date(2026, 7, 12)


def test_latest_promoted_eod_date_uses_verified_sessions_only() -> None:
    queue = {
        "sessions": [
            {"run_date": "2026-07-10", "state": "promoted_and_verified"},
            {"run_date": "2026-07-13", "state": "promoted_and_verified"},
            {"run_date": "2026-07-14", "state": "pending"},
        ]
    }

    assert refresh.latest_promoted_eod_date(queue=queue) == date(2026, 7, 13)
    assert refresh.latest_promoted_eod_date(
        queue=queue,
        through_date=date(2026, 7, 10),
    ) == date(2026, 7, 10)


def test_run_or_reuse_daily_core_requires_exact_decision_date(
    monkeypatch,
) -> None:
    calls: list[str] = []
    statuses = iter(
        [
            {
                "is_ready": True,
                "decision_date": "2026-07-10",
                "run_id": "20260710_OLD",
                "daily_decision_state": "paper_review_candidates_available",
            },
            {
                "is_ready": True,
                "decision_date": "2026-07-13",
                "run_id": "20260713_NEW",
                "daily_decision_state": "valid_no_trade",
                "closure": "artifacts/daily_core_decision/closure.json",
                "run_dir": "artifacts/daily_core_decision/20260713_NEW",
            },
        ]
    )

    monkeypatch.setattr(
        refresh.daily_core,
        "daily_core_status",
        lambda: next(statuses),
    )

    def fake_run_daily_core_decision(**kwargs):
        calls.append(kwargs["decision_date"])
        return {
            "is_ready": True,
            "run_id": "20260713_NEW",
            "decision_date": "2026-07-13",
            "daily_decision_state": "valid_no_trade",
            "blocker_count": 0,
            "blockers": [],
            "warning_count": 0,
            "warnings": [],
            "stage_summaries": {
                "execution_context": {
                    "is_ready": True,
                    "decision_state": "current_execution_context_ready",
                    "decision_date": "2026-07-13",
                }
            },
        }

    monkeypatch.setattr(
        refresh.daily_core,
        "run_daily_core_decision",
        fake_run_daily_core_decision,
    )

    result = refresh.run_or_reuse_daily_core(
        decision_date=date(2026, 7, 13),
    )

    assert calls == ["2026-07-13"]
    assert result["is_ready"] is True
    assert result["run_id"].startswith("20260713_")
    assert result["execution_context"]["decision_state"] == (
        "current_execution_context_ready"
    )


def _finish_args() -> SimpleNamespace:
    return SimpleNamespace(
        through_date=None,
        fred_end_date=None,
        batch_size=1,
        fred_lookback_days=450,
        timeout_seconds=60,
        allow_fred_revisions=False,
        clipboard_file=None,
        skip_eod=False,
        skip_fred=False,
    )


def test_finish_uses_latest_promoted_date_and_closes_daily_core(
    tmp_path: Path,
    monkeypatch,
) -> None:
    queue_path = tmp_path / "current_backfill.json"
    queue_path.write_text("{}", encoding="utf-8")
    queue = {
        "current_batch": None,
        "sessions": [
            {"run_date": "2026-07-10", "state": "promoted_and_verified"},
            {"run_date": "2026-07-13", "state": "promoted_and_verified"},
        ],
    }

    monkeypatch.setattr(refresh.eod, "QUEUE_PATH", queue_path)
    monkeypatch.setattr(refresh.eod, "load_queue", lambda **_: queue)
    monkeypatch.setattr(
        refresh.eod,
        "status_payload",
        lambda _: {"state": "backfill_complete", "remaining_count": 0},
    )
    monkeypatch.setattr(
        refresh,
        "previous_daily_state",
        lambda: {
            "action": "finish",
            "market_target_date": "2026-07-14",
            "fred_end_date": "2026-07-13",
        },
    )
    monkeypatch.setattr(
        refresh,
        "finish_fred_if_needed",
        lambda **_: {"state": "promoted_and_verified"},
    )
    monkeypatch.setattr(
        refresh.asset_behavior_refresh,
        "refresh_asset_behavior_for_date",
        lambda **_: {
            "state": "asset_behavior_promoted_and_verified",
            "is_ready": True,
            "decision_date": "2026-07-13",
        },
    )

    monkeypatch.setattr(
        refresh.account_state_refresh,
        "refresh_paper_account_state_for_date",
        lambda **_: {
            "state": "paper_account_state_already_current",
            "is_ready": True,
            "decision_date": "2026-07-13",
        },
    )

    called: list[date] = []

    def fake_run_or_reuse(*, decision_date: date):
        called.append(decision_date)
        return {
            "state": "daily_core_rebuilt_and_ready",
            "is_ready": True,
            "decision_date": decision_date.isoformat(),
            "run_id": decision_date.strftime("%Y%m%d") + "_TEST",
            "daily_decision_state": "valid_no_trade",
            "closure": "closure.json",
            "execution_context": {
                "decision_state": "current_execution_context_ready"
            },
        }

    monkeypatch.setattr(refresh, "run_or_reuse_daily_core", fake_run_or_reuse)
    monkeypatch.setattr(refresh, "DAILY_POINTER", tmp_path / "latest_run.json")
    monkeypatch.setattr(refresh, "DAILY_CLOSURE", tmp_path / "latest_closure.json")

    result = refresh.finish_daily(_finish_args())

    assert called == [date(2026, 7, 13)]
    assert result["requested_market_target_date"] == "2026-07-14"
    assert result["market_target_date"] == "2026-07-13"
    assert result["latest_promoted_eod_date"] == "2026-07-13"
    assert result["state"] == "daily_refresh_complete"
    assert result["is_ready"] is True
    assert result["asset_behavior"]["is_ready"] is True
    assert result["daily_core"]["run_id"].startswith("20260713_")


def test_finish_does_not_close_when_daily_core_is_blocked(
    tmp_path: Path,
    monkeypatch,
) -> None:
    queue_path = tmp_path / "current_backfill.json"
    queue_path.write_text("{}", encoding="utf-8")
    queue = {
        "current_batch": None,
        "sessions": [
            {"run_date": "2026-07-13", "state": "promoted_and_verified"},
        ],
    }

    monkeypatch.setattr(refresh.eod, "QUEUE_PATH", queue_path)
    monkeypatch.setattr(refresh.eod, "load_queue", lambda **_: queue)
    monkeypatch.setattr(
        refresh.eod,
        "status_payload",
        lambda _: {"state": "backfill_complete", "remaining_count": 0},
    )
    monkeypatch.setattr(
        refresh,
        "previous_daily_state",
        lambda: {
            "market_target_date": "2026-07-13",
            "fred_end_date": "2026-07-13",
        },
    )
    monkeypatch.setattr(
        refresh,
        "finish_fred_if_needed",
        lambda **_: {"state": "promoted_and_verified"},
    )
    monkeypatch.setattr(
        refresh.asset_behavior_refresh,
        "refresh_asset_behavior_for_date",
        lambda **_: {
            "state": "asset_behavior_already_applied_ready",
            "is_ready": True,
            "decision_date": "2026-07-13",
        },
    )
    monkeypatch.setattr(
        refresh.account_state_refresh,
        "refresh_paper_account_state_for_date",
        lambda **_: {
            "state": "paper_account_state_already_current",
            "is_ready": True,
            "decision_date": "2026-07-13",
        },
    )
    monkeypatch.setattr(
        refresh,
        "run_or_reuse_daily_core",
        lambda **_: {
            "state": "daily_core_rebuild_failed",
            "is_ready": False,
            "decision_date": "2026-07-13",
            "run_id": "20260713_BLOCKED",
            "blockers": ["asset_behavior:no_exact_date_asset_behavior_rows"],
        },
    )
    monkeypatch.setattr(refresh, "DAILY_POINTER", tmp_path / "latest_run.json")
    monkeypatch.setattr(refresh, "DAILY_CLOSURE", tmp_path / "latest_closure.json")

    result = refresh.finish_daily(_finish_args())

    assert result["state"] == "daily_core_refresh_failed"
    assert result["is_ready"] is False
    assert result["daily_core"]["blockers"]


def test_finish_does_not_run_daily_core_when_asset_behavior_refresh_fails(
    tmp_path: Path,
    monkeypatch,
) -> None:
    queue_path = tmp_path / "current_backfill.json"
    queue_path.write_text("{}", encoding="utf-8")
    queue = {
        "current_batch": None,
        "sessions": [
            {"run_date": "2026-07-13", "state": "promoted_and_verified"},
        ],
    }

    monkeypatch.setattr(refresh.eod, "QUEUE_PATH", queue_path)
    monkeypatch.setattr(refresh.eod, "load_queue", lambda **_: queue)
    monkeypatch.setattr(
        refresh.eod,
        "status_payload",
        lambda _: {"state": "backfill_complete", "remaining_count": 0},
    )
    monkeypatch.setattr(
        refresh,
        "previous_daily_state",
        lambda: {
            "market_target_date": "2026-07-13",
            "fred_end_date": "2026-07-13",
        },
    )
    monkeypatch.setattr(
        refresh,
        "finish_fred_if_needed",
        lambda **_: {"state": "promoted_and_verified"},
    )
    monkeypatch.setattr(
        refresh.asset_behavior_refresh,
        "refresh_asset_behavior_for_date",
        lambda **_: {
            "state": "asset_behavior_generation_failed",
            "is_ready": False,
            "decision_date": "2026-07-13",
            "blockers": ["generated_asset_behavior_symbol_coverage_incomplete"],
        },
    )

    def fail_daily_core(**_kwargs):
        raise AssertionError("daily core must not run after asset behavior failure")

    monkeypatch.setattr(refresh, "run_or_reuse_daily_core", fail_daily_core)
    monkeypatch.setattr(refresh, "DAILY_POINTER", tmp_path / "latest_run.json")
    monkeypatch.setattr(refresh, "DAILY_CLOSURE", tmp_path / "latest_closure.json")

    result = refresh.finish_daily(_finish_args())

    assert result["state"] == "asset_behavior_refresh_failed"
    assert result["is_ready"] is False
    assert result["daily_core"]["state"] == "waiting_for_asset_behavior_refresh"


def test_finish_does_not_run_daily_core_when_account_state_refresh_fails(
    tmp_path: Path,
    monkeypatch,
) -> None:
    queue_path = tmp_path / "current_backfill.json"
    queue_path.write_text("{}", encoding="utf-8")
    queue = {
        "current_batch": None,
        "sessions": [
            {"run_date": "2026-07-13", "state": "promoted_and_verified"},
        ],
    }

    monkeypatch.setattr(refresh.eod, "QUEUE_PATH", queue_path)
    monkeypatch.setattr(refresh.eod, "load_queue", lambda **_: queue)
    monkeypatch.setattr(
        refresh.eod,
        "status_payload",
        lambda _: {"state": "backfill_complete", "remaining_count": 0},
    )
    monkeypatch.setattr(
        refresh,
        "previous_daily_state",
        lambda: {
            "market_target_date": "2026-07-13",
            "fred_end_date": "2026-07-13",
        },
    )
    monkeypatch.setattr(
        refresh,
        "finish_fred_if_needed",
        lambda **_: {"state": "promoted_and_verified"},
    )
    monkeypatch.setattr(
        refresh.asset_behavior_refresh,
        "refresh_asset_behavior_for_date",
        lambda **_: {
            "state": "asset_behavior_already_applied_ready",
            "is_ready": True,
            "decision_date": "2026-07-13",
        },
    )
    monkeypatch.setattr(
        refresh.account_state_refresh,
        "refresh_paper_account_state_for_date",
        lambda **_: {
            "state": "paper_account_state_refresh_failed",
            "is_ready": False,
            "decision_date": "2026-07-13",
            "blockers": [
                "open_positions_require_paper_ledger_reconciliation"
            ],
        },
    )

    def fail_daily_core(**_kwargs):
        raise AssertionError(
            "daily core must not run after account-state failure"
        )

    monkeypatch.setattr(refresh, "run_or_reuse_daily_core", fail_daily_core)
    monkeypatch.setattr(refresh, "DAILY_POINTER", tmp_path / "latest_run.json")
    monkeypatch.setattr(refresh, "DAILY_CLOSURE", tmp_path / "latest_closure.json")

    result = refresh.finish_daily(_finish_args())

    assert result["state"] == "account_state_refresh_failed"
    assert result["is_ready"] is False
    assert result["daily_core"]["state"] == (
        "waiting_for_account_state_refresh"
    )
