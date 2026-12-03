"""Chunk-buffered successor for the atomic, volume-guarded stage writer.

This version preserves v101 intent and recovery records while coalescing small
text/binary writes before checking the volume floor and writing to the pending
file. It is intentionally not wired into the active campaign controller.
"""
from __future__ import annotations

import codecs
import contextvars
import os
from pathlib import Path
import threading
from typing import Any, Callable

from tools.workflow.historical_replay import guarded_stage_output_writer_v101 as v101


SCHEMA = v101.SCHEMA
PENDING_DIRNAME = v101.PENDING_DIRNAME
CHUNK_BYTES = v101.CHUNK_BYTES
CHECK_MARGIN_BYTES = v101.CHECK_MARGIN_BYTES
MAX_PENDING_PATH_CHARS = v101.MAX_PENDING_PATH_CHARS
SHORT_ID_HEX_CHARS = v101.SHORT_ID_HEX_CHARS
StoragePendingRecoveryError = v101.StoragePendingRecoveryError

_ORIGINAL_PATH_OPEN = v101._ORIGINAL_PATH_OPEN
_ACTIVE_CONTEXT: contextvars.ContextVar[tuple[Path, Callable[..., Any]] | None] = v101._ACTIVE_CONTEXT
_PATCH_LOCK = v101._PATCH_LOCK


