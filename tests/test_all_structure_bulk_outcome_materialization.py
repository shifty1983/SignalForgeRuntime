from __future__ import annotations

import json
from pathlib import Path

import pytest

from signalforge.backtesting import all_structure_bulk_outcome_materialization as module


def test_cache_key_is_stable_and_input_sensitive() -> None:
    base = {
        "preflight_summary_sha256": "a",
        "preflight_engine_source_sha256": "b",
        "structure_summary_sha256": "c",
        "quotes_valid_sha256": "d",
        "clean_scheduled_rows_sha256": "e",
    }
    assert module.build_cache_key(base) == module.build_cache_key(dict(reversed(list(base.items()))))
    changed = dict(base)
    changed["quotes_valid_sha256"] = "different"
    assert module.build_cache_key(base) != module.build_cache_key(changed)


def test_partition_path_is_hive_partitioned(tmp_path: Path) -> None:
    assert module.partition_path(tmp_path, 2024) == (
        tmp_path / "parquet" / "outcomes" / "decision_year=2024" / "part-00000.parquet"
    )
    with pytest.raises(ValueError):
        module.partition_path(tmp_path, 12)


def test_checkpoint_round_trip(tmp_path: Path) -> None:
    checkpoint = module.load_or_initialize_checkpoint(
        cache_root=tmp_path,
        cache_key="abc",
        input_contract={"x": 1},
        policy_contract={"policy_id": "p"},
    )
    assert checkpoint["cache_key"] == "abc"
    reloaded = module.load_or_initialize_checkpoint(
        cache_root=tmp_path,
        cache_key="abc",
        input_contract={"x": 1},
        policy_contract={"policy_id": "p"},
    )
    assert reloaded["cache_key"] == "abc"
    with pytest.raises(ValueError):
        module.load_or_initialize_checkpoint(
            cache_root=tmp_path,
            cache_key="different",
            input_contract={"x": 1},
            policy_contract={"policy_id": "p"},
        )


def test_partition_entry_validation_uses_count_bytes_and_hash(tmp_path: Path) -> None:
    file_path = module.partition_path(tmp_path, 2023)
    file_path.parent.mkdir(parents=True)
    file_path.write_bytes(b"fixture")
    entry = {
        "state": "complete",
        "relative_path": str(file_path.relative_to(tmp_path)),
        "row_count": 7,
        "bytes": file_path.stat().st_size,
        "sha256": module.preflight.sha256(file_path),
    }
    assert module.partition_entry_is_valid(tmp_path, entry, 7)
    assert not module.partition_entry_is_valid(tmp_path, entry, 8)
    entry["sha256"] = "bad"
    assert not module.partition_entry_is_valid(tmp_path, entry, 7)


def test_scope_table_drop_order_starts_with_derived_table() -> None:
    names = module.scope_table_names("x")
    assert names[0] == "x_planning_outcomes"
    assert names[-1] == "x_structures"
    assert len(names) == len(set(names)) == 7


def test_build_readiness_checks_accepts_exact_contract() -> None:
    metrics = {
        "source_structure_row_count": module.preflight.EXPECTED_STRUCTURES,
        "source_leg_row_count": module.preflight.EXPECTED_LEGS,
        "source_current_control_count": module.preflight.EXPECTED_CONTROLS,
        "materialized_row_count": module.preflight.EXPECTED_STRUCTURES,
        "unique_structure_id_count": module.preflight.EXPECTED_STRUCTURES,
        "missing_source_structure_id_count": 0,
        "excess_materialized_structure_id_count": 0,
        "materialized_current_control_count": module.preflight.EXPECTED_CONTROLS,
        "same_expiration_structure_count": module.EXPECTED_SAME_EXPIRATION,
        "multi_expiration_contract_only_count": module.EXPECTED_MULTI_EXPIRATION,
        "complete_outcome_count": 1,
        "complete_invalid_economics_count": 0,
        "complete_selected_before_target_count": 0,
        "complete_selected_after_expiration_count": 0,
        "baseline_row_count": module.EXPECTED_BASELINE_ROWS,
        "baseline_complete_count": module.EXPECTED_BASELINE_COMPLETE,
        "baseline_missing_common_date_count": module.EXPECTED_BASELINE_MISSING_COMMON_DATE,
        "baseline_overlap_count": module.EXPECTED_BASELINE_ROWS,
        "control_mismatch_count": 0,
        "partition_rows_exact": True,
    }
    checks = module.build_readiness_checks(metrics)
    assert checks
    assert all(checks.values())


def test_build_readiness_checks_rejects_duplicate_materialization() -> None:
    metrics = {
        "source_structure_row_count": module.preflight.EXPECTED_STRUCTURES,
        "source_leg_row_count": module.preflight.EXPECTED_LEGS,
        "source_current_control_count": module.preflight.EXPECTED_CONTROLS,
        "materialized_row_count": module.preflight.EXPECTED_STRUCTURES,
        "unique_structure_id_count": module.preflight.EXPECTED_STRUCTURES - 1,
        "missing_source_structure_id_count": 0,
        "excess_materialized_structure_id_count": 0,
        "materialized_current_control_count": module.preflight.EXPECTED_CONTROLS,
        "same_expiration_structure_count": module.EXPECTED_SAME_EXPIRATION,
        "multi_expiration_contract_only_count": module.EXPECTED_MULTI_EXPIRATION,
        "complete_outcome_count": 1,
        "complete_invalid_economics_count": 0,
        "complete_selected_before_target_count": 0,
        "complete_selected_after_expiration_count": 0,
        "baseline_row_count": module.EXPECTED_BASELINE_ROWS,
        "baseline_complete_count": module.EXPECTED_BASELINE_COMPLETE,
        "baseline_missing_common_date_count": module.EXPECTED_BASELINE_MISSING_COMMON_DATE,
        "baseline_overlap_count": module.EXPECTED_BASELINE_ROWS,
        "control_mismatch_count": 0,
        "partition_rows_exact": True,
    }
    checks = module.build_readiness_checks(metrics)
    assert not checks["materialized_ids_unique"]


def test_discover_ready_preflight_summary(tmp_path: Path) -> None:
    path = tmp_path / "artifacts" / "asop" / "run" / "o" / "signalforge_all_structure_bulk_outcome_parity_preflight_summary.json"
    path.parent.mkdir(parents=True)
    payload = {
        "is_ready": True,
        "blocker_count": 0,
        "checks": {"bulk_control_parity_exact": True},
        "source_counts": {
            "structure_row_count": module.preflight.EXPECTED_STRUCTURES,
            "leg_row_count": module.preflight.EXPECTED_LEGS,
            "current_control_count": module.preflight.EXPECTED_CONTROLS,
            "same_expiration_structure_count": module.EXPECTED_SAME_EXPIRATION,
            "multi_expiration_contract_only_count": module.EXPECTED_MULTI_EXPIRATION,
        },
        "baseline": {"row_count": module.EXPECTED_BASELINE_ROWS, "mismatch_count": 0},
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    selected, summary = module.discover_ready_preflight_summary(tmp_path)
    assert selected == path
    assert summary["is_ready"] is True


def test_discover_ready_preflight_summary_rejects_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "artifacts" / "asop" / "run" / "o" / "signalforge_all_structure_bulk_outcome_parity_preflight_summary.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "is_ready": True,
                "blocker_count": 0,
                "checks": {"bulk_control_parity_exact": False},
                "source_counts": {},
                "baseline": {},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(FileNotFoundError):
        module.discover_ready_preflight_summary(tmp_path)
