"""Chunk-guarded, transactional writes for date-owned historical stage outputs."""
from __future__ import annotations

import contextvars
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
from typing import Any, Callable


SCHEMA = "signalforge_guarded_stage_output_intent_v101"
PENDING_DIRNAME = ".storage_pending_v101"
CHUNK_BYTES = 4 * 1024 * 1024
CHECK_MARGIN_BYTES = 64 * 1024 * 1024
MAX_PENDING_PATH_CHARS = 240
SHORT_ID_HEX_CHARS = 24
_ORIGINAL_PATH_OPEN = Path.open
_ACTIVE_CONTEXT: contextvars.ContextVar[tuple[Path, Callable[..., Any]] | None] = contextvars.ContextVar(
    "signalforge_guarded_stage_output_context", default=None
)
_PATCH_LOCK = threading.RLock()
_REPLACE_RETRY_DELAYS_SECONDS = (0.05, 0.1, 0.2, 0.4)


class StoragePendingRecoveryError(RuntimeError):
    pass


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_path(path: Path, root: Path) -> Path:
    path = Path(path).absolute()
    root = Path(root).resolve()
    try:
        path.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise StoragePendingRecoveryError("STAGE_OUTPUT_ESCAPES_OWNED_ENGINE_ROOT") from exc
    for parent in (path, *path.parents):
        if parent.exists() and (parent.is_symlink() or getattr(parent.lstat(), "st_file_attributes", 0) & 0x400):
            raise StoragePendingRecoveryError("STAGE_OUTPUT_REPARSE_POINT_PROHIBITED")
        if parent == root:
            break
    return path


def _call_guard(guard: Callable[..., Any], operation: str, reserve_bytes: int) -> None:
    guard(operation, reserve_bytes=reserve_bytes + CHECK_MARGIN_BYTES)


def _file_identity(path: Path) -> dict[str, Any] | None:
    path = Path(path)
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(metadata.st_mode):
        raise StoragePendingRecoveryError("STAGE_OUTPUT_REPLACE_IDENTITY_INVALID:" + str(path))
    if not stat.S_ISREG(metadata.st_mode):
        raise StoragePendingRecoveryError("STAGE_OUTPUT_REPLACE_IDENTITY_INVALID:" + str(path))
    return {"bytes": metadata.st_size, "sha256": _sha(path)}


def _identity_from_bytes(data: bytes) -> dict[str, Any]:
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _retryable_windows_io(exc: OSError) -> bool:
    return os.name == "nt" and getattr(exc, "winerror", None) in {5, 32}


def _windows_file_identity(path: Path) -> dict[str, Any] | None:
    for attempt in range(len(_REPLACE_RETRY_DELAYS_SECONDS) + 1):
        try:
            return _file_identity(path)
        except OSError as exc:
            if not _retryable_windows_io(exc) or attempt >= len(_REPLACE_RETRY_DELAYS_SECONDS):
                raise
            time.sleep(_REPLACE_RETRY_DELAYS_SECONDS[attempt])
    raise AssertionError("unreachable bounded identity retry state")


def _read_bytes_windows(path: Path) -> bytes:
    for attempt in range(len(_REPLACE_RETRY_DELAYS_SECONDS) + 1):
        try:
            with _ORIGINAL_PATH_OPEN(path, "rb") as stream:
                return stream.read()
        except OSError as exc:
            if not _retryable_windows_io(exc) or attempt >= len(_REPLACE_RETRY_DELAYS_SECONDS):
                raise
            time.sleep(_REPLACE_RETRY_DELAYS_SECONDS[attempt])
    raise AssertionError("unreachable bounded read retry state")


