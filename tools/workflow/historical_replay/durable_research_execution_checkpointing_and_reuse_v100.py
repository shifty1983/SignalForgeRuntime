"""Durable, economic-result-neutral execution primitives for research runs."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("utf-8")


def semantic_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    payload = canonical_bytes(value)
    last_error = None
    try:
        with temp.open("wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(8):
            try:
                os.replace(temp, path)
                return
            except PermissionError as error:
                last_error = error
                if attempt == 7:
                    raise
                time.sleep(0.05 * (attempt + 1))
            except OSError as error:
                if getattr(error, "winerror", None) != 5:
                    raise
                last_error = error
                if attempt == 7:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        if temp.exists():
            temp.unlink()


def atomic_heartbeat_write(path: Path, value: Any) -> None:
    """Durable heartbeat promotion with bounded Windows replacement retry."""
    _atomic_write(path, value)


@dataclass(frozen=True)
class UnitIdentity:
    experiment_id: str
    experiment_version: str
    variant_id: str
    fold_id: str
    experiment_spec_sha256: str
    fold_sha256: str
    target_sha256: str
    feature_spec_sha256: str
    preprocessing_sha256: str
    seed: int

    def key(self) -> str:
        return semantic_sha256(asdict(self))


@dataclass
class UnitTiming:
    preprocessing_seconds: float = 0.0
    fitting_seconds: float = 0.0
    calibration_seconds: float = 0.0
    evaluation_seconds: float = 0.0
    serialization_seconds: float = 0.0
    estimator_fit_count: int = 0


class BoundedImmutableCache:
    """Bounded LRU cache; callers provide already immutable values."""

    def __init__(self, max_entries: int = 256, max_bytes: int = 256 * 1024 * 1024):
        if max_entries < 1 or max_bytes < 1:
            raise ValueError("cache bounds must be positive")
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._items: OrderedDict[str, tuple[Any, int]] = OrderedDict()
        self._bytes = 0

    @property
    def bytes_used(self) -> int:
        return self._bytes

    def get(self, key: str) -> Any | None:
        item = self._items.get(key)
        if item is None:
            return None
        self._items.move_to_end(key)
        return item[0]

    def put(self, key: str, value: Any, size_bytes: int) -> None:
        if size_bytes < 0 or size_bytes > self.max_bytes:
            raise ValueError("cache item exceeds configured bound")
        old = self._items.pop(key, None)
        if old is not None:
            self._bytes -= old[1]
        self._items[key] = (value, size_bytes)
        self._bytes += size_bytes
        while len(self._items) > self.max_entries or self._bytes > self.max_bytes:
            _, (_, removed_size) = self._items.popitem(last=False)
            self._bytes -= removed_size


class CheckpointStore:
    """Atomic unit checkpoints with COMPLETE markers as the authority."""

    def __init__(self, root: Path):
        self.root = root
        self.units = root / "units"
        self.units.mkdir(parents=True, exist_ok=True)

    def _paths(self, identity: UnitIdentity) -> tuple[Path, Path]:
        key = identity.key()
        return self.units / f"{key}.json", self.units / f"{key}.COMPLETE.json"

    def complete(self, identity: UnitIdentity) -> dict[str, Any] | None:
        artifact, marker = self._paths(identity)
        if not marker.exists() or not artifact.exists():
            return None
        marker_value = json.loads(marker.read_text(encoding="utf-8"))
        if marker_value.get("status") != "COMPLETE":
            return None
        if marker_value.get("artifact_sha256") != file_sha256(artifact):
            return None
        return json.loads(artifact.read_text(encoding="utf-8"))

    def promote(self, identity: UnitIdentity, payload: dict[str, Any], timing: UnitTiming) -> None:
        artifact, marker = self._paths(identity)
        artifact.parent.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        temp = artifact.with_name(artifact.name + ".tmp")
        temp.write_bytes(canonical_bytes({"identity": asdict(identity), "payload": payload, "timing": asdict(timing)}))
        parsed = json.loads(temp.read_text(encoding="utf-8"))
        if parsed["identity"] != asdict(identity) or parsed["payload"] != payload:
            raise ValueError("checkpoint validation failed")
        os.replace(temp, artifact)
        _atomic_write(marker, {"status": "COMPLETE", "unit_key": identity.key(), "artifact_sha256": file_sha256(artifact)})
        timing.serialization_seconds += time.perf_counter() - started

    def completed_count(self) -> int:
        return sum(1 for _ in self.units.glob("*.COMPLETE.json"))

    def tmp_count(self) -> int:
        return sum(1 for _ in self.units.glob("*.tmp"))


class ProgressManifest:
    def __init__(self, path: Path, total_units: int):
        self.path = path
        self.total_units = total_units
        self.started = time.perf_counter()
        self.unit_seconds: list[float] = []

    def write(self, complete_units: int, active_unit: str | None, failed_units: int, estimator_fits_complete: int, estimator_fits_remaining: int) -> None:
        recent = self.unit_seconds[-1] if self.unit_seconds else None
        median = sorted(self.unit_seconds)[len(self.unit_seconds) // 2] if self.unit_seconds else None
        remaining = None if median is None else max(0, self.total_units - complete_units) * median
        _atomic_write(self.path, {
            "total_planned_units": self.total_units,
            "complete_units": complete_units,
            "active_unit": active_unit,
            "failed_units": failed_units,
            "elapsed_seconds": time.perf_counter() - self.started,
            "median_unit_runtime_seconds": median,
            "recent_unit_runtime_seconds": recent,
            "estimated_remaining_runtime_seconds": remaining,
            "estimator_fits_complete": estimator_fits_complete,
            "estimator_fits_remaining": estimator_fits_remaining,
        })


class DurableWorker:
    """PID/heartbeat/log contract for a detached caller."""

    def __init__(self, root: Path, run_id: str):
        self.root = root
        self.run_id = run_id
        self.pid_path = root / "worker.pid"
        self.heartbeat_path = root / "heartbeat.json"
        self.stdout_path = root / "stdout.log"
        self.stderr_path = root / "stderr.log"

    def duplicate(self) -> bool:
        if not self.pid_path.exists():
            return False
        try:
            pid = int(self.pid_path.read_text(encoding="ascii").strip())
            os.kill(pid, 0)
            return True
        except (OSError, ValueError):
            return False

    def heartbeat(self, state: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.pid_path.write_text(str(os.getpid()), encoding="ascii")
        _atomic_write(self.heartbeat_path, {"run_id": self.run_id, "pid": os.getpid(), "state": state, "timestamp_utc": datetime.now(timezone.utc).isoformat()})

    def close(self) -> None:
        if self.pid_path.exists() and self.pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
            self.pid_path.unlink()


def run_unit(store: CheckpointStore, progress: ProgressManifest, identity: UnitIdentity, producer: Callable[[], dict[str, Any]], estimator_fits: int) -> tuple[bool, dict[str, Any]]:
    existing = store.complete(identity)
    if existing is not None:
        return True, existing
    started = time.perf_counter()
    progress.write(store.completed_count(), identity.variant_id + "/" + identity.fold_id, 0, 0, estimator_fits)
    timing = UnitTiming(preprocessing_seconds=0.0, fitting_seconds=0.0, evaluation_seconds=time.perf_counter() - started, estimator_fit_count=estimator_fits)
    payload = producer()
    store.promote(identity, payload, timing)
    progress.unit_seconds.append(time.perf_counter() - started)
    progress.write(store.completed_count(), None, 0, store.completed_count() * estimator_fits, max(0, progress.total_units - store.completed_count()) * estimator_fits)
    return False, payload


__all__ = ["BoundedImmutableCache", "CheckpointStore", "DurableWorker", "ProgressManifest", "UnitIdentity", "UnitTiming", "atomic_heartbeat_write", "canonical_bytes", "file_sha256", "run_unit", "semantic_sha256"]
