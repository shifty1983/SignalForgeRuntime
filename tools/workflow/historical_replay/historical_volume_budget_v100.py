"""Whole-volume free-space floor checks for resumable historical replay."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any


GIB = 1024 ** 3
DEFAULT_MINIMUM_FREE_BYTES = 75 * GIB
SCHEMA = "signalforge_historical_volume_floor_state_v101"


class VolumeBudgetExceeded(RuntimeError):
    """A bounded operation cannot safely begin or continue above the floor."""


def volume_root(path: Path) -> Path:
    resolved = Path(path).resolve()
    drive = resolved.drive
    if not drive:
        raise VolumeBudgetExceeded("VOLUME_BUDGET_REQUIRES_DRIVE_PATH")
    return Path(drive + "\\")


def capture(path: Path, minimum_free_bytes: int = DEFAULT_MINIMUM_FREE_BYTES) -> dict[str, Any]:
    if minimum_free_bytes != DEFAULT_MINIMUM_FREE_BYTES:
        raise VolumeBudgetExceeded("MINIMUM_FREE_FLOOR_MUST_REMAIN_75_GIB")
    root = volume_root(path)
    usage = shutil.disk_usage(root)
    return {
        "schema": SCHEMA,
        "volume_root": str(root),
        "baseline_total_bytes": usage.total,
        "baseline_free_bytes": usage.free,
        "minimum_free_bytes": minimum_free_bytes,
        "peak_free_space_loss_bytes": 0,
        "peak_free_bytes": usage.free,
        "last_free_bytes": usage.free,
        "last_operation": "CAMPAIGN_LAUNCH_BASELINE",
        "strict_os_quota": False,
        "enforcement_limitation": "Reviewed Stage 02-13 producers write through pathlib.Path.open beneath the owned engine root; the controller routes those writes through an atomic chunk writer that checks the 75 GiB floor plus a 16 MiB margin before each 4 MiB-or-smaller chunk. Archive and rehydration pipelines also check bounded chunks, and the controller reserves the conservative per-date peak before starting a date. The guard does not install a Windows volume quota or serialize unrelated applications: an external process can consume free space between a check and a write, or an unreviewed producer using direct Win32/builtins I/O can bypass this process-local guard. Such an I/O route must be guarded before it is used for Stage 02-13 output.",
    }


def check(state: dict[str, Any], path: Path, *, operation: str,
          reserve_bytes: int = 0) -> dict[str, Any]:
    if state.get("schema") != SCHEMA:
        raise VolumeBudgetExceeded("VOLUME_BUDGET_STATE_INVALID")
    expected_root = Path(state.get("volume_root", "")).resolve()
    actual_root = volume_root(path).resolve()
    if expected_root != actual_root:
        raise VolumeBudgetExceeded("VOLUME_BUDGET_VOLUME_IDENTITY_CHANGED")
    if reserve_bytes < 0:
        raise VolumeBudgetExceeded("VOLUME_BUDGET_RESERVATION_INVALID")
    usage = shutil.disk_usage(actual_root)
    baseline = int(state["baseline_free_bytes"])
    observed_growth = max(0, baseline - usage.free)
    peak_growth = max(int(state.get("peak_free_space_loss_bytes", 0)), observed_growth)
    state.update({
        "peak_free_space_loss_bytes": peak_growth,
        "peak_free_bytes": min(int(state.get("peak_free_bytes", baseline)), usage.free),
        "last_free_bytes": usage.free,
        "last_operation": operation,
        "current_growth_bytes": observed_growth,
        "last_reservation_bytes": reserve_bytes,
    })
    if usage.free - reserve_bytes < int(state["minimum_free_bytes"]):
        state["last_check_status"] = "STORAGE_PAUSED_MINIMUM_FREE_FLOOR"
        raise VolumeBudgetExceeded("MINIMUM_VOLUME_FREE_SPACE_FLOOR_RESERVATION_UNAVAILABLE")
    state["last_check_status"] = "ABOVE_MINIMUM_FREE_FLOOR"
    state["projected_free_after_reservation_bytes"] = usage.free - reserve_bytes
    return dict(state)