def _windows_replace(source: Path, destination: Path, *,
                    expected_source: dict[str, Any],
                    expected_destination: dict[str, Any] | None) -> int:
    """Retry only transient Windows sharing/access failures and revalidate both names."""
    source = Path(source)
    destination = Path(destination)
    for attempt in range(len(_REPLACE_RETRY_DELAYS_SECONDS) + 1):
        source_identity = _windows_file_identity(source)
        destination_identity = _windows_file_identity(destination)
        if source_identity != expected_source:
            raise StoragePendingRecoveryError("STAGE_OUTPUT_REPLACE_SOURCE_CHANGED:" + str(source))
        if destination_identity != expected_destination:
            raise StoragePendingRecoveryError("STAGE_OUTPUT_REPLACE_DESTINATION_CHANGED:" + str(destination))
        try:
            os.replace(source, destination)
            return attempt + 1
        except OSError as exc:
            if not _retryable_windows_io(exc) or attempt >= len(_REPLACE_RETRY_DELAYS_SECONDS):
                raise
            delay = _REPLACE_RETRY_DELAYS_SECONDS[attempt]
            if (_windows_file_identity(source) != expected_source or
                    _windows_file_identity(destination) != expected_destination):
                raise StoragePendingRecoveryError("STAGE_OUTPUT_REPLACE_IDENTITIES_CHANGED_DURING_RETRY") from exc
            time.sleep(delay)


def _windows_unlink(path: Path, *, expected_identity: dict[str, Any], missing_ok: bool = False) -> int:
    """Remove one exact journal or pending file under bounded Windows sharing retries."""
    path = Path(path)
    for attempt in range(len(_REPLACE_RETRY_DELAYS_SECONDS) + 1):
        current = _windows_file_identity(path)
        if current is None:
            if missing_ok:
                return attempt + 1
            raise StoragePendingRecoveryError("STAGE_OUTPUT_UNLINK_SOURCE_MISSING:" + str(path))
        if current != expected_identity:
            raise StoragePendingRecoveryError("STAGE_OUTPUT_UNLINK_IDENTITY_CHANGED:" + str(path))
        try:
            path.unlink()
            return attempt + 1
        except OSError as exc:
            if not _retryable_windows_io(exc) or attempt >= len(_REPLACE_RETRY_DELAYS_SECONDS):
                raise
            # The next cycle re-reads and hashes the path before retrying unlink.
            time.sleep(_REPLACE_RETRY_DELAYS_SECONDS[attempt])
    raise AssertionError("unreachable bounded unlink retry state")


def _disk_full(exc: OSError) -> bool:
    return getattr(exc, "winerror", None) == 112 or getattr(exc, "errno", None) in {28, 112}