class _BufferedGuardedAtomicFile(v101._GuardedAtomicFile):
    """v101 atomic intent protocol with bounded buffering across write calls."""

    def __init__(self, target: Path, mode: str, buffering: int, encoding: str | None,
                 errors: str | None, newline: str | None, root: Path,
                 guard: Callable[..., Any]):
        super().__init__(target, mode, buffering, encoding, errors, newline, root, guard)
        text_stream = self._stream
        self._text_mode = "b" not in mode
        self._line_buffering = bool(getattr(text_stream, "line_buffering", False))
        self._newline = newline
        self._write_newline = os.linesep if newline is None else (None if newline == "" else newline)
        self._effective_encoding = getattr(text_stream, "encoding", None) or encoding or "utf-8"
        self._effective_errors = getattr(text_stream, "errors", None) or errors or "strict"
        text_stream.close()
        binary_buffering = -1 if buffering == 1 else buffering
        self._stream = _ORIGINAL_PATH_OPEN(self.pending, "wb", buffering=binary_buffering)
        self._buffer = bytearray()
        self._encoder = (
            codecs.getincrementalencoder(self._effective_encoding)(self._effective_errors)
            if self._text_mode else None
        )
        # Exposed for focused qualification and diagnostics; no I/O counters are
        # persisted into stage outputs or campaign evidence.
        self.io_metrics = {
            "producer_write_calls": 0,
            "capacity_check_calls": 0,
            "physical_chunk_write_calls": 0,
            "physical_flush_calls": 0,
            "physical_bytes_written": 0,
        }

    def _commit_chunk(self, data: bytes) -> None:
        if not data:
            return
        v101._call_guard(self.guard, "STAGE_OUTPUT_CHUNK:" + self.identity, len(data))
        self.io_metrics["capacity_check_calls"] += 1
        try:
            written = self._stream.write(data)
            self.io_metrics["physical_chunk_write_calls"] += 1
            if written != len(data):
                raise OSError("SHORT_STAGE_OUTPUT_WRITE")
            self._stream.flush()
            self.io_metrics["physical_flush_calls"] += 1
            self.io_metrics["physical_bytes_written"] += written
        except OSError as exc:
            if v101._disk_full(exc):
                raise v101._volume_pause("STORAGE_PAUSED_STAGE_OUTPUT_DISK_FULL") from exc
            raise

    def _append_encoded(self, data: bytes) -> None:
        view = memoryview(data)
        for offset in range(0, view.nbytes, CHUNK_BYTES):
            self._buffer.extend(view[offset:offset + CHUNK_BYTES])
            while len(self._buffer) >= CHUNK_BYTES:
                chunk = bytes(self._buffer[:CHUNK_BYTES])
                del self._buffer[:CHUNK_BYTES]
                self._commit_chunk(chunk)

    def write(self, data: str | bytes) -> int:
        if self._closed:
            raise ValueError("write to closed guarded output")
        self.io_metrics["producer_write_calls"] += 1
        if isinstance(data, str):
            if not self._text_mode:
                raise TypeError("write() argument must be a bytes-like object, not 'str'")
            char_step = max(1, CHUNK_BYTES // 4)
            for offset in range(0, len(data), char_step):
                piece = data[offset:offset + char_step]
                if self._write_newline not in {None, "\n"}:
                    piece = piece.replace("\n", self._write_newline)
                self._append_encoded(self._encoder.encode(piece, final=False))
            if self._line_buffering and "\n" in data:
                self.flush()
            return len(data)

        if self._text_mode:
            raise TypeError("write() argument must be str, not bytes")
        try:
            view = memoryview(data)
        except TypeError as exc:
            raise TypeError("write() argument must be str or a binary buffer") from exc
        if not view.c_contiguous:
            raise TypeError("write() binary buffer must be C-contiguous")
        view = view.cast("B")
        self._append_encoded(view)
        return view.nbytes

    def flush(self) -> None:
        if self._text_mode:
            self._append_encoded(self._encoder.encode("", final=False))
        if self._buffer:
            chunk = bytes(self._buffer)
            self._buffer.clear()
            self._commit_chunk(chunk)
        self._stream.flush()
        self.io_metrics["physical_flush_calls"] += 1

    def close(self) -> None:
        if self._closed:
            return
        try:
            if self._text_mode:
                self._append_encoded(self._encoder.encode("", final=True))
            while self._buffer:
                chunk = bytes(self._buffer[:CHUNK_BYTES])
                del self._buffer[:CHUNK_BYTES]
                self._commit_chunk(chunk)
            super().close()
        except BaseException:
            # A final partial chunk can be paused at close(), after producer
            # writes have returned. Close the pending handle before returning
            # control so Windows recovery can reconcile the WRITING intent.
            self.abort()
            raise

    def abort(self) -> None:
        # Bytes still in memory are intentionally discarded. Only complete
        # guarded chunks may exist in the WRITING pending file; v101 recovery
        # recognizes the shared intent schema and truncates/restarts it safely.
        self._buffer.clear()
        try:
            if not getattr(self._stream, "closed", False):
                self._stream.close()
        finally:
            self._closed = True

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.close()
        else:
            self.abort()
        return False


def _guarded_open(path: Path, mode="r", buffering=-1, encoding=None, errors=None, newline=None):
    active = _ACTIVE_CONTEXT.get()
    if active is not None and any(flag in mode for flag in ("w", "x", "a", "+")):
        root, guard = active
        resolved = Path(path).absolute()
        try:
            resolved.resolve(strict=False).relative_to(root)
        except ValueError:
            return _ORIGINAL_PATH_OPEN(path, mode, buffering=buffering,
                                       encoding=encoding, errors=errors, newline=newline)
        return _BufferedGuardedAtomicFile(Path(path), mode, buffering, encoding, errors,
                                          newline, root, guard)
    return _ORIGINAL_PATH_OPEN(path, mode, buffering=buffering,
                               encoding=encoding, errors=errors, newline=newline)


class guarded_stage_output_writes:
    """Intercept writes under one owned engine root, preserving v101 recovery."""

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
    """Use the byte-compatible v101 pending intent recovery procedure."""
    return v101.recover_pending_outputs(engine_root)


__all__ = [
    "CHUNK_BYTES", "CHECK_MARGIN_BYTES", "PENDING_DIRNAME",
    "StoragePendingRecoveryError", "guarded_stage_output_writes",
    "recover_pending_outputs",
]
