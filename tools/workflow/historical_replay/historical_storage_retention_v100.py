from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
import ctypes
import ctypes.wintypes as wt
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid
from typing import Any, Callable

from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as single
from tools.workflow.historical_replay import lossless_full_chain_storage_v100 as zstd_store


SCHEMA = "signalforge_lossless_historical_storage_retention_v100"
INVENTORY_SCHEMA = SCHEMA + "_inventory"
JOURNAL_SCHEMA = SCHEMA + "_journal"
POLICY_ID = "NTFS_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V100"
ELIGIBLE_SUFFIXES = {".jsonl"}
COMPRESSED_ATTRIBUTE = 0x00000800
REPARSE_POINT_ATTRIBUTE = 0x00000400
GIB = 1024**3
ZSTD_POLICY_ID = "ZSTD_LEVEL3_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V101"
ZSTD_RECEIPT_SCHEMA = "signalforge_zstd_historical_retention_receipt_v101"
ZSTD_JOURNAL_SCHEMA = "signalforge_zstd_historical_retention_journal_v101"
ZSTD_RECEIPT_NAME = "zstd_retention_receipt_v101.json"
ZSTD_JOURNAL_NAME = "zstd_retention_journal_v101.json"
ZSTD_ARCHIVE_DIR = "storage_archives_v101"
MAX_WINDOWS_PATH_CHARS = 255
SHORT_ARCHIVE_HASH_HEX = 16
ZSTD_LOCK_NAME = "zstd_retention_v101.lock"
RAW_RETIREMENT_JOURNAL_NAME = "raw_retirement_journal_v100.json"


class RetentionError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _sha(path: Path) -> str:
    return single.sha256(Path(path))


def _canonical(value: Any) -> str:
    return single.canonical_sha(value)


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".pending." + uuid.uuid4().hex[:12])
    payload = (json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with pending.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    _replace_with_bounded_retry(pending, path)


def _replace_with_bounded_retry(source: Path, destination: Path) -> None:
    for attempt in range(5):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))


