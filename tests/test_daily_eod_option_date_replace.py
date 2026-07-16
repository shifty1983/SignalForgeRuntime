from __future__ import annotations

import hashlib
import json
from pathlib import Path

from signalforge.data.daily_eod_option_date_replace import (
    STRUCTURAL_SURFACE_REPAIR_REASON,
    build_date_replace_preflight,
    promote_date_replace,
    resolve_structural_surface_repair_context,
    rollback_date_replace,
)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(row, separators=(",", ":"), sort_keys=True)
                + "\n"
            )


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _append_preflight(
    *,
    canonical: Path,
    delta: Path,
    collision_count: int = 1,
    missing_count: int = 2,
) -> dict:
    canonical_rows = [
        line
        for line in canonical.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    delta_rows = [
        line
        for line in delta.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return {
        "is_ready": False,
        "readiness_state": "atomic_append_preflight_failed",
        "report_path": "append-preflight.json",
        "append_delta": {
            "row_count": len(delta_rows),
            "sha256": _sha(delta),
            "unique_key_count": len(delta_rows),
        },
        "canonical": {
            "row_count": len(canonical_rows),
            "sha256": _sha(canonical),
            "size_bytes": canonical.stat().st_size,
        },
        "checks": {
            "canonical_target_parse_failure_count_is_zero": True,
            "delta_duplicate_key_count_is_zero": True,
            "delta_ends_with_newline": True,
            "delta_has_no_merge_metadata": True,
            "delta_incomplete_key_count_is_zero": True,
            "delta_parse_failure_count_is_zero": True,
            "delta_row_count_positive": True,
            "delta_unique_key_count_matches_rows": True,
        },
        "collision_state": {
            "partial_or_duplicate_collision": True,
            "collision_key_count": collision_count,
            "collision_row_count": collision_count,
            "missing_delta_key_count": missing_count,
        },
    }


def _repair_context(target_date: str) -> dict:
    return {
        "mode": "atomic_replace_exact_date",
        "reason": STRUCTURAL_SURFACE_REPAIR_REASON,
        "target_date": target_date,
        "repair_history_entry": {},
    }


def test_repair_context_requires_allowlisted_queue_history(
    tmp_path: Path,
) -> None:
    queue_path = tmp_path / "current_backfill.json"
    queue_path.write_text(
        json.dumps(
            {
                "sessions": [
                    {
                        "run_date": "2026-07-13",
                        "state": "prepare_failed",
                        "repair_history": [
                            {
                                "reason": (
                                    STRUCTURAL_SURFACE_REPAIR_REASON
                                )
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    context = resolve_structural_surface_repair_context(
        queue_path=queue_path,
        run_dates=["2026-07-13"],
    )
    assert context is not None
    assert context["target_date"] == "2026-07-13"

    assert (
        resolve_structural_surface_repair_context(
            queue_path=queue_path,
            run_dates=["2026-07-10", "2026-07-13"],
        )
        is None
    )


def test_partial_collision_becomes_ready_date_replace(
    tmp_path: Path,
) -> None:
    canonical = tmp_path / "canonical.jsonl"
    delta = tmp_path / "delta.jsonl"
    _write_jsonl(
        canonical,
        [
            {"quote_date": "2026-07-10", "id": "old-a"},
            {"quote_date": "2026-07-13", "id": "overlap"},
            {"quote_date": "2026-07-13", "id": "old-only"},
        ],
    )
    _write_jsonl(
        delta,
        [
            {"quote_date": "2026-07-13", "id": "overlap"},
            {"quote_date": "2026-07-13", "id": "new-a"},
            {"quote_date": "2026-07-13", "id": "new-b"},
        ],
    )

    result = build_date_replace_preflight(
        append_preflight=_append_preflight(
            canonical=canonical,
            delta=delta,
        ),
        canonical_jsonl=canonical,
        delta_jsonl=delta,
        target_date="2026-07-13",
        repair_context=_repair_context("2026-07-13"),
        output_dir=tmp_path / "preflight",
    )

    assert result["is_ready"] is True
    assert result["readiness_state"] == "ready_to_replace_date"
    assert result["policy_guards"]["append_collision_guard_not_weakened"]


def test_atomic_date_replace_removes_old_subset_and_is_rollback_safe(
    tmp_path: Path,
) -> None:
    canonical = tmp_path / "canonical.jsonl"
    delta = tmp_path / "delta.jsonl"
    original_rows = [
        {"quote_date": "2026-07-10", "id": "old-a"},
        {"quote_date": "2026-07-13", "id": "overlap"},
        {"quote_date": "2026-07-13", "id": "old-only"},
        {"quote_date": "2026-07-14", "id": "later-a"},
    ]
    replacement_rows = [
        {"quote_date": "2026-07-13", "id": "overlap"},
        {"quote_date": "2026-07-13", "id": "new-a"},
        {"quote_date": "2026-07-13", "id": "new-b"},
    ]
    _write_jsonl(canonical, original_rows)
    _write_jsonl(delta, replacement_rows)
    original_sha = _sha(canonical)

    preflight = build_date_replace_preflight(
        append_preflight=_append_preflight(
            canonical=canonical,
            delta=delta,
        ),
        canonical_jsonl=canonical,
        delta_jsonl=delta,
        target_date="2026-07-13",
        repair_context=_repair_context("2026-07-13"),
        output_dir=tmp_path / "preflight",
    )
    promotion = promote_date_replace(
        preflight=preflight,
        output_dir=tmp_path / "promotion",
    )

    assert promotion["is_ready"] is True
    assert promotion["promotion_action"] == "atomic_replace_exact_date"
    assert promotion["removed_target_row_count"] == 2
    assert promotion["replacement_target_row_count"] == 3
    assert promotion["post_row_count"] == 5

    final_rows = [
        json.loads(line)
        for line in canonical.read_text(encoding="utf-8").splitlines()
    ]
    assert [row for row in final_rows if row["quote_date"] == "2026-07-13"] == replacement_rows
    assert [row for row in final_rows if row["quote_date"] != "2026-07-13"] == [
        original_rows[0],
        original_rows[3],
    ]

    rollback = rollback_date_replace(promotion)
    assert rollback["performed"] is True
    assert _sha(canonical) == original_sha
