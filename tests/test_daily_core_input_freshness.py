from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from signalforge.data import daily_refresh_cli as refresh


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _status(*, closure: Path, manifest: Path) -> dict:
    return {
        "is_ready": True,
        "decision_date": "2026-07-13",
        "run_id": "20260713_20260716T012650Z",
        "daily_decision_state": "paper_review_candidates_available",
        "closure": str(closure),
        "manifest": str(manifest),
        "run_dir": str(closure.parent),
    }


def test_newer_resolved_input_marks_same_date_run_stale(
    tmp_path: Path,
    monkeypatch,
) -> None:
    input_path = tmp_path / "canonical_options.jsonl"
    manifest = tmp_path / "manifest.json"
    closure = tmp_path / "closure.json"

    input_path.write_text("{}\n", encoding="utf-8")
    _write_json(
        manifest,
        {"resolved_input_paths": {"contract_features": str(input_path)}},
    )
    _write_json(closure, {"is_ready": True})

    os.utime(closure, ns=(1_000_000_000, 1_000_000_000))
    os.utime(manifest, ns=(1_500_000_000, 1_500_000_000))
    os.utime(input_path, ns=(2_000_000_000, 2_000_000_000))

    monkeypatch.setattr(
        refresh.daily_core,
        "daily_core_status",
        lambda: _status(closure=closure, manifest=manifest),
    )

    result = refresh.daily_core_ready_for_date(date(2026, 7, 13))

    assert result["is_ready"] is False
    assert result["state"] == "stale_inputs_for_date"
    assert result["input_freshness"]["stale_path_count"] == 1


def test_older_resolved_inputs_allow_same_date_reuse(
    tmp_path: Path,
    monkeypatch,
) -> None:
    input_path = tmp_path / "canonical_options.jsonl"
    manifest = tmp_path / "manifest.json"
    closure = tmp_path / "closure.json"

    input_path.write_text("{}\n", encoding="utf-8")
    _write_json(
        manifest,
        {"input_paths": {"contract_features": str(input_path)}},
    )
    _write_json(closure, {"is_ready": True})

    os.utime(input_path, ns=(1_000_000_000, 1_000_000_000))
    os.utime(manifest, ns=(1_500_000_000, 1_500_000_000))
    os.utime(closure, ns=(2_000_000_000, 2_000_000_000))

    monkeypatch.setattr(
        refresh.daily_core,
        "daily_core_status",
        lambda: _status(closure=closure, manifest=manifest),
    )

    result = refresh.daily_core_ready_for_date(date(2026, 7, 13))

    assert result["is_ready"] is True
    assert result["state"] == "ready_for_date"
    assert result["input_freshness"]["stale_path_count"] == 0


def test_stale_same_date_run_is_rebuilt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    input_path = tmp_path / "canonical_options.jsonl"
    manifest = tmp_path / "manifest.json"
    old_closure = tmp_path / "old_closure.json"
    new_closure = tmp_path / "new_closure.json"

    input_path.write_text("{}\n", encoding="utf-8")
    _write_json(
        manifest,
        {"resolved_input_paths": {"contract_features": str(input_path)}},
    )
    _write_json(old_closure, {"is_ready": True})

    os.utime(old_closure, ns=(1_000_000_000, 1_000_000_000))
    os.utime(input_path, ns=(2_000_000_000, 2_000_000_000))

    statuses = [
        _status(closure=old_closure, manifest=manifest),
        _status(closure=new_closure, manifest=manifest),
    ]
    calls = []

    def status():
        return statuses.pop(0)

    def run_daily_core_decision(**kwargs):
        calls.append(kwargs)
        _write_json(new_closure, {"is_ready": True})
        os.utime(new_closure, ns=(3_000_000_000, 3_000_000_000))
        return {
            "run_id": "20260713_new",
            "daily_decision_state": "paper_review_candidates_available",
            "blocker_count": 0,
            "blockers": [],
            "warning_count": 0,
            "warnings": [],
            "stage_summaries": {},
        }

    monkeypatch.setattr(refresh.daily_core, "daily_core_status", status)
    monkeypatch.setattr(
        refresh.daily_core,
        "run_daily_core_decision",
        run_daily_core_decision,
    )

    result = refresh.run_or_reuse_daily_core(
        decision_date=date(2026, 7, 13),
    )

    assert len(calls) == 1
    assert result["state"] == "daily_core_rebuilt_and_ready"
    assert result["is_ready"] is True