def _read_bound_json(path: Path, digest_field: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise RetentionError("RETENTION_EVIDENCE_MISSING_OR_LINKED:" + str(path))
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    supplied = value.pop(digest_field, None)
    if supplied != _canonical(value):
        raise RetentionError("RETENTION_EVIDENCE_DIGEST_MISMATCH:" + str(path))
    value[digest_field] = supplied
    return value


def _win_apis() -> tuple[Any, Any, Any]:
    if os.name != "nt":
        raise RetentionError("NTFS_RETENTION_REQUIRES_WINDOWS")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_attrs = kernel.GetFileAttributesW
    get_attrs.argtypes = (wt.LPCWSTR,)
    get_attrs.restype = wt.DWORD
    get_compressed = kernel.GetCompressedFileSizeW
    get_compressed.argtypes = (wt.LPCWSTR, ctypes.POINTER(wt.DWORD))
    get_compressed.restype = wt.DWORD
    volume_path = kernel.GetVolumePathNameW
    volume_path.argtypes = (wt.LPCWSTR, wt.LPWSTR, wt.DWORD)
    volume_path.restype = wt.BOOL
    volume_info = kernel.GetVolumeInformationW
    volume_info.argtypes = (
        wt.LPCWSTR, wt.LPWSTR, wt.DWORD, ctypes.POINTER(wt.DWORD),
        ctypes.POINTER(wt.DWORD), ctypes.POINTER(wt.DWORD), wt.LPWSTR, wt.DWORD,
    )
    volume_info.restype = wt.BOOL
    return get_attrs, get_compressed, (volume_path, volume_info)


def _attributes(path: Path) -> int:
    get_attrs, _get_compressed, _volume = _win_apis()
    value = get_attrs(str(path))
    if value == 0xFFFFFFFF:
        raise RetentionError("WINDOWS_FILE_ATTRIBUTES_UNAVAILABLE:" + str(path))
    return int(value)


def allocated_bytes(path: Path) -> int:
    _get_attrs, get_compressed, _volume = _win_apis()
    high = wt.DWORD()
    ctypes.set_last_error(0)
    low = get_compressed(str(path), ctypes.byref(high))
    error = ctypes.get_last_error()
    if low == 0xFFFFFFFF and error:
        raise RetentionError(f"WINDOWS_ALLOCATED_SIZE_UNAVAILABLE:{path}:{error}")
    return (int(high.value) << 32) | int(low)


def filesystem_name(path: Path) -> str:
    volume_path, volume_info = _win_apis()[2]
    root = ctypes.create_unicode_buffer(32768)
    if not volume_path(str(path.resolve()), root, len(root)):
        raise RetentionError("VOLUME_ROOT_UNAVAILABLE:" + str(path))
    fs_name = ctypes.create_unicode_buffer(256)
    serial = wt.DWORD()
    max_component = wt.DWORD()
    flags = wt.DWORD()
    if not volume_info(root.value, None, 0, ctypes.byref(serial), ctypes.byref(max_component),
                       ctypes.byref(flags), fs_name, len(fs_name)):
        raise RetentionError("VOLUME_FILESYSTEM_UNAVAILABLE:" + str(path))
    return fs_name.value.upper()


def _process_identity(path: Path) -> tuple[int, int]:
    st = path.stat()
    return int(st.st_dev), int(st.st_ino)


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _directory_allocated(root: Path) -> int:
    identities: set[tuple[int, int]] = set()
    total = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        identity = _process_identity(path)
        if identity in identities:
            continue
        identities.add(identity)
        total += allocated_bytes(path)
    return total


def _directory_logical_bytes(root: Path) -> int:
    return sum(path.stat().st_size for path in Path(root).rglob("*") if path.is_file() and not path.is_symlink())


def _run_root_output_map(run_root: Path, expected_date: str, expected_manifest_sha256: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    run_root = Path(run_root)
    if run_root.is_symlink() or not run_root.is_dir():
        raise RetentionError("COMPLETED_RUN_ROOT_MISSING_OR_LINKED:" + str(run_root))
    run_root = run_root.resolve()
    ledger = single._read_ledger(run_root)
    if (ledger.get("decision_date") != expected_date or
            ledger.get("source_manifest_sha256") != expected_manifest_sha256 or
            ledger.get("status") != "COMPLETE_VERIFIED"):
        raise RetentionError("DATE_NOT_COMPLETE_OR_BINDING_MISMATCH:" + expected_date)
    stages = ledger.get("stages")
    if not isinstance(stages, dict) or set(stages) != {str(stage) for stage in range(2, 14)}:
        raise RetentionError("COMPLETED_STAGE_SET_INVALID:" + expected_date)
    if any(row.get("status") != "COMPLETE_VERIFIED" for row in stages.values()):
        raise RetentionError("DATE_HAS_ACTIVE_OR_INCOMPLETE_STAGE:" + expected_date)
    single._verify_completed(ledger)
    outputs: dict[str, dict[str, Any]] = {}
    for stage_text, stage in stages.items():
        for output in stage.get("outputs", []):
            p = Path(output["path"])
            if p.is_symlink():
                raise RetentionError("OUTPUT_IS_LINKED:" + str(p))
            p = p.resolve()
            try:
                p.relative_to(run_root)
            except ValueError as exc:
                raise RetentionError("OUTPUT_ESCAPES_DATE_ROOT:" + str(p)) from exc
            key = os.path.normcase(str(p))
            row = outputs.setdefault(key, {"path": str(p), "expected_sha256": output["sha256"],
                                           "logical_bytes": output["bytes"], "stages": []})
            if row["expected_sha256"] != output["sha256"] or row["logical_bytes"] != output["bytes"]:
                raise RetentionError("SHARED_OUTPUT_BINDING_CONFLICT:" + str(p))
            row["stages"].append(int(stage_text))
    return ledger, outputs


def _eligible_output_rows(run_root: Path, outputs: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    eligible: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_ids: dict[tuple[int, int], str] = {}
    for row in sorted(outputs.values(), key=lambda x: x["path"]):
        path = Path(row["path"])
        if path.suffix.lower() not in ELIGIBLE_SUFFIXES:
            skipped.append({"path": str(path), "reason": "NOT_JSONL_OUTPUT"})
            continue
        if not path.is_file() or path.is_symlink():
            raise RetentionError("OUTPUT_MISSING_OR_LINKED:" + str(path))
        attrs = _attributes(path)
        if attrs & REPARSE_POINT_ATTRIBUTE:
            raise RetentionError("OUTPUT_IS_REPARSE_POINT:" + str(path))
        if _sha(path) != row["expected_sha256"] or path.stat().st_size != row["logical_bytes"]:
            raise RetentionError("OUTPUT_CHANGED_BEFORE_RETENTION:" + str(path))
        identity = _process_identity(path)
        if path.stat().st_nlink > 1:
            skipped.append({"path": str(path), "reason": "HARDLINKED_FILE_NOT_SUPPORTED"})
            continue
        previous = seen_ids.get(identity)
        if previous is not None:
            skipped.append({"path": str(path), "reason": "SHARED_PHYSICAL_FILE_ALREADY_COUNTED", "physical_identity_owner": previous})
            continue
        seen_ids[identity] = str(path)
        eligible.append({**row, "artifact_class": "LEDGER_LISTED_STAGE_JSONL_OUTPUT",
                         "attribution_stage": min(row["stages"]),
                         "attribute_stage_set": sorted(set(row["stages"]))})
    return eligible, skipped


def _empty_journal(journal_path: Path, run_root: Path, expected_date: str,
                   inventory_id: str, eligible: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema": JOURNAL_SCHEMA, "policy_id": POLICY_ID, "run_root": str(run_root),
        "date": expected_date, "inventory_id": inventory_id, "status": "RUNNING",
        "created_utc": _now(), "updated_utc": _now(),
        "files": [{"path": item["path"], "expected_sha256": item["expected_sha256"],
                   "logical_bytes": item["logical_bytes"], "stages": item["attribute_stage_set"],
                   "artifact_class": item["artifact_class"], "status": "PENDING"}
                  for item in eligible],
        "failures": [],
    }


def _save_journal(path: Path, journal: dict[str, Any]) -> None:
    value = dict(journal)
    value.pop("canonical_sha256", None)
    value["updated_utc"] = _now()
    value["canonical_sha256"] = _canonical(value)
    _write_json(path, value)
    journal.clear()
    journal.update(value)


def compress_completed_run(
    run_root: Path,
    expected_date: str,
    expected_manifest_sha256: str,
    journal_path: Path,
    *,
    inventory_id: str,
    journal_scope_root: Path | None = None,
    free_space_floor_bytes: int = 75 * GIB,
    after_file: Callable[[int], None] | None = None,
) -> dict[str, Any]:
    """Compress only completed ledger-listed JSONL outputs; hashes/paths remain unchanged."""
    if os.name != "nt":
        raise RetentionError("NTFS_RETENTION_REQUIRES_WINDOWS")
    run_root = Path(run_root)
    journal_path = Path(journal_path)
    if run_root.is_symlink() or journal_path.is_symlink():
        raise RetentionError("RETENTION_PATH_MUST_NOT_BE_LINKED")
    run_root = run_root.resolve()
    journal_path = journal_path.resolve()
    journal_scopes = [run_root]
    if journal_scope_root is not None:
        journal_scopes.append(Path(journal_scope_root).resolve())
    if not any(_is_relative_to(journal_path, scope) for scope in journal_scopes):
        raise RetentionError("RETENTION_JOURNAL_OUTSIDE_DECLARED_SCOPE")
    if filesystem_name(run_root) != "NTFS":
        raise RetentionError("UNSUPPORTED_FILESYSTEM_RETAIN_UNCHANGED")
    compact = shutil.which("compact.exe") or shutil.which("compact")
    if not compact:
        raise RetentionError("COMPACT_EXE_UNAVAILABLE_RETAIN_UNCHANGED")
    free = shutil.disk_usage(run_root).free
    if free < free_space_floor_bytes:
        raise RetentionError("STORAGE_FLOOR_RESERVE_FAILED_BEFORE_RETENTION")
    ledger, outputs = _run_root_output_map(run_root, expected_date, expected_manifest_sha256)
    eligible, skipped = _eligible_output_rows(run_root, outputs)
    if journal_path.exists():
        journal = _read_bound_json(journal_path, "canonical_sha256")
        if (journal.get("schema") != JOURNAL_SCHEMA or journal.get("policy_id") != POLICY_ID or
                Path(journal.get("run_root", "")).resolve() != run_root or
                journal.get("date") != expected_date or journal.get("inventory_id") != inventory_id):
            raise RetentionError("RETENTION_JOURNAL_IDENTITY_MISMATCH")
        expected_rows = {os.path.normcase(x["path"]): x for x in eligible}
        journal_rows = {os.path.normcase(x["path"]): x for x in journal.get("files", [])}
        if set(expected_rows) != set(journal_rows):
            raise RetentionError("RETENTION_JOURNAL_FILE_SET_MISMATCH")
        for key, expected in expected_rows.items():
            got = journal_rows[key]
            if (got.get("expected_sha256") != expected["expected_sha256"] or
                    got.get("logical_bytes") != expected["logical_bytes"] or
                    got.get("stages") != expected["attribute_stage_set"]):
                raise RetentionError("RETENTION_JOURNAL_OUTPUT_BINDING_MISMATCH:" + got.get("path", ""))
    else:
        journal = _empty_journal(journal_path, run_root, expected_date, inventory_id, eligible)
        _save_journal(journal_path, journal)

    for index, item in enumerate(journal["files"], start=1):
        path = Path(item["path"])
        current_hash = _sha(path) if path.is_file() and not path.is_symlink() else None
        if current_hash != item["expected_sha256"] or path.stat().st_size != item["logical_bytes"]:
            item["status"] = "HASH_MISMATCH_RETAINED"
            journal["status"] = "BLOCKED_HASH_MISMATCH"
            journal["failures"].append({"path": str(path), "error": "OUTPUT_HASH_OR_SIZE_CHANGED", "timestamp_utc": _now()})
            _save_journal(journal_path, journal)
            raise RetentionError("OUTPUT_HASH_OR_SIZE_CHANGED:" + str(path))
        attrs = _attributes(path)
        is_compressed = bool(attrs & COMPRESSED_ATTRIBUTE)
        if item["status"] == "COMPRESSED_VERIFIED":
            if not is_compressed or item.get("after_sha256") != current_hash:
                raise RetentionError("PREVIOUSLY_VERIFIED_COMPRESSION_STATE_CHANGED:" + str(path))
            continue
        if item["status"] == "UNSUPPORTED_RETAINED":
            raise RetentionError("PREVIOUS_COMPRESSION_ATTEMPT_UNSUPPORTED:" + str(path))
        if item["status"] == "COMPRESSING":
            if is_compressed:
                item.update({"status": "COMPRESSED_VERIFIED", "after_sha256": current_hash,
                             "after_logical_bytes": path.stat().st_size, "after_allocated_bytes": allocated_bytes(path),
                             "recovered_after_interruption": True, "verified_utc": _now()})
                _save_journal(journal_path, journal)
                continue
            # The process stopped before the file's NTFS compression flag was committed; retry safely.
        elif item["status"] == "PENDING" and is_compressed:
            item.update({"status": "ALREADY_COMPRESSED_VERIFIED", "after_sha256": current_hash,
                         "before_allocated_bytes": allocated_bytes(path), "after_allocated_bytes": allocated_bytes(path),
                         "after_logical_bytes": path.stat().st_size, "verified_utc": _now()})
            _save_journal(journal_path, journal)
            continue
        before_alloc = allocated_bytes(path)
        item.update({"status": "COMPRESSING", "before_sha256": current_hash,
                     "before_logical_bytes": path.stat().st_size, "before_allocated_bytes": before_alloc,
                     "started_utc": _now()})
        journal["status"] = "RUNNING"
        _save_journal(journal_path, journal)
        try:
            proc = subprocess.run([compact, "/C", "/Q", str(path)], capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", check=False)
        except KeyboardInterrupt:
            item["status"] = "COMPRESSING"
            journal["status"] = "INTERRUPTED"
            _save_journal(journal_path, journal)
            raise
        after_hash = _sha(path)
        after_size = path.stat().st_size
        after_attrs = _attributes(path)
        after_alloc = allocated_bytes(path)
        if (proc.returncode != 0 or after_hash != current_hash or after_size != item["logical_bytes"] or
                not (after_attrs & COMPRESSED_ATTRIBUTE)):
            item.update({"status": "UNSUPPORTED_RETAINED", "after_sha256": after_hash,
                         "after_logical_bytes": after_size, "after_allocated_bytes": after_alloc,
                         "compress_exit_code": proc.returncode, "compress_stderr": proc.stderr[-1000:],
                         "verified_utc": _now()})
            journal["status"] = "BLOCKED_UNSUPPORTED_OR_INTEGRITY"
            journal["failures"].append({"path": str(path), "error": "COMPRESSION_OR_POSTCHECK_FAILED",
                                        "timestamp_utc": _now()})
            _save_journal(journal_path, journal)
            raise RetentionError("COMPRESSION_OR_POSTCHECK_FAILED:" + str(path))
        item.update({"status": "COMPRESSED_VERIFIED", "after_sha256": after_hash,
                     "after_logical_bytes": after_size, "after_allocated_bytes": after_alloc,
                     "compress_exit_code": proc.returncode, "compress_stdout": proc.stdout[-1000:],
                     "compress_stderr": proc.stderr[-1000:], "verified_utc": _now()})
        _save_journal(journal_path, journal)
        if after_file is not None:
            after_file(index)
    journal["status"] = "POST_VALIDATING"
    journal["skipped_outputs"] = skipped
    journal["date_root_allocated_bytes_after"] = _directory_allocated(run_root)
    journal["date_root_logical_bytes_after"] = sum(p.stat().st_size for p in run_root.rglob("*") if p.is_file())
    journal["total_allocated_savings_bytes"] = sum(
        max(0, x.get("before_allocated_bytes", x.get("after_allocated_bytes", 0)) - x.get("after_allocated_bytes", 0))
        for x in journal["files"]
    )
    _save_journal(journal_path, journal)
    # Verify through the unchanged production date validator after the storage metadata change.
    try:
        checked_ledger, _outputs = _run_root_output_map(run_root, expected_date, expected_manifest_sha256)
    except Exception as exc:
        journal["status"] = "BLOCKED_POST_VALIDATION_FAILED"
        journal["failures"].append({"error": type(exc).__name__ + ":" + str(exc)[:1000], "timestamp_utc": _now()})
        _save_journal(journal_path, journal)
        raise
    journal["post_validator"] = "PASS"
    journal["ledger_canonical_sha256"] = checked_ledger.get("ledger_sha256")
    journal["status"] = "COMPLETE_VERIFIED"
    journal["completed_utc"] = _now()
    journal["canonical_sha256"] = _canonical({k: v for k, v in journal.items() if k != "canonical_sha256"})
    _write_json(journal_path, journal)
    return journal


def _zstd_paths(run_root: Path) -> tuple[Path, Path, Path]:
    return (run_root / ZSTD_JOURNAL_NAME, run_root / ZSTD_RECEIPT_NAME,
            run_root / ZSTD_ARCHIVE_DIR)


def _pending_archive_path(final_path: Path) -> Path:
    """Use a deterministic short same-directory temporary name for atomic replace."""
    path = final_path.with_name(f"{final_path.stem[:SHORT_ARCHIVE_HASH_HEX]}.pending")
    if len(str(path)) > MAX_WINDOWS_PATH_CHARS:
        raise RetentionError("ZSTD_ARCHIVE_PENDING_PATH_EXCEEDS_WINDOWS_SAFE_LIMIT")
    return path


def _zstd_archive_name(run_root: Path, logical_relative_path: str) -> str:
    """Preserve full-hash archive names unless the Windows path would be unsafe."""
    digest = hashlib.sha256(logical_relative_path.encode("utf-8")).hexdigest()
    archive_root = Path(run_root).resolve() / ZSTD_ARCHIVE_DIR
    full_name = digest + ".zst"
    pending_name = digest[:SHORT_ARCHIVE_HASH_HEX] + ".pending"
    full_pending = archive_root / pending_name
    if max(len(str(archive_root / full_name)), len(str(full_pending))) <= MAX_WINDOWS_PATH_CHARS:
        return full_name
    short_stem = digest[:SHORT_ARCHIVE_HASH_HEX]
    compact_name = short_stem + ".zst"
    compact_pending = archive_root / f"{short_stem}.pending"
    if max(len(str(archive_root / compact_name)), len(str(compact_pending))) > MAX_WINDOWS_PATH_CHARS:
        raise RetentionError("ZSTD_ARCHIVE_PATH_EXCEEDS_WINDOWS_SAFE_LIMIT")
    return compact_name


def _expected_zstd_archive_relative_paths(run_root: Path, logical_relative_path: str) -> set[Path]:
    """Return the current safe name and any safe legacy full-hash name."""
    digest = hashlib.sha256(logical_relative_path.encode("utf-8")).hexdigest()
    preferred = Path(ZSTD_ARCHIVE_DIR) / _zstd_archive_name(run_root, logical_relative_path)
    accepted = {preferred}
    legacy = Path(ZSTD_ARCHIVE_DIR) / (digest + ".zst")
    if len(str(Path(run_root).resolve() / legacy)) <= MAX_WINDOWS_PATH_CHARS:
        accepted.add(legacy)
    return accepted


@contextmanager
def _zstd_date_lock(run_root: Path):
    if os.name != "nt":
        raise RetentionError("ZSTD_HISTORICAL_RETENTION_REQUIRES_WINDOWS")
    import msvcrt
    run_root = Path(run_root)
    lock_path = run_root / ZSTD_LOCK_NAME
    if run_root.is_symlink() or not run_root.is_dir() or lock_path.is_symlink():
        raise RetentionError("ZSTD_RETENTION_LOCK_PATH_UNSAFE")
    stream = lock_path.open("a+b")
    try:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
            os.fsync(stream.fileno())
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RetentionError("ZSTD_RETENTION_ALREADY_OWNED") from exc
        yield
    finally:
        try:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        stream.close()


def _zstd_file_records(run_root: Path, outputs: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    eligible, skipped_all = _eligible_output_rows(run_root, outputs)
    skipped = [row for row in skipped_all if Path(row["path"]).suffix.lower() == ".jsonl"]
    rows = []
    archive_names: dict[str, str] = {}
    pending_prefixes: dict[str, str] = {}
    for item in eligible:
        path = Path(item["path"])
        relative = path.relative_to(run_root).as_posix()
        archive_name = _zstd_archive_name(run_root, relative)
        prior_relative = archive_names.get(archive_name)
        if prior_relative is not None and prior_relative != relative:
            raise RetentionError("ZSTD_COMPACT_ARCHIVE_NAME_COLLISION:" + archive_name)
        archive_names[archive_name] = relative
        pending_name = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:SHORT_ARCHIVE_HASH_HEX] + ".pending"
        prior_pending_relative = pending_prefixes.get(pending_name)
        if prior_pending_relative is not None and prior_pending_relative != relative:
            raise RetentionError("ZSTD_COMPACT_PENDING_NAME_COLLISION:" + pending_name)
        pending_prefixes[pending_name] = relative
        rows.append({
            "logical_path": str(path), "logical_relative_path": relative,
            "raw_sha256": item["expected_sha256"], "raw_bytes": item["logical_bytes"],
            "stage_ids": item["attribute_stage_set"], "first_reference_stage": item["attribution_stage"],
            "archive_relative_path": f"{ZSTD_ARCHIVE_DIR}/{archive_name}",
            "codec": "zstd", "codec_level": 3,
        })
    return rows, skipped


def _read_zstd_journal(path: Path) -> dict[str, Any]:
    value = _read_bound_json(path, "canonical_sha256")
    if value.get("schema") != ZSTD_JOURNAL_SCHEMA or value.get("policy_id") != ZSTD_POLICY_ID:
        raise RetentionError("ZSTD_RETENTION_JOURNAL_SCHEMA_INVALID")
    return value


def _read_zstd_receipt(path: Path) -> dict[str, Any]:
    value = _read_bound_json(path, "canonical_sha256")
    if value.get("schema") != ZSTD_RECEIPT_SCHEMA or value.get("policy_id") != ZSTD_POLICY_ID:
        raise RetentionError("ZSTD_RETENTION_RECEIPT_SCHEMA_INVALID")
    if value.get("status") != "COMPLETE_VERIFIED":
        raise RetentionError("ZSTD_RETENTION_RECEIPT_NOT_COMPLETE")
    return value


def _archive_identity(archive_path: Path, raw_sha256: str, raw_bytes: int) -> dict[str, Any]:
    if archive_path.is_symlink() or not archive_path.is_file():
        raise RetentionError("ZSTD_ARCHIVE_MISSING_OR_LINKED:" + str(archive_path))
    stored_sha = _sha(archive_path)
    decoded_sha, decoded_bytes = zstd_store.decoded_digest(archive_path, raw_bytes)
    if decoded_sha != raw_sha256 or decoded_bytes != raw_bytes:
        raise RetentionError("ZSTD_ARCHIVE_DECODED_IDENTITY_MISMATCH:" + str(archive_path))
    return {"stored_sha256": stored_sha, "stored_bytes": archive_path.stat().st_size,
            "decoded_sha256": decoded_sha, "decoded_bytes": decoded_bytes}


def _reconcile_unpublished_archive_journal(journal: dict[str, Any], files: list[dict[str, Any]],
                                           inventory_id: str, archive_root: Path) -> bool:
    """Rebind only an entirely unpublished archive journal to a verified successor plan.

    This is safe only while every journal row is still PENDING and the archive
    directory contains no payload or temporary file. The logical output set
    and hashes must match exactly; the only permitted row change is the
    path-aware archive filename selected for the current Windows path length.
    """
    if journal.get("inventory_id") == inventory_id:
        return False
    if journal.get("status") != "ARCHIVING":
        raise RetentionError("ZSTD_JOURNAL_IDENTITY_MISMATCH")
    prior_rows = journal.get("files")
    if not isinstance(prior_rows, list) or any(row.get("status") != "PENDING" for row in prior_rows):
        raise RetentionError("ZSTD_JOURNAL_PLAN_SUCCESSOR_REQUIRES_ALL_FILES_PENDING")
    if archive_root.exists() and any(path.is_file() for path in archive_root.rglob("*")):
        raise RetentionError("ZSTD_JOURNAL_PLAN_SUCCESSOR_HAS_ARCHIVE_ARTIFACTS")
    prior = {row.get("logical_relative_path"): row for row in prior_rows}
    current = {row.get("logical_relative_path"): row for row in files}
    if None in prior or None in current or set(prior) != set(current):
        raise RetentionError("ZSTD_JOURNAL_PLAN_SUCCESSOR_OUTPUT_SET_MISMATCH")
    bound_fields = (
        "logical_path", "raw_sha256", "raw_bytes", "stage_ids", "first_reference_stage", "codec", "codec_level",
    )
    updated_rows = []
    changed_names = []
    for logical_relative_path in sorted(current):
        old = prior[logical_relative_path]
        new = current[logical_relative_path]
        if any(old.get(key) != new.get(key) for key in bound_fields):
            raise RetentionError("ZSTD_JOURNAL_PLAN_SUCCESSOR_OUTPUT_BINDING_MISMATCH")
        legacy_name = hashlib.sha256(logical_relative_path.encode("utf-8")).hexdigest() + ".zst"
        if old.get("archive_relative_path") != f"{ZSTD_ARCHIVE_DIR}/{legacy_name}":
            raise RetentionError("ZSTD_JOURNAL_PLAN_SUCCESSOR_PRIOR_ARCHIVE_PATH_INVALID")
        if old["archive_relative_path"] != new.get("archive_relative_path"):
            changed_names.append({"logical_relative_path": logical_relative_path,
                                  "previous_archive_relative_path": old["archive_relative_path"],
                                  "successor_archive_relative_path": new.get("archive_relative_path")})
        updated_rows.append(dict(new, status="PENDING"))
    journal["files"] = updated_rows
    previous_inventory_id = journal.get("inventory_id")
    journal["inventory_id"] = inventory_id
    journal.setdefault("recovery_history", []).append({
        "transition": "UNPUBLISHED_ARCHIVE_JOURNAL_PLAN_SUCCESSOR_RECONCILED",
        "previous_inventory_id": previous_inventory_id,
        "successor_inventory_id": inventory_id,
        "archive_artifact_count_before_transition": 0,
        "logical_output_hashes_unchanged": True,
        "changed_archive_paths": changed_names,
        "timestamp_utc": _now(),
    })
    return True


def verify_zstd_retention(run_root: Path, expected_date: str,
                          expected_manifest_sha256: str) -> dict[str, Any]:
    """Verify archived logical outputs and retained checkpoints without reconstruction."""
    run_root = Path(run_root)
    if run_root.is_symlink() or not run_root.is_dir():
        raise RetentionError("COMPLETED_RUN_ROOT_MISSING_OR_LINKED:" + str(run_root))
    run_root = run_root.resolve()
    journal_path, receipt_path, archive_root = _zstd_paths(run_root)
    if receipt_path.is_symlink() or not receipt_path.is_file():
        raise RetentionError("ZSTD_RETENTION_RECEIPT_MISSING_OR_LINKED")
    if journal_path.is_symlink() or not journal_path.is_file():
        raise RetentionError("ZSTD_RETENTION_JOURNAL_MISSING_OR_LINKED")
    receipt = _read_zstd_receipt(receipt_path)
    ledger = single._read_ledger(run_root)
    ledger_path = run_root / "workflow_ledger_v100.json"
    if (receipt.get("run_root") != str(run_root) or receipt.get("decision_date") != expected_date or
            receipt.get("source_manifest_sha256") != expected_manifest_sha256 or
            receipt.get("source_manifest") != ledger.get("source_manifest") or
            receipt.get("source_identity") != ledger.get("source_identity") or
            ledger.get("decision_date") != expected_date or
            ledger.get("source_manifest_sha256") != expected_manifest_sha256 or
            ledger.get("status") != "COMPLETE_VERIFIED" or
            receipt.get("ledger_physical_sha256") != _sha(ledger_path) or
            receipt.get("ledger_canonical_sha256") != ledger.get("ledger_sha256")):
        raise RetentionError("ZSTD_RETENTION_RECEIPT_LEDGER_BINDING_MISMATCH")
    expected_stage_validation = {stage: {"status": value.get("status"), "outputs": value.get("outputs", [])}
                                 for stage, value in sorted(ledger["stages"].items(), key=lambda item: int(item[0]))}
    if receipt.get("stage_validation") != expected_stage_validation:
        raise RetentionError("ZSTD_RECEIPT_STAGE_VALIDATION_BINDING_MISMATCH")
    ledger_outputs: dict[str, dict[str, Any]] = {}
    for stage, row in ledger.get("stages", {}).items():
        if row.get("status") != "COMPLETE_VERIFIED":
            raise RetentionError("ZSTD_RETENTION_REQUIRES_COMPLETE_STAGES")
        for output in row.get("outputs", []):
            path = Path(output["path"]).resolve()
            key = os.path.normcase(str(path))
            prior = ledger_outputs.get(key)
            candidate = {"path": str(path), "bytes": output["bytes"], "sha256": output["sha256"],
                         "stages": [int(stage)]}
            if prior:
                if (prior["bytes"], prior["sha256"]) != (candidate["bytes"], candidate["sha256"]):
                    raise RetentionError("ZSTD_LEDGER_OUTPUT_IDENTITY_CONFLICT")
                prior["stages"].append(int(stage))
            else:
                ledger_outputs[key] = candidate
    archived_rows = receipt.get("files")
    if not isinstance(archived_rows, list):
        raise RetentionError("ZSTD_RECEIPT_FILES_INVALID")
    archived_by_path: dict[str, dict[str, Any]] = {}
    for row in archived_rows:
        logical = Path(row.get("logical_path", "")).resolve()
        try:
            logical.relative_to(run_root)
        except ValueError as exc:
            raise RetentionError("ZSTD_RECEIPT_LOGICAL_PATH_ESCAPES_RUN_ROOT") from exc
        key = os.path.normcase(str(logical))
        if key in archived_by_path or key not in ledger_outputs:
            raise RetentionError("ZSTD_RECEIPT_OUTPUT_SET_MISMATCH")
        expected = ledger_outputs[key]
        if (logical.suffix.lower() != ".jsonl" or row.get("raw_sha256") != expected["sha256"] or
                row.get("raw_bytes") != expected["bytes"] or sorted(row.get("stage_ids", [])) != sorted(set(expected["stages"]))):
            raise RetentionError("ZSTD_RECEIPT_OUTPUT_BINDING_MISMATCH:" + str(logical))
        archive_rel = Path(row.get("archive_relative_path", ""))
        if archive_rel.is_absolute() or ".." in archive_rel.parts:
            raise RetentionError("ZSTD_RECEIPT_ARCHIVE_PATH_INVALID")
        expected_archive_rels = _expected_zstd_archive_relative_paths(run_root, row["logical_relative_path"])
        if archive_rel not in expected_archive_rels or row.get("codec") != "zstd" or row.get("codec_level") != 3:
            raise RetentionError("ZSTD_RECEIPT_ARCHIVE_IDENTITY_INVALID")
        archive_path = (run_root / archive_rel).resolve()
        try:
            archive_path.relative_to(archive_root.resolve())
        except ValueError as exc:
            raise RetentionError("ZSTD_RECEIPT_ARCHIVE_ESCAPES_ARCHIVE_ROOT") from exc
        if not archive_path.is_file() or archive_path.is_symlink():
            raise RetentionError("ZSTD_ARCHIVE_MISSING_OR_LINKED:" + str(archive_path))
        if (_sha(archive_path) != row.get("stored_sha256") or
                archive_path.stat().st_size != row.get("stored_bytes")):
            raise RetentionError("ZSTD_ARCHIVE_STORED_IDENTITY_MISMATCH:" + str(archive_path))
        try:
            zstd_store.checked_path(archive_path, run_root)
        except AssertionError as exc:
            raise RetentionError("ZSTD_ARCHIVE_PATH_UNSAFE:" + str(archive_path)) from exc
        decoded_sha, decoded_bytes = zstd_store.decoded_digest(archive_path, row["raw_bytes"])
        if (decoded_sha != row["raw_sha256"] or decoded_bytes != row["raw_bytes"] or
                row.get("decoded_sha256") != decoded_sha or row.get("decoded_bytes") != decoded_bytes):
            raise RetentionError("ZSTD_ARCHIVE_DECODED_IDENTITY_MISMATCH:" + str(archive_path))
        if logical.exists() and (_sha(logical) != row["raw_sha256"] or logical.stat().st_size != row["raw_bytes"]):
            raise RetentionError("ZSTD_RAW_AND_ARCHIVE_DISAGREE:" + str(logical))
        archived_by_path[key] = row
    expected_jsonl = {key for key, value in ledger_outputs.items() if Path(value["path"]).suffix.lower() == ".jsonl"}
    skipped = receipt.get("skipped_outputs", [])
    skipped_paths = {os.path.normcase(str(Path(row["path"]).resolve())) for row in skipped}
    if set(archived_by_path) | skipped_paths != expected_jsonl or set(archived_by_path) & skipped_paths:
        raise RetentionError("ZSTD_RECEIPT_JSONL_COVERAGE_MISMATCH")
    for key, output in ledger_outputs.items():
        if key in archived_by_path:
            continue
        path = Path(output["path"])
        if not path.is_file() or path.is_symlink() or path.stat().st_size != output["bytes"] or _sha(path) != output["sha256"]:
            raise RetentionError("ZSTD_UNARCHIVED_CHECKPOINT_OR_OUTPUT_MISSING:" + str(path))
    for row in skipped:
        path = Path(row["path"]).resolve()
        expected = ledger_outputs.get(os.path.normcase(str(path)))
        if (expected is None or path.suffix.lower() != ".jsonl" or not path.is_file() or path.is_symlink() or
                _sha(path) != expected["sha256"] or path.stat().st_size != expected["bytes"]):
            raise RetentionError("ZSTD_SKIPPED_OUTPUT_INVALID:" + str(path))
    actual_archives = {path.resolve() for path in archive_root.rglob("*.zst") if path.is_file() and not path.is_symlink()} if archive_root.exists() else set()
    expected_archives = {(run_root / row["archive_relative_path"]).resolve() for row in archived_rows}
    if actual_archives != expected_archives or any(path.name.endswith(".pending") for path in archive_root.rglob("*") if path.is_file()):
        raise RetentionError("ZSTD_ARCHIVE_DIRECTORY_CONTENTS_MISMATCH")
    if sum(row.get("stored_bytes", 0) for row in archived_rows) > receipt.get("maximum_archive_bytes", -1):
        raise RetentionError("ZSTD_RECEIPT_ARCHIVE_BUDGET_EXCEEDED")
    if journal_path.exists():
        journal = _read_zstd_journal(journal_path)
        if journal.get("status") == "COMPLETE_VERIFIED" and journal.get("receipt_canonical_sha256") != receipt.get("canonical_sha256"):
            removal_commit_recovery = receipt.get("raw_removal_performed") is True and all(
                not Path(row["logical_path"]).exists() for row in receipt.get("files", [])
            )
            if not removal_commit_recovery:
                raise RetentionError("ZSTD_JOURNAL_RECEIPT_BINDING_MISMATCH")
        if (journal.get("run_root") != str(run_root) or journal.get("decision_date") != expected_date or
                journal.get("source_manifest_sha256") != expected_manifest_sha256 or
                journal.get("ledger_physical_sha256") != _sha(ledger_path)):
            raise RetentionError("ZSTD_JOURNAL_LEDGER_BINDING_MISMATCH")
    retirement_path = run_root / RAW_RETIREMENT_JOURNAL_NAME
    if retirement_path.exists():
        retirement = _read_bound_json(retirement_path, "canonical_sha256")
        original_receipt_sha = receipt.get("retirement_original_canonical_sha256", receipt.get("canonical_sha256"))
        if (retirement.get("run_root") != str(run_root) or retirement.get("date") != expected_date or
                retirement.get("source_manifest_sha256") != expected_manifest_sha256 or
                retirement.get("receipt_original_canonical_sha256") != original_receipt_sha or
                retirement.get("ledger_physical_sha256") != _sha(ledger_path)):
            raise RetentionError("RAW_RETIREMENT_JOURNAL_AUTHORITY_MISMATCH")
        retirement_rows = {item.get("path"): item for item in retirement.get("files", [])}
        if set(retirement_rows) != {row["logical_path"] for row in archived_rows}:
            raise RetentionError("RAW_RETIREMENT_JOURNAL_COVERAGE_MISMATCH")
        for row in archived_rows:
            item = retirement_rows[row["logical_path"]]
            if (item.get("bytes"), item.get("sha256"), item.get("archive_sha256")) != (
                    row["raw_bytes"], row["raw_sha256"], row["stored_sha256"]):
                raise RetentionError("RAW_RETIREMENT_JOURNAL_FILE_BINDING_MISMATCH")
            raw = Path(row["logical_path"])
            if raw.exists() and (_sha(raw) != row["raw_sha256"] or raw.stat().st_size != row["raw_bytes"]):
                raise RetentionError("RAW_RETIREMENT_RAW_IDENTITY_MISMATCH")
            if not raw.exists() and item.get("status") not in {"REMOVAL_INTENT", "REMOVED"} and not receipt.get("raw_removal_performed"):
                raise RetentionError("RAW_RETIREMENT_UNRECORDED_MISSING_FILE")
        if receipt.get("retirement_journal_canonical_sha256") not in {None, retirement.get("canonical_sha256")}:
            # A journal may advance after an interruption while the receipt remains unchanged.
            if receipt.get("raw_removal_performed"):
                raise RetentionError("RAW_RETIREMENT_RECEIPT_JOURNAL_DIGEST_MISMATCH")
    return receipt


def _archive_completed_run_zstd_locked(run_root: Path, expected_date: str,
                                       expected_manifest_sha256: str, *, inventory_id: str,
                                       maximum_archive_bytes: int = 20 * GIB,
                                       free_space_floor_bytes: int = 75 * GIB,
                                       failure_hook: Callable[[str, int], None] | None = None,
                                       space_guard: Callable[[int], None] | None = None) -> dict[str, Any]:
    """Create durable Zstd-3 archives and receipt; raw files remain until explicitly removed."""
    if os.name != "nt":
        raise RetentionError("ZSTD_HISTORICAL_RETENTION_REQUIRES_WINDOWS")
    run_root = Path(run_root)
    if run_root.is_symlink() or not run_root.is_dir():
        raise RetentionError("COMPLETED_RUN_ROOT_MISSING_OR_LINKED")
    run_root = run_root.resolve()
    journal_path, receipt_path, archive_root = _zstd_paths(run_root)
    if receipt_path.exists():
        receipt = verify_zstd_retention(run_root, expected_date, expected_manifest_sha256)
        if receipt.get("inventory_id") != inventory_id:
            raise RetentionError("ZSTD_RECEIPT_INVENTORY_ID_MISMATCH")
        if journal_path.exists():
            journal = _read_zstd_journal(journal_path)
            journal["status"] = "COMPLETE_VERIFIED"
            journal["receipt_path"] = str(receipt_path)
            journal["receipt_canonical_sha256"] = receipt["canonical_sha256"]
            journal["completed_utc"] = journal.get("completed_utc") or _now()
            _save_journal(journal_path, journal)
        return receipt
    if shutil.disk_usage(run_root).free < free_space_floor_bytes:
        raise RetentionError("STORAGE_FLOOR_RESERVE_FAILED_BEFORE_ZSTD_ARCHIVE")
    ledger, outputs = _run_root_output_map(run_root, expected_date, expected_manifest_sha256)
    files, skipped = _zstd_file_records(run_root, outputs)
    if not files:
        raise RetentionError("ZSTD_ARCHIVE_HAS_NO_ELIGIBLE_OUTPUTS")
    if sum(row["raw_bytes"] for row in files) > maximum_archive_bytes:
        raise RetentionError("ZSTD_ARCHIVE_RAW_BUDGET_EXCEEDED")
    ledger_path = run_root / "workflow_ledger_v100.json"
    journal = {
        "schema": ZSTD_JOURNAL_SCHEMA, "policy_id": ZSTD_POLICY_ID,
        "run_root": str(run_root), "decision_date": expected_date,
        "source_manifest_sha256": expected_manifest_sha256, "inventory_id": inventory_id,
        "ledger_physical_sha256": _sha(ledger_path), "ledger_canonical_sha256": ledger.get("ledger_sha256"),
        "status": "ARCHIVING", "files": [{**row, "status": "PENDING"} for row in files],
        "created_utc": _now(), "updated_utc": _now(),
    }
    if journal_path.exists():
        journal = _read_zstd_journal(journal_path)
        if (journal.get("run_root") != str(run_root) or journal.get("decision_date") != expected_date or
                journal.get("source_manifest_sha256") != expected_manifest_sha256 or
                journal.get("ledger_physical_sha256") != _sha(ledger_path) or
                journal.get("ledger_canonical_sha256") != ledger.get("ledger_sha256") or
                journal.get("files") is None):
            raise RetentionError("ZSTD_JOURNAL_IDENTITY_MISMATCH")
        prior = {row["logical_relative_path"]: row for row in journal["files"]}
        if set(prior) != {row["logical_relative_path"] for row in files}:
            raise RetentionError("ZSTD_JOURNAL_OUTPUT_SET_MISMATCH")
        for row in files:
            old = prior[row["logical_relative_path"]]
            if any(old.get(key) != row.get(key) for key in (
                    "logical_path", "raw_sha256", "raw_bytes", "stage_ids", "first_reference_stage", "codec", "codec_level")):
                raise RetentionError("ZSTD_JOURNAL_OUTPUT_BINDING_MISMATCH")
        if journal.get("inventory_id") != inventory_id:
            _reconcile_unpublished_archive_journal(journal, files, inventory_id, archive_root)
            prior = {row["logical_relative_path"]: row for row in journal["files"]}
        elif any(prior[row["logical_relative_path"]].get("archive_relative_path") != row.get("archive_relative_path")
                 for row in files):
            raise RetentionError("ZSTD_JOURNAL_ARCHIVE_PATH_BINDING_MISMATCH")
        journal_files = prior
    else:
        journal_files = {row["logical_relative_path"]: row for row in journal["files"]}
    journal["files"] = [journal_files[row["logical_relative_path"]] for row in files]
    _save_journal(journal_path, journal)
    archive_root.mkdir(parents=True, exist_ok=True)
    completed = []
    peak_owned_logical_bytes = _directory_logical_bytes(run_root)
    for index, row in enumerate(journal["files"], start=1):
        if space_guard:
            space_guard(int(row["raw_bytes"]))
        source = Path(row["logical_path"])
        final = run_root / row["archive_relative_path"]
        final.parent.mkdir(parents=True, exist_ok=True)
        if not source.is_file() or source.is_symlink() or source.stat().st_size != row["raw_bytes"] or _sha(source) != row["raw_sha256"]:
            raise RetentionError("ZSTD_SOURCE_CHANGED_BEFORE_ARCHIVE:" + str(source))
        if failure_hook:
            failure_hook("before_archive", index)
        if final.exists():
            identity = _archive_identity(final, row["raw_sha256"], row["raw_bytes"])
        else:
            candidate_pending_paths = {
                final.parent / f"{final.stem[:SHORT_ARCHIVE_HASH_HEX]}.pending",
                *final.parent.glob(final.stem[:SHORT_ARCHIVE_HASH_HEX] + ".*.pending"),
            }
            for pending in candidate_pending_paths:
                if pending.is_file() and not pending.is_symlink():
                    pending.unlink()
            pending = _pending_archive_path(final)
            used_archive_bytes = sum(
                path.stat().st_size for path in archive_root.rglob("*.zst") if path.is_file() and not path.is_symlink()
            )
            remaining_archive_budget = maximum_archive_bytes - used_archive_bytes
            if remaining_archive_budget <= 0:
                raise RetentionError("ZSTD_ARCHIVE_STORED_BUDGET_EXCEEDED")
            baseline_bytes = _directory_logical_bytes(run_root)
            def observe_written(written: int) -> None:
                nonlocal peak_owned_logical_bytes
                peak_owned_logical_bytes = max(peak_owned_logical_bytes, baseline_bytes + written)
                if space_guard:
                    # BudgetWriter invokes this after each bounded 1 MiB write.
                    # The volume observation already includes this file's
                    # completed bytes. Preserve a worst-case reservation for
                    # the remainder of the configured archive envelope so
                    # unrelated volume consumers cannot consume it mid-write.
                    space_guard(max(0, remaining_archive_budget - written))
                if failure_hook:
                    failure_hook("during_archive", index)
            meta = zstd_store.archive(source, pending, row["raw_sha256"], remaining_archive_budget,
                                      progress_callback=observe_written)
            identity = {"stored_sha256": meta["stored_sha256"], "stored_bytes": meta["stored_bytes"],
                        "decoded_sha256": row["raw_sha256"], "decoded_bytes": row["raw_bytes"]}
            if final.exists():
                raise RetentionError("ZSTD_ARCHIVE_DESTINATION_ALREADY_EXISTS")
            os.replace(pending, final)
            final_meta = _archive_identity(final, row["raw_sha256"], row["raw_bytes"])
            if final_meta != identity:
                raise RetentionError("ZSTD_ARCHIVE_PUBLICATION_IDENTITY_CHANGED")
        row.update(identity)
        row.update({"status": "ARCHIVED_VERIFIED", "codec": "zstd", "codec_version": zstd_store.zstd.__version__,
                    "codec_level": 3, "verified_utc": _now()})
        journal["status"] = "ARCHIVING"
        journal["peak_owned_logical_bytes_during_archive"] = peak_owned_logical_bytes
        _save_journal(journal_path, journal)
        peak_owned_logical_bytes = max(peak_owned_logical_bytes, _directory_logical_bytes(run_root))
        completed.append(row)
        if failure_hook:
            failure_hook("after_archive", index)
    receipt_body = {
        "schema": ZSTD_RECEIPT_SCHEMA, "policy_id": ZSTD_POLICY_ID,
        "status": "COMPLETE_VERIFIED", "retention_is_canonical_acceptance": False,
        "run_root": str(run_root), "decision_date": expected_date,
        "source_manifest": ledger["source_manifest"], "source_manifest_sha256": expected_manifest_sha256,
        "inventory_id": inventory_id,
        "maximum_archive_bytes": maximum_archive_bytes,
        "ledger_path": str(ledger_path), "ledger_physical_sha256": _sha(ledger_path),
        "ledger_canonical_sha256": ledger.get("ledger_sha256"),
        "source_identity": ledger.get("source_identity"),
        "original_workflow_ledger_identity": {"physical_sha256": _sha(ledger_path), "canonical_sha256": ledger.get("ledger_sha256")},
        "stage_validation": {stage: {"status": value.get("status"), "outputs": value.get("outputs", [])}
                             for stage, value in sorted(ledger["stages"].items(), key=lambda item: int(item[0]))},
        "files": completed, "skipped_outputs": skipped,
        "peak_owned_logical_bytes_during_archive": peak_owned_logical_bytes,
        "raw_removal_performed": False, "created_utc": _now(),
    }
    receipt_body["canonical_sha256"] = _canonical(receipt_body)
    _write_json(receipt_path, receipt_body)
    journal["status"] = "COMPLETE_VERIFIED"
    journal["receipt_path"] = str(receipt_path)
    journal["receipt_canonical_sha256"] = receipt_body["canonical_sha256"]
    journal["completed_utc"] = _now()
    _save_journal(journal_path, journal)
    verified = verify_zstd_retention(run_root, expected_date, expected_manifest_sha256)
    if failure_hook:
        failure_hook("after_receipt", len(files))
    return verified


def archive_completed_run_zstd(run_root: Path, expected_date: str,
                               expected_manifest_sha256: str, *, inventory_id: str,
                               maximum_archive_bytes: int = 20 * GIB,
                               free_space_floor_bytes: int = 75 * GIB,
                               failure_hook: Callable[[str, int], None] | None = None,
                               space_guard: Callable[[int], None] | None = None) -> dict[str, Any]:
    with _zstd_date_lock(run_root):
        return _archive_completed_run_zstd_locked(
            run_root, expected_date, expected_manifest_sha256, inventory_id=inventory_id,
            maximum_archive_bytes=maximum_archive_bytes, free_space_floor_bytes=free_space_floor_bytes,
            failure_hook=failure_hook, space_guard=space_guard,
        )


def _remove_archived_raw_outputs_locked(run_root: Path, expected_date: str,
                                        expected_manifest_sha256: str, *, explicit_apply: bool = False,
                                        failure_hook: Callable[[str, int], None] | None = None) -> dict[str, Any]:
    """Remove redundant JSONL only after exact archive/receipt verification and explicit opt-in."""
    if not explicit_apply:
        raise RetentionError("EXPLICIT_RAW_REMOVAL_APPLY_REQUIRED")
    run_root = Path(run_root)
    if run_root.is_symlink() or not run_root.is_dir():
        raise RetentionError("RUN_ROOT_MISSING_OR_LINKED")
    run_root = run_root.resolve()
    receipt = verify_zstd_retention(run_root, expected_date, expected_manifest_sha256)
    ledger = single._read_ledger(run_root)
    single._verify_completed(ledger)
    journal_path = run_root / RAW_RETIREMENT_JOURNAL_NAME
    expected_files = [{"path": row["logical_path"], "bytes": row["raw_bytes"],
                       "sha256": row["raw_sha256"], "archive_sha256": row["stored_sha256"],
                       "status": "PENDING"} for row in receipt["files"]]
    if journal_path.exists():
        journal = _read_bound_json(journal_path, "canonical_sha256")
        if (journal.get("run_root") != str(run_root) or journal.get("date") != expected_date or
                journal.get("source_manifest_sha256") != expected_manifest_sha256 or
                journal.get("receipt_original_canonical_sha256") not in {receipt.get("canonical_sha256"),
                                                                         receipt.get("retirement_original_canonical_sha256")}):
            raise RetentionError("RAW_RETIREMENT_JOURNAL_IDENTITY_MISMATCH")
        prior = {item["path"]: item for item in journal.get("files", [])}
        if set(prior) != {item["path"] for item in expected_files}:
            raise RetentionError("RAW_RETIREMENT_JOURNAL_FILE_SET_MISMATCH")
        for item in expected_files:
            old = prior[item["path"]]
            if any(old.get(key) != item[key] for key in ("bytes", "sha256", "archive_sha256")):
                raise RetentionError("RAW_RETIREMENT_JOURNAL_BINDING_MISMATCH")
        journal["files"] = [prior[item["path"]] for item in expected_files]
    else:
        journal = {"schema": "signalforge_raw_output_retirement_journal_v100",
                   "run_root": str(run_root), "date": expected_date,
                   "source_manifest_sha256": expected_manifest_sha256,
                   "receipt_original_canonical_sha256": receipt["canonical_sha256"],
                   "ledger_physical_sha256": _sha(run_root / "workflow_ledger_v100.json"),
                   "files": expected_files, "status": "RETIRING", "created_utc": _now()}
    if journal.get("ledger_physical_sha256") != _sha(run_root / "workflow_ledger_v100.json"):
        raise RetentionError("RAW_RETIREMENT_LEDGER_CHANGED")
    journal["status"] = "RETIRING"
    _save_journal(journal_path, journal)
    removed: list[dict[str, Any]] = []
    for index, item in enumerate(journal["files"], start=1):
        raw = Path(item["path"])
        if item.get("status") == "REMOVED":
            if raw.exists():
                raise RetentionError("RAW_RETIREMENT_JOURNAL_SAYS_REMOVED_BUT_FILE_EXISTS")
            continue
        if raw.exists():
            if raw.is_symlink() or not raw.is_file() or raw.stat().st_size != item["bytes"] or _sha(raw) != item["sha256"]:
                raise RetentionError("RAW_OUTPUT_CHANGED_BEFORE_REMOVAL:" + str(raw))
            archive = run_root / next(row["archive_relative_path"] for row in receipt["files"] if row["logical_path"] == str(raw))
            if _sha(archive) != item["archive_sha256"]:
                raise RetentionError("RAW_OUTPUT_ARCHIVE_CHANGED_BEFORE_REMOVAL:" + str(archive))
            item["status"] = "REMOVAL_INTENT"
            item["intent_utc"] = item.get("intent_utc") or _now()
            _save_journal(journal_path, journal)
            raw.unlink()
            item["status"] = "REMOVED"
            item["removed_utc"] = _now()
            removed.append({"path": str(raw), "bytes": item["bytes"], "sha256": item["sha256"]})
            _save_journal(journal_path, journal)
            if failure_hook:
                failure_hook("after_raw_unlink", index)
        elif item.get("status") == "REMOVAL_INTENT" or receipt.get("raw_removal_performed") is True:
            item["status"] = "REMOVED"
            item["removed_utc"] = item.get("removed_utc") or _now()
            _save_journal(journal_path, journal)
        else:
            raise RetentionError("RAW_OUTPUT_MISSING_WITHOUT_RETIREMENT_INTENT:" + str(raw))
    journal["status"] = "COMPLETE_VERIFIED"
    journal["completed_utc"] = _now()
    _save_journal(journal_path, journal)
    receipt["retirement_original_canonical_sha256"] = journal["receipt_original_canonical_sha256"]
    receipt["raw_removal_performed"] = True
    receipt["raw_removal_utc"] = _now()
    receipt["removed_raw_outputs"] = [{"path": row["path"], "bytes": row["bytes"], "sha256": row["sha256"]}
                                       for row in journal["files"]]
    receipt["retirement_journal_path"] = str(journal_path)
    receipt["retirement_journal_canonical_sha256"] = journal["canonical_sha256"]
    receipt.pop("canonical_sha256", None)
    receipt["canonical_sha256"] = _canonical(receipt)
    _write_json(_zstd_paths(run_root)[1], receipt)
    journal_path, _receipt_path, _archive_root = _zstd_paths(run_root)
    journal = _read_zstd_journal(journal_path)
    journal["receipt_canonical_sha256"] = receipt["canonical_sha256"]
    journal["raw_removal_performed"] = True
    journal["removed_raw_outputs"] = receipt["removed_raw_outputs"]
    _save_journal(journal_path, journal)
    verify_zstd_retention(run_root, expected_date, expected_manifest_sha256)
    return {"status": "RAW_REMOVAL_VERIFIED", "removed": removed,
            "removed_count": len(removed), "receipt_path": str(_zstd_paths(run_root)[1]),
            "receipt_sha256": _sha(_zstd_paths(run_root)[1])}


def remove_archived_raw_outputs(run_root: Path, expected_date: str,
                                expected_manifest_sha256: str, *, explicit_apply: bool = False,
                                failure_hook: Callable[[str, int], None] | None = None) -> dict[str, Any]:
    with _zstd_date_lock(run_root):
        return _remove_archived_raw_outputs_locked(
            run_root, expected_date, expected_manifest_sha256, explicit_apply=explicit_apply,
            failure_hook=failure_hook,
        )


def materialize_zstd_outputs(run_root: Path, expected_date: str,
                             expected_manifest_sha256: str, workspace_root: Path,
                             space_guard: Callable[[int], None] | None = None) -> dict[str, Any]:
    """Rehydrate verified outputs into a new isolated workspace for file-based consumers."""
    run_root = Path(run_root).resolve()
    workspace_root = Path(workspace_root)
    if workspace_root.exists() or workspace_root.is_symlink():
        raise RetentionError("REHYDRATION_WORKSPACE_MUST_BE_NEW")
    receipt = verify_zstd_retention(run_root, expected_date, expected_manifest_sha256)
    required_bytes = sum(int(row["raw_bytes"]) for row in receipt["files"])
    if space_guard:
        space_guard(required_bytes)
    workspace_root.mkdir(parents=True, exist_ok=False)
    materialized = []
    materialized_bytes = 0
    for row in receipt["files"]:
        relative = Path(row["logical_relative_path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise RetentionError("REHYDRATION_LOGICAL_PATH_INVALID")
        archive_path = (run_root / row["archive_relative_path"]).resolve()
        destination = (workspace_root / relative).resolve()
        try:
            destination.relative_to(workspace_root.resolve())
        except ValueError as exc:
            raise RetentionError("REHYDRATION_DESTINATION_ESCAPES_WORKSPACE") from exc
        target = zstd_store.materialize_record(
            archive_path, destination, row["raw_sha256"], row["raw_bytes"],
            maximum_bytes=row["raw_bytes"],
            progress_callback=(lambda written, base=materialized_bytes:
                               space_guard(max(0, required_bytes - base - written))) if space_guard else None,
        )
        materialized.append({"path": str(target), "bytes": target.stat().st_size,
                             "sha256": _sha(target), "source_archive_sha256": row["stored_sha256"]})
        materialized_bytes += target.stat().st_size
    return {"status": "REHYDRATION_VERIFIED", "workspace_root": str(workspace_root.resolve()),
            "date": expected_date, "source_manifest_sha256": expected_manifest_sha256,
            "file_count": len(materialized), "files": materialized,
            "logical_bytes": sum(row["bytes"] for row in materialized)}


def _existing_run_roots(audit_inventory: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch

    audit_dir = audit_inventory.parent
    summary_path = audit_dir / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8-sig"))
    expected_inventory = summary.get("inventory", {}).get("sha256")
    actual_inventory = _sha(audit_inventory)
    if not expected_inventory or expected_inventory != actual_inventory:
        raise RetentionError("AUDIT_FILE_INVENTORY_HASH_MISMATCH")
    rows = [json.loads(line) for line in audit_inventory.read_text(encoding="utf-8").splitlines() if line]
    roots: dict[str, dict[str, Any]] = {}
    for row in rows:
        if "operator_runs" not in row.get("root_categories", []):
            continue
        path = Path(row["path"])
        if path.name == "workflow_ledger_v100.json" and len(row.get("dates", [])) == 1:
            d = row["dates"][0]
            if d in {"2023-06-27", "2023-06-28", "2023-06-29", "2023-06-30", "2023-07-03", "2023-07-05", "2023-07-06"}:
                roots[d] = {"run_root": str(path.parent), "ledger_path": str(path),
                            "source_manifest_sha256": None}
    if len(roots) != 7:
        raise RetentionError("AUDIT_INVENTORY_ISOLATED_RUN_ROOT_SET_INVALID")
    # The accepted prefix reference is the authority for the 443 protected date identities.
    from tools.workflow.historical_replay.signalforge_single_operator_historical_batch_v100 import (
        ACCEPTED_PREFIX_REFERENCE, _verified_prefix_reference,
    )
    prefix, prefix_physical_sha, prefix_canonical_sha = _verified_prefix_reference(ACCEPTED_PREFIX_REFERENCE)
    if len(prefix.get("accepted_dates", [])) != 443 or len(prefix.get("dates", [])) != 443:
        raise RetentionError("ACCEPTED_PREFIX_REFERENCE_INVALID")
    accepted: dict[str, dict[str, Any]] = {}
    for date_row in prefix["dates"]:
        accepted[date_row["date"]] = {"bundle_root": date_row["bundle_path"], "expected_receipt_sha256": date_row["receipt_sha256"]}
    if set(accepted) != set(prefix["accepted_dates"]):
        raise RetentionError("ACCEPTED_PREFIX_DATE_LIST_AND_RECEIPTS_DISAGREE")
    return {"accepted": accepted, "isolated": roots}, {"audit_summary": summary, "audit_inventory_sha256": actual_inventory,
                                                        "accepted_prefix_physical_sha256": prefix_physical_sha,
                                                        "accepted_prefix_canonical_sha256": prefix_canonical_sha}


def build_existing_history_inventory(audit_inventory: Path, output_path: Path) -> dict[str, Any]:
    """Create a 450-date, read-only compression plan bound to the completed audit."""
    from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch

    audit_inventory = Path(audit_inventory)
    output_path = Path(output_path)
    if audit_inventory.is_symlink() or output_path.is_symlink():
        raise RetentionError("INVENTORY_PATH_MUST_NOT_BE_LINKED")
    audit_inventory = audit_inventory.resolve()
    output_path = output_path.resolve()
    if output_path.exists() or output_path.is_symlink():
        raise RetentionError("COMPRESSION_INVENTORY_PATH_ALREADY_EXISTS")
    existing, bindings = _existing_run_roots(audit_inventory)
    audit_rows = [json.loads(line) for line in audit_inventory.read_text(encoding="utf-8").splitlines() if line]
    by_path = {os.path.normcase(str(Path(x["path"]).resolve())): x for x in audit_rows}
    dates: list[dict[str, Any]] = []
    accepted_files = 0
    eligible_physical_ids: dict[tuple[int, int], str] = {}
    for d, item in sorted(existing["accepted"].items()):
        root = Path(item["bundle_root"]).resolve()
        receipt = root / "acceptance_receipt.json"
        if not receipt.is_file() or receipt.is_symlink() or _sha(receipt) != item["expected_receipt_sha256"]:
            raise RetentionError("ACCEPTED_RECEIPT_HASH_MISMATCH:" + d)
        receipt_inventory = by_path.get(os.path.normcase(str(receipt.resolve())))
        if receipt_inventory is None or receipt_inventory.get("sha256") != item["expected_receipt_sha256"]:
            raise RetentionError("ACCEPTED_RECEIPT_AUDIT_BINDING_MISMATCH:" + d)
        payload_files = [p for p in root.rglob("*") if p.is_file() and p.name != "acceptance_receipt.json"]
        if not payload_files or any(p.suffix.lower() != ".zst" for p in payload_files):
            raise RetentionError("ACCEPTED_BUNDLE_CONTAINS_UNSUPPORTED_UNCOMPRESSED_PAYLOAD:" + d)
        for p in payload_files:
            inv = by_path.get(os.path.normcase(str(p.resolve())))
            if inv is None or inv.get("sha256") != _sha(p):
                raise RetentionError("ACCEPTED_BUNDLE_AUDIT_BINDING_MISMATCH:" + d)
            accepted_files += 1
        dates.append({"date": d, "class": "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY",
                      "root": str(root), "eligible_files": [], "receipt_path": str(receipt),
                      "receipt_sha256": item["expected_receipt_sha256"],
                      "skipped_artifact_class_counts": {"LOSSLESS_ZSTD_ARCHIVE_ALREADY_COMPRESSED": len(payload_files),
                                                         "IMMUTABLE_RECEIPT_AND_METADATA": 1},
                      "mutation_authorized": False})
    for d, item in sorted(existing["isolated"].items()):
        run_root = Path(item["run_root"]).resolve()
        _manifest_path, _payload, source_hash = single._date_manifest(d)
        snapshot = batch._date_snapshot(run_root, d, source_hash)
        if snapshot.get("status") != "COMPLETE_VERIFIED" or len(snapshot.get("stage_statuses", {})) != 12:
            raise RetentionError("ISOLATED_DATE_NOT_COMPLETE_VERIFIED:" + d)
        ledger = single._read_ledger(run_root)
        single._verify_completed(ledger)
        files: dict[str, dict[str, Any]] = {}
        for stage_text, stage in ledger["stages"].items():
            for output in stage.get("outputs", []):
                path = Path(output["path"]).resolve()
                key = os.path.normcase(str(path))
                row = files.setdefault(key, {"path": str(path), "expected_sha256": output["sha256"],
                                             "logical_bytes": output["bytes"], "stages": []})
                if row["expected_sha256"] != output["sha256"] or row["logical_bytes"] != output["bytes"]:
                    raise RetentionError("ISOLATED_SHARED_OUTPUT_BINDING_CONFLICT:" + str(path))
                row["stages"].append(int(stage_text))
        eligible = []
        skipped: dict[str, int] = {}
        for row in files.values():
            path = Path(row["path"])
            inv = by_path.get(os.path.normcase(str(path)))
            if inv is None or inv.get("sha256") != row["expected_sha256"] or inv.get("logical_bytes") != row["logical_bytes"]:
                raise RetentionError("ISOLATED_OUTPUT_AUDIT_BINDING_MISMATCH:" + str(path))
            if path.suffix.lower() not in ELIGIBLE_SUFFIXES:
                skip = "CHECKPOINT_OR_NON_JSONL_OUTPUT"
                skipped[skip] = skipped.get(skip, 0) + 1
                continue
            physical_id = _process_identity(path)
            if path.stat().st_nlink > 1:
                skip = "HARDLINKED_JSONL_NOT_SUPPORTED"
                skipped[skip] = skipped.get(skip, 0) + 1
                continue
            previous_path = eligible_physical_ids.get(physical_id)
            if previous_path is not None:
                skip = "SHARED_PHYSICAL_JSONL_ALREADY_COUNTED"
                skipped[skip] = skipped.get(skip, 0) + 1
                continue
            eligible_physical_ids[physical_id] = str(path)
            eligible.append({**row, "artifact_class": "LEDGER_LISTED_STAGE_JSONL_OUTPUT",
                             "attribution_stage": min(row["stages"]), "stages": sorted(set(row["stages"])),
                             "allocated_bytes_before": allocated_bytes(path),
                             "physical_identity": [physical_id[0], physical_id[1]]})
        dates.append({"date": d, "class": "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED",
                      "root": str(run_root), "source_manifest_sha256": source_hash,
                      "ledger_physical_sha256": _sha(run_root / "workflow_ledger_v100.json"),
                      "ledger_canonical_sha256": ledger["ledger_sha256"],
                      "eligible_files": eligible, "skipped_artifact_class_counts": skipped,
                      "mutation_authorized": False})
    dates.sort(key=lambda x: x["date"])
    body = {"schema": INVENTORY_SCHEMA, "policy_id": POLICY_ID,
            "source_audit_directory": str(audit_inventory.parent),
            "source_audit_inventory_path": str(audit_inventory), "source_audit_inventory_sha256": bindings["audit_inventory_sha256"],
            "accepted_prefix_physical_sha256": bindings["accepted_prefix_physical_sha256"],
            "accepted_prefix_canonical_sha256": bindings["accepted_prefix_canonical_sha256"],
            "accepted_date_count": len(existing["accepted"]), "isolated_date_count": len(existing["isolated"]),
            "date_count": len(dates), "eligible_file_count": sum(len(x["eligible_files"]) for x in dates),
            "eligible_logical_bytes": sum(x["logical_bytes"] for d in dates for x in d["eligible_files"]),
            "accepted_payload_files_skipped_as_zstd": accepted_files,
            "dates": dates, "created_utc": _now(), "apply_performed": False}
    body["canonical_sha256"] = _canonical(body)
    _write_json(output_path, body)
    return body


def _verify_inventory_baseline_before_apply(inventory: dict[str, Any]) -> None:
    """Reconcile every protected accepted receipt and each isolated source before the first mutation."""
    from tools.workflow.historical_replay.signalforge_single_operator_historical_batch_v100 import (
        ACCEPTED_PREFIX_REFERENCE, _verified_prefix_reference,
    )

    prefix, prefix_physical, prefix_canonical = _verified_prefix_reference(ACCEPTED_PREFIX_REFERENCE)
    if (prefix_physical != inventory.get("accepted_prefix_physical_sha256") or
            prefix_canonical != inventory.get("accepted_prefix_canonical_sha256")):
        raise RetentionError("ACCEPTED_PREFIX_REFERENCE_CHANGED_SINCE_INVENTORY")
    audit_inventory = Path(inventory["source_audit_inventory_path"])
    audit_rows = [json.loads(line) for line in audit_inventory.read_text(encoding="utf-8").splitlines() if line]
    by_path = {os.path.normcase(str(Path(row["path"]).resolve())): row for row in audit_rows}
    accepted_rows = [row for row in inventory["dates"] if row["class"] == "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY"]
    if len(accepted_rows) != 443 or {row["date"] for row in accepted_rows} != set(prefix["accepted_dates"]):
        raise RetentionError("ACCEPTED_PREFIX_INVENTORY_SCOPE_INVALID")
    for date_row in accepted_rows:
        root = Path(date_row["root"])
        receipt = Path(date_row["receipt_path"])
        if receipt != root / "acceptance_receipt.json" or not receipt.is_file() or receipt.is_symlink():
            raise RetentionError("ACCEPTED_RECEIPT_PATH_INVALID:" + date_row["date"])
        if _sha(receipt) != date_row["receipt_sha256"]:
            raise RetentionError("ACCEPTED_RECEIPT_CHANGED:" + date_row["date"])
        for path in [p for p in root.rglob("*") if p.is_file()]:
            if path.is_symlink():
                raise RetentionError("ACCEPTED_BUNDLE_CONTAINS_LINKED_FILE:" + date_row["date"])
            if path.name != "acceptance_receipt.json" and path.suffix.lower() != ".zst":
                raise RetentionError("ACCEPTED_BUNDLE_HAS_UNSUPPORTED_PAYLOAD:" + date_row["date"])
            row = by_path.get(os.path.normcase(str(path.resolve())))
            if (row is None or _sha(path) != row.get("sha256") or
                    path.stat().st_size != row.get("logical_bytes")):
                raise RetentionError("ACCEPTED_BUNDLE_AUDIT_HASH_MISMATCH:" + date_row["date"])
    for date_row in inventory["dates"]:
        if date_row["class"] != "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED":
            continue
        root = Path(date_row["root"])
        ledger = single._read_ledger(root)
        single._verify_completed(ledger)
        if (_sha(root / "workflow_ledger_v100.json") != date_row["ledger_physical_sha256"] or
                ledger.get("ledger_sha256") != date_row["ledger_canonical_sha256"]):
            raise RetentionError("ISOLATED_RUN_LEDGER_CHANGED_SINCE_INVENTORY:" + date_row["date"])
        _verified_ledger, outputs = _run_root_output_map(root, date_row["date"], date_row["source_manifest_sha256"])
        current_eligible, _skipped = _eligible_output_rows(root, outputs)
        expected = sorted((os.path.normcase(str(Path(item["path"]).resolve())), item["expected_sha256"],
                           item["logical_bytes"], sorted(item["stages"])) for item in date_row["eligible_files"])
        actual = sorted((os.path.normcase(item["path"]), item["expected_sha256"],
                         item["logical_bytes"], item["attribute_stage_set"]) for item in current_eligible)
        if expected != actual:
            raise RetentionError("ISOLATED_RETENTION_ELIGIBILITY_CHANGED:" + date_row["date"])


def apply_existing_history_inventory(inventory_path: Path, journal_root: Path, *, apply: bool) -> dict[str, Any]:
    if not apply:
        raise RetentionError("EXPLICIT_APPLY_FLAG_REQUIRED")
    from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch

    inventory_path = Path(inventory_path)
    journal_root = Path(journal_root)
    if inventory_path.is_symlink() or journal_root.is_symlink():
        raise RetentionError("INVENTORY_OR_JOURNAL_ROOT_MUST_NOT_BE_LINKED")
    inventory_path = inventory_path.resolve()
    inventory = _read_bound_json(inventory_path, "canonical_sha256")
    if inventory.get("schema") != INVENTORY_SCHEMA or inventory.get("date_count") != 450:
        raise RetentionError("COMPRESSION_INVENTORY_SCOPE_INVALID")
    audit_inventory = Path(inventory["source_audit_inventory_path"])
    if _sha(audit_inventory) != inventory.get("source_audit_inventory_sha256"):
        raise RetentionError("SOURCE_AUDIT_INVENTORY_CHANGED")
    if filesystem_name(journal_root) != "NTFS":
        raise RetentionError("UNSUPPORTED_FILESYSTEM_RETAIN_UNCHANGED")
    journal_root = Path(journal_root).resolve()
    repository_current_run = Path(__file__).resolve().parents[3] / "artifacts" / "current_run"
    if not _is_relative_to(journal_root, repository_current_run.resolve()):
        raise RetentionError("JOURNAL_ROOT_OUTSIDE_CURRENT_RUN_ARTIFACTS")
    journal_root.mkdir(parents=True, exist_ok=True)
    progress_path = journal_root / ("existing_history_progress_" + inventory["canonical_sha256"][:16] + ".json")
    changed: list[dict[str, Any]] = []
    # The existing batch lock prevents overlap with RunBatch/ResumeBatch.
    with batch._controller_lock():
        if shutil.disk_usage(journal_root).free < single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES:
            raise RetentionError("STORAGE_FLOOR_RESERVE_FAILED_BEFORE_RETENTION")
        if progress_path.is_symlink():
            raise RetentionError("EXISTING_HISTORY_PROGRESS_PATH_LINKED")
        if progress_path.exists():
            progress = _read_bound_json(progress_path, "canonical_sha256")
            if (progress.get("schema") != JOURNAL_SCHEMA + "_existing_history_progress" or
                    progress.get("inventory_sha256") != inventory["canonical_sha256"] or
                    progress.get("date_count") != 450):
                raise RetentionError("EXISTING_HISTORY_PROGRESS_IDENTITY_MISMATCH")
        else:
            progress = {"schema": JOURNAL_SCHEMA + "_existing_history_progress",
                        "inventory_sha256": inventory["canonical_sha256"], "date_count": 450,
                        "status": "RUNNING", "dates": [], "created_utc": _now()}
            progress["canonical_sha256"] = _canonical(progress)
            _write_json(progress_path, progress)
        progress_dates = {row["date"]: row for row in progress.get("dates", [])}
        expected_progress_dates = {row["date"] for row in inventory["dates"]}
        if len(progress_dates) != len(progress.get("dates", [])) or not set(progress_dates).issubset(expected_progress_dates):
            raise RetentionError("EXISTING_HISTORY_PROGRESS_DATE_SET_INVALID")
        _verify_inventory_baseline_before_apply(inventory)
        for date_row in inventory["dates"]:
            if date_row["class"] == "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY":
                if date_row["eligible_files"]:
                    raise RetentionError("ACCEPTED_PREFIX_MUST_REMAIN_REFERENCE_ONLY")
                if progress_dates.get(date_row["date"], {}).get("status") == "REFERENCE_ONLY_VERIFIED":
                    continue
                progress_dates[date_row["date"]] = {"date": date_row["date"], "status": "REFERENCE_ONLY_VERIFIED",
                                                      "mutation_count": 0}
                progress["dates"] = [progress_dates[key] for key in sorted(progress_dates)]
                progress["completed_date_count"] = len(progress_dates)
                progress["status"] = "RUNNING"
                _save_journal(progress_path, progress)
                continue
            root = Path(date_row["root"])
            current_ledger = single._read_ledger(root)
            single._verify_completed(current_ledger)
            if (_sha(root / "workflow_ledger_v100.json") != date_row["ledger_physical_sha256"] or
                    current_ledger.get("ledger_sha256") != date_row["ledger_canonical_sha256"]):
                raise RetentionError("ISOLATED_RUN_LEDGER_CHANGED_SINCE_INVENTORY:" + date_row["date"])
            _check_ledger, current_outputs = _run_root_output_map(root, date_row["date"], date_row["source_manifest_sha256"])
            current_eligible, _current_skipped = _eligible_output_rows(root, current_outputs)
            expected_eligible = sorted((os.path.normcase(str(Path(item["path"]).resolve())), item["expected_sha256"],
                                         item["logical_bytes"], sorted(item["stages"]))
                                        for item in date_row["eligible_files"])
            actual_eligible = sorted((os.path.normcase(item["path"]), item["expected_sha256"],
                                      item["logical_bytes"], item["attribute_stage_set"])
                                     for item in current_eligible)
            if expected_eligible != actual_eligible:
                raise RetentionError("ISOLATED_RETENTION_ELIGIBILITY_CHANGED:" + date_row["date"])
            journal_path = journal_root / f"{date_row['date']}_retention_journal_v100.json"
            result = compress_completed_run(root, date_row["date"], date_row["source_manifest_sha256"],
                                            journal_path, inventory_id=inventory["canonical_sha256"],
                                            journal_scope_root=journal_root)
            result_row = {"date": date_row["date"], "journal_path": str(journal_path),
                            "journal_sha256": _sha(journal_path),
                            "eligible_file_count": len(result["files"]),
                            "allocated_savings_bytes": result["total_allocated_savings_bytes"],
                            "post_validator": result.get("post_validator"),
                            "status": result["status"]}
            changed.append(result_row)
            progress_dates[date_row["date"]] = result_row
            progress["dates"] = [progress_dates[key] for key in sorted(progress_dates)]
            progress["completed_date_count"] = len(progress_dates)
            progress["status"] = "RUNNING"
            _save_journal(progress_path, progress)
    progress["status"] = "COMPLETE_VERIFIED"
    progress["completed_utc"] = _now()
    _save_journal(progress_path, progress)
    return {"decision": "COMPRESSION_COMPLETE_VERIFIED", "inventory_sha256": inventory["canonical_sha256"],
            "dates_processed": len(changed), "date_results": changed,
            "progress_path": str(progress_path), "progress_sha256": _sha(progress_path),
            "accepted_prefix_dates_mutated": 0, "deletions": 0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lossless, resumable NTFS retention for verified historical outputs")
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("inventory-existing-history")
    plan.add_argument("--audit-inventory", required=True)
    plan.add_argument("--output", required=True)
    apply = sub.add_parser("compress-existing-history")
    apply.add_argument("--inventory", required=True)
    apply.add_argument("--journal-root", required=True)
    apply.add_argument("--apply", action="store_true")
    archive = sub.add_parser("archive-completed-date-zstd")
    archive.add_argument("--run-root", required=True)
    archive.add_argument("--date", required=True)
    archive.add_argument("--source-manifest-sha256", required=True)
    archive.add_argument("--inventory-id", required=True)
    archive.add_argument("--maximum-archive-bytes", type=int, default=20 * GIB)
    archive.add_argument("--campaign-output-root", help="Bind archive staging to the persisted whole-volume campaign budget")
    remove = sub.add_parser("remove-archived-raw-jsonl")
    remove.add_argument("--run-root", required=True)
    remove.add_argument("--date", required=True)
    remove.add_argument("--source-manifest-sha256", required=True)
    remove.add_argument("--apply", action="store_true", help="Required owner-controlled destructive retention opt-in")
    materialize = sub.add_parser("materialize-zstd-date")
    materialize.add_argument("--run-root", required=True)
    materialize.add_argument("--date", required=True)
    materialize.add_argument("--source-manifest-sha256", required=True)
    materialize.add_argument("--workspace-root", required=True)
    materialize.add_argument("--campaign-output-root", help="Bind rehydration to the persisted whole-volume campaign budget")
    args = parser.parse_args(argv)
    try:
        if args.command == "inventory-existing-history":
            value = build_existing_history_inventory(Path(args.audit_inventory), Path(args.output))
            result = {"decision": "COMPRESSION_INVENTORY_READY_NOT_APPLIED", "path": str(Path(args.output).resolve()),
                      "canonical_sha256": value["canonical_sha256"], "date_count": value["date_count"],
                      "eligible_file_count": value["eligible_file_count"], "eligible_logical_bytes": value["eligible_logical_bytes"],
                      "accepted_payload_files_skipped_as_zstd": value["accepted_payload_files_skipped_as_zstd"],
                      "apply_performed": False}
        elif args.command == "compress-existing-history":
            result = apply_existing_history_inventory(Path(args.inventory), Path(args.journal_root), apply=args.apply)
        elif args.command == "archive-completed-date-zstd":
            guard = None
            if args.campaign_output_root:
                from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
                campaign_root = Path(args.campaign_output_root).resolve()
                with batch._controller_lock():
                    progress = batch._read_manifest(campaign_root)
                    if not isinstance(progress.get("volume_budget"), dict):
                        raise RetentionError("CAMPAIGN_VOLUME_BUDGET_BASELINE_MISSING")
                    guard = lambda written: batch._check_volume_budget(campaign_root, progress,
                            "CLI_ZSTD_ARCHIVE_PROGRESS:" + args.date, int(written), persist=False)
                    try:
                        result = archive_completed_run_zstd(
                            Path(args.run_root), args.date, args.source_manifest_sha256,
                            inventory_id=args.inventory_id, maximum_archive_bytes=args.maximum_archive_bytes,
                            space_guard=guard)
                        result = {"decision": "ZSTD_ARCHIVE_VERIFIED_RAW_RETAINED", "date": args.date,
                                  "receipt_path": str(_zstd_paths(Path(args.run_root).resolve())[1]),
                                  "receipt_sha256": _sha(_zstd_paths(Path(args.run_root).resolve())[1]),
                                  "file_count": len(result["files"]), "raw_removal_performed": False}
                    finally:
                        batch._write_manifest(campaign_root, progress)
                print(json.dumps(result, sort_keys=True))
                return 0
            result = archive_completed_run_zstd(
                Path(args.run_root), args.date, args.source_manifest_sha256,
                inventory_id=args.inventory_id, maximum_archive_bytes=args.maximum_archive_bytes,
            )
            result = {"decision": "ZSTD_ARCHIVE_VERIFIED_RAW_RETAINED", "date": args.date,
                      "receipt_path": str(_zstd_paths(Path(args.run_root).resolve())[1]),
                      "receipt_sha256": _sha(_zstd_paths(Path(args.run_root).resolve())[1]),
                      "file_count": len(result["files"]), "raw_removal_performed": False}
        elif args.command == "remove-archived-raw-jsonl":
            result = remove_archived_raw_outputs(Path(args.run_root), args.date,
                                                 args.source_manifest_sha256, explicit_apply=args.apply)
        else:
            if not args.campaign_output_root:
                raise RetentionError("CAMPAIGN_VOLUME_BUDGET_CONTEXT_REQUIRED_FOR_REHYDRATION_CLI")
            from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
            campaign_root = Path(args.campaign_output_root).resolve()
            with batch._controller_lock():
                progress = batch._read_manifest(campaign_root)
                if not isinstance(progress.get("volume_budget"), dict):
                    raise RetentionError("CAMPAIGN_VOLUME_BUDGET_BASELINE_MISSING")
                from tools.workflow.historical_replay.guarded_stage_output_writer_v101 import CHECK_MARGIN_BYTES
                try:
                    result = materialize_zstd_outputs(
                        Path(args.run_root), args.date, args.source_manifest_sha256,
                        Path(args.workspace_root),
                        space_guard=lambda reserve: batch._check_volume_budget(
                            campaign_root, progress, "CLI_ZSTD_REHYDRATION:" + args.date,
                            reserve + CHECK_MARGIN_BYTES,
                            persist=False))
                finally:
                    batch._write_manifest(campaign_root, progress)
        print(json.dumps(result, sort_keys=True))
        return 0
    except KeyboardInterrupt:
        print(json.dumps({"decision": "COMPRESSION_INTERRUPTED_RESUME_SAME_INVENTORY", "is_ready": False}), file=sys.stderr)
        return 130
    except Exception as exc:
        print(json.dumps({"decision": "COMPRESSION_FAILED_CLOSED", "error_type": type(exc).__name__, "error": str(exc)[:2000]}, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