def _atomic_intent(path: Path, payload: dict[str, Any], guard: Callable[..., Any]) -> dict[str, Any]:
    _call_guard(guard, "STAGE_OUTPUT_INTENT:" + path.name, 64 * 1024)
    # The owned engine root may be deep under artifacts/current_run. Create the
    # parent at the publication boundary as well as at writer initialization so
    # a recoverable retry cannot depend on an earlier mkdir side effect.
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    if temporary.exists():
        raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_TEMP_ALREADY_EXISTS:" + str(temporary))
    previous_intent = _windows_file_identity(path)
    data = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    with _ORIGINAL_PATH_OPEN(temporary, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    expected_intent = _identity_from_bytes(data)
    _windows_replace(temporary, path, expected_source=expected_intent,
                     expected_destination=previous_intent)
    return expected_intent


def _pending_paths(pending_root: Path, identity: str) -> tuple[Path, Path]:
    """Choose deterministic intent/data names that remain Windows-safe.

    The full SHA-256 remains in every intent and is checked on recovery. A
    shortened filename is used only when the full temporary path would exceed
    the conservative Windows path budget; a prefix collision fails closed
    because the stored full identity will not match.
    """
    full_pending = pending_root / (identity + ".pending")
    full_intent = pending_root / (identity + ".intent.json")
    full_temporary = full_intent.with_name(full_intent.name + ".tmp")
    if max(len(str(full_pending)), len(str(full_temporary))) <= MAX_PENDING_PATH_CHARS:
        return full_pending, full_intent
    token = identity[:SHORT_ID_HEX_CHARS]
    return pending_root / (token + ".pending"), pending_root / (token + ".intent.json")


class _GuardedAtomicFile:
    def __init__(self, target: Path, mode: str, buffering: int, encoding: str | None,
                 errors: str | None, newline: str | None, root: Path,
                 guard: Callable[..., Any]):
        self.target = _safe_path(target, root)
        if "a" in mode or "+" in mode or not ("w" in mode or "x" in mode):
            raise StoragePendingRecoveryError("STAGE_OUTPUT_WRITE_MODE_UNSUPPORTED:" + mode)
        if "x" in mode and self.target.exists():
            raise FileExistsError(str(self.target))
        self.root = root.resolve()
        self.guard = guard
        self.mode = mode
        self.encoding = encoding or "utf-8"
        self.errors = errors or "strict"
        relative = self.target.relative_to(self.root).as_posix()
        self.identity = hashlib.sha256(relative.encode("utf-8")).hexdigest()
        self.pending_root = self.root / PENDING_DIRNAME
        _call_guard(guard, "STAGE_OUTPUT_PENDING_DIRECTORY:" + self.identity, CHECK_MARGIN_BYTES)
        self.pending_root.mkdir(parents=True, exist_ok=True)
        self.pending, self.intent_path = _pending_paths(self.pending_root, self.identity)
        self._previous = self._identity(self.target)
        self._recover_prior_for_same_target()
        _call_guard(self.guard, "STAGE_OUTPUT_OPEN:" + relative, CHECK_MARGIN_BYTES)
        intent = {"schema": SCHEMA, "target": str(self.target), "target_relative": relative,
                  "pending": str(self.pending), "identity": self.identity,
                  "state": "WRITING", "previous_target": self._previous,
                  "created_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()}
        try:
            _atomic_intent(self.intent_path, intent, self.guard)
            open_mode = mode.replace("x", "w")
            self._stream = _ORIGINAL_PATH_OPEN(self.pending, open_mode, buffering=buffering,
                                               encoding=encoding, errors=errors, newline=newline)
        except OSError as exc:
            if _disk_full(exc):
                raise _volume_pause("STORAGE_PAUSED_STAGE_OUTPUT_OPEN_DISK_FULL") from exc
            raise
        self._closed = False
        self._failed = False

    @staticmethod
    def _identity(path: Path) -> dict[str, Any] | None:
        return _windows_file_identity(path)

    def _recover_prior_for_same_target(self) -> None:
        full_pending = self.pending_root / (self.identity + ".pending")
        full_intent = self.pending_root / (self.identity + ".intent.json")
        compact_token = self.identity[:SHORT_ID_HEX_CHARS]
        compact_pending = self.pending_root / (compact_token + ".pending")
        compact_intent = self.pending_root / (compact_token + ".intent.json")
        existing_intents = [path for path in {full_intent, compact_intent} if path.exists()]
        if len(existing_intents) > 1:
            raise StoragePendingRecoveryError("DUPLICATE_STAGE_OUTPUT_INTENTS_FOR_TARGET")
        if existing_intents:
            self.intent_path = existing_intents[0]
            self.pending = full_pending if self.intent_path == full_intent else compact_pending
        elif full_pending.exists() or compact_pending.exists():
            raise StoragePendingRecoveryError("ORPHAN_STAGE_OUTPUT_PENDING_FILE")
        if not self.intent_path.exists():
            return
        try:
            intent_bytes = _read_bytes_windows(self.intent_path)
            intent = json.loads(intent_bytes.decode("utf-8"))
        except Exception as exc:
            raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_CORRUPT") from exc
        if (intent.get("schema") != SCHEMA or intent.get("identity") != self.identity or
                Path(intent.get("target", "")).resolve() != self.target.resolve() or
                Path(intent.get("pending", "")).resolve() != self.pending.resolve()):
            raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_BINDING_MISMATCH")
        if intent.get("state") == "READY_TO_PROMOTE" and not self.pending.exists():
            expected = intent.get("new_target")
            if self._identity(self.target) == expected:
                _windows_unlink(self.intent_path, expected_identity=_identity_from_bytes(intent_bytes),
                                missing_ok=True)
                return
        if intent.get("state") not in {"WRITING", "READY_TO_PROMOTE"}:
            raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_STATE_INVALID")
        if self._identity(self.target) != intent.get("previous_target"):
            raise StoragePendingRecoveryError("STAGE_OUTPUT_PREDECESSOR_CHANGED_DURING_RECOVERY")
        # The pending file is uncommitted and owned by this exact intent. Opening
        # it in write mode below truncates it; the prior final file is untouched.

    def write(self, data: str | bytes) -> int:
        if self._closed:
            raise ValueError("write to closed guarded output")
        if isinstance(data, str):
            total = len(data)
            char_step = max(1, CHUNK_BYTES // 4)
            for offset in range(0, total, char_step):
                piece = data[offset:offset + char_step]
                encoded_size = len(piece.encode(self.encoding, self.errors))
                # TextIOWrapper performs newline translation on Windows when newline=None.
                if os.name == "nt" and getattr(self._stream, "newlines", None) is None:
                    encoded_size += piece.count("\n")
                _call_guard(self.guard, "STAGE_OUTPUT_CHUNK:" + self.identity, encoded_size)
                try:
                    self._stream.write(piece)
                    self._stream.flush()
                except OSError as exc:
                    if _disk_full(exc):
                        raise _volume_pause("STORAGE_PAUSED_STAGE_OUTPUT_DISK_FULL") from exc
                    raise
            return total

        if "b" not in self.mode:
            raise TypeError("write() argument must be str or bytes")
        try:
            view = memoryview(data)
        except TypeError as exc:
            raise TypeError("write() argument must be str or a binary buffer") from exc
        if not view.c_contiguous:
            raise TypeError("write() binary buffer must be C-contiguous")
        view = view.cast("B")
        total = view.nbytes
        for offset in range(0, total, CHUNK_BYTES):
            block = view[offset:offset + CHUNK_BYTES]
            block_bytes = block.nbytes
            _call_guard(self.guard, "STAGE_OUTPUT_CHUNK:" + self.identity, block_bytes)
            try:
                self._stream.write(block)
                self._stream.flush()
            except OSError as exc:
                if _disk_full(exc):
                    raise _volume_pause("STORAGE_PAUSED_STAGE_OUTPUT_DISK_FULL") from exc
                raise
        return total

    def writelines(self, lines) -> None:
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        self._stream.flush()

    def fileno(self) -> int:
        raise io.UnsupportedOperation("guarded output does not expose an unguarded file descriptor")

    def truncate(self, size: int | None = None):
        raise io.UnsupportedOperation("guarded output truncation is unsupported; write bounded chunks")

    def detach(self):
        raise io.UnsupportedOperation("guarded output stream detachment is unsupported")

    @property
    def name(self) -> str:
        return str(self.target)

    @property
    def closed(self) -> bool:
        return self._closed

    def __getattr__(self, name: str):
        return getattr(self._stream, name)

    def close(self) -> None:
        if self._closed:
            return
        try:
            try:
                self._stream.flush()
                os.fsync(self._stream.fileno())
                self._stream.close()
            except OSError as exc:
                if _disk_full(exc):
                    raise _volume_pause("STORAGE_PAUSED_STAGE_OUTPUT_COMMIT_DISK_FULL") from exc
                raise
            pending_identity = self._identity(self.pending)
            intent_bytes = _read_bytes_windows(self.intent_path)
            intent = json.loads(intent_bytes.decode("utf-8"))
            intent.update({"state": "READY_TO_PROMOTE", "new_target": pending_identity})
            ready_intent_identity = _atomic_intent(self.intent_path, intent, self.guard)
            if self._identity(self.target) != self._previous:
                raise StoragePendingRecoveryError("STAGE_OUTPUT_TARGET_CHANGED_BEFORE_PROMOTION")
            _call_guard(self.guard, "STAGE_OUTPUT_ATOMIC_PROMOTION:" + self.identity, CHECK_MARGIN_BYTES)
            _windows_replace(self.pending, self.target, expected_source=pending_identity,
                             expected_destination=self._previous)
            if self._identity(self.target) != pending_identity:
                raise StoragePendingRecoveryError("STAGE_OUTPUT_PROMOTION_HASH_MISMATCH")
            _windows_unlink(self.intent_path, expected_identity=ready_intent_identity, missing_ok=True)
        except Exception:
            self._failed = True
            if not self._stream.closed:
                self._stream.close()
            raise
        finally:
            self._closed = True

    def abort(self) -> None:
        if not self._closed:
            self._stream.close()
            # Keep intent + pending for deterministic, owned recovery. Never
            # touch the prior committed target.
            self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.close()
        else:
            self.abort()
        return False


def _volume_pause(message: str):
    from tools.workflow.historical_replay.historical_volume_budget_v100 import VolumeBudgetExceeded
    return VolumeBudgetExceeded(message)


def _guarded_open(path: Path, mode="r", buffering=-1, encoding=None, errors=None, newline=None):
    active = _ACTIVE_CONTEXT.get()
    if active is not None and ("w" in mode or "x" in mode or "a" in mode or "+" in mode):
        root, guard = active
        resolved = Path(path).absolute()
        try:
            resolved.resolve(strict=False).relative_to(root)
        except ValueError:
            return _ORIGINAL_PATH_OPEN(path, mode, buffering=buffering,
                                       encoding=encoding, errors=errors, newline=newline)
        return _GuardedAtomicFile(Path(path), mode, buffering, encoding, errors, newline, root, guard)
    return _ORIGINAL_PATH_OPEN(path, mode, buffering=buffering,
                               encoding=encoding, errors=errors, newline=newline)


class guarded_stage_output_writes:
    """Intercept Path write opens only under one owned engine root in this context."""

    def __init__(self, engine_root: Path, storage_guard: Callable[..., Any]):
        self.root = Path(engine_root).resolve()
        self.guard = storage_guard
        self._token = None

    def __enter__(self):
        _PATCH_LOCK.acquire()
        self._token = _ACTIVE_CONTEXT.set((self.root, self.guard))
        self._original_context_open = Path.open
        Path.open = _guarded_open
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            Path.open = self._original_context_open
            _ACTIVE_CONTEXT.reset(self._token)
        finally:
            _PATCH_LOCK.release()
        return False


def recover_pending_outputs(engine_root: Path) -> dict[str, Any]:
    """Reconcile durable ready commits and discard only uncommitted writer temporaries."""
    root = Path(engine_root).resolve()
    pending_root = root / PENDING_DIRNAME
    if not pending_root.exists():
        return {"status": "NO_PENDING_STAGE_OUTPUTS", "removed_files": 0, "removed_bytes": 0}
    if pending_root.is_symlink() or not pending_root.is_dir():
        raise StoragePendingRecoveryError("STAGE_OUTPUT_PENDING_ROOT_INVALID")
    intents = sorted(pending_root.glob("*.intent.json"))
    known_temp = set()
    removed_files = 0
    removed_bytes = 0
    recovered_commits = 0
    for intent_path in intents:
        try:
            intent_bytes = _read_bytes_windows(intent_path)
            intent = json.loads(intent_bytes.decode("utf-8"))
        except Exception as exc:
            raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_CORRUPT:" + intent_path.name) from exc
        intent_identity = _identity_from_bytes(intent_bytes)
        intent_tmp = intent_path.with_name(intent_path.name + ".tmp")
        if intent_tmp.exists():
            if intent_tmp.is_symlink() or not intent_tmp.is_file():
                raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_TEMP_INVALID")
            try:
                intent_tmp_bytes = _read_bytes_windows(intent_tmp)
                candidate = json.loads(intent_tmp_bytes.decode("utf-8"))
            except Exception as exc:
                raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_TEMP_CORRUPT:" + intent_tmp.name) from exc
            stable_fields = ("schema", "target", "target_relative", "pending", "identity",
                             "previous_target", "created_utc")
            if (any(candidate.get(key) != intent.get(key) for key in stable_fields) or
                    candidate.get("state") != "READY_TO_PROMOTE" or
                    not isinstance(candidate.get("new_target"), dict)):
                raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_TEMP_BINDING_MISMATCH")
            candidate_target = Path(candidate.get("target", "")).resolve()
            candidate_pending = Path(candidate.get("pending", "")).resolve()
            if (candidate_target != Path(intent.get("target", "")).resolve() or
                    candidate_pending != Path(intent.get("pending", "")).resolve() or
                    _GuardedAtomicFile._identity(candidate_target) != candidate.get("previous_target") or
                    _GuardedAtomicFile._identity(candidate_pending) != candidate.get("new_target")):
                raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_TEMP_CONTENT_NOT_READY")
            _windows_replace(intent_tmp, intent_path,
                             expected_source=_identity_from_bytes(intent_tmp_bytes),
                             expected_destination=intent_identity)
            intent = candidate
            intent_identity = _identity_from_bytes(intent_tmp_bytes)
        target = Path(intent.get("target", "")).resolve()
        temporary = Path(intent.get("pending", "")).resolve()
        try:
            relative = target.relative_to(root).as_posix()
            temporary.relative_to(pending_root.resolve())
        except ValueError as exc:
            raise StoragePendingRecoveryError("STAGE_OUTPUT_RECOVERY_PATH_ESCAPE") from exc
        identity = hashlib.sha256(relative.encode("utf-8")).hexdigest()
        expected_pending_names = {identity + ".pending", identity[:SHORT_ID_HEX_CHARS] + ".pending"}
        expected_intent_names = {identity + ".intent.json", identity[:SHORT_ID_HEX_CHARS] + ".intent.json"}
        if (intent.get("schema") != SCHEMA or intent.get("identity") != identity or
                intent.get("target_relative") != relative or temporary.name not in expected_pending_names or
                intent_path.name not in expected_intent_names):
            raise StoragePendingRecoveryError("STAGE_OUTPUT_RECOVERY_BINDING_MISMATCH")
        known_temp.add(temporary)
        target_identity = _GuardedAtomicFile._identity(target)
        state = intent.get("state")
        if state == "READY_TO_PROMOTE":
            expected_new = intent.get("new_target")
            if temporary.exists():
                if temporary.is_symlink() or not temporary.is_file():
                    raise StoragePendingRecoveryError("STAGE_OUTPUT_PENDING_FILE_INVALID")
                if target_identity != intent.get("previous_target") or _windows_file_identity(temporary) != expected_new:
                    raise StoragePendingRecoveryError("STAGE_OUTPUT_RECOVERY_READY_IDENTITY_MISMATCH")
                _windows_replace(temporary, target, expected_source=expected_new,
                                 expected_destination=intent.get("previous_target"))
                target_identity = _windows_file_identity(target)
            if target_identity != expected_new:
                raise StoragePendingRecoveryError("STAGE_OUTPUT_RECOVERY_READY_TARGET_MISMATCH")
            _windows_unlink(intent_path, expected_identity=intent_identity)
            recovered_commits += 1
            continue
        if state != "WRITING":
            raise StoragePendingRecoveryError("STAGE_OUTPUT_INTENT_STATE_INVALID")
        if target_identity != intent.get("previous_target"):
            raise StoragePendingRecoveryError("STAGE_OUTPUT_RECOVERY_TARGET_CHANGED")
        if temporary.exists():
            if temporary.is_symlink() or not temporary.is_file():
                raise StoragePendingRecoveryError("STAGE_OUTPUT_PENDING_FILE_INVALID")
            temporary_identity = _windows_file_identity(temporary)
            if temporary_identity is None:
                raise StoragePendingRecoveryError("STAGE_OUTPUT_PENDING_FILE_DISAPPEARED_DURING_RECOVERY")
            removed_bytes += temporary_identity["bytes"]
            _windows_unlink(temporary, expected_identity=temporary_identity)
            removed_files += 1
        _windows_unlink(intent_path, expected_identity=intent_identity)
    for path in pending_root.iterdir():
        if path.name.endswith(".intent.json.tmp"):
            raise StoragePendingRecoveryError("STAGE_OUTPUT_ORPHAN_INTENT_TEMP:" + path.name)
        elif path.name.endswith(".pending") and path.resolve() not in known_temp:
            raise StoragePendingRecoveryError("ORPHAN_STAGE_OUTPUT_PENDING_FILE:" + path.name)
        elif path.name.endswith(".intent.json"):
            continue
        elif path.name.endswith(".pending"):
            continue
        else:
            raise StoragePendingRecoveryError("UNEXPECTED_STAGE_OUTPUT_PENDING_ARTIFACT:" + path.name)
    return {"status": "STAGE_OUTPUT_PENDING_RECOVERED", "removed_files": removed_files,
            "removed_bytes": removed_bytes, "reconciled_commits": recovered_commits}
