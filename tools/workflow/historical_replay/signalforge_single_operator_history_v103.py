from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sys
import uuid
from datetime import datetime, timezone
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
RUNS_ROOT = ROOT / "artifacts/current_run/operator_historical_runs"
ORCHESTRATOR_PATH = ROOT / "tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v102.py"
SOURCE_INDEX = ROOT / "artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json"
MULTIPLIER_REGISTRY = ROOT / "artifacts/current_run/284_repair_2021_08_11_emb_multiplier_authority_v100/merged_registry_with_emb_continuity_v100.jsonl"
CAPACITY_FLOOR_BYTES = 70 * 1024**3
CAPACITY_RESERVE_BYTES = 5 * 1024**3
TAIL_RUNTIME_TRANSITION_SCHEMA = "signalforge_historical_batch_runtime_transition_v112"
TAIL_RUNTIME_TRANSITION_FILENAME = "batch_runtime_transition_v112.json"
TAIL_RUNTIME_TRANSITION_DATES = {"2026-08-24", "2026-08-25", "2026-08-26"}
TAIL_DRAWDOWN_HISTORY_PATH = ROOT / "artifacts/current_run/185_corrected_forecast_history_drawdown_domain_v100/signalforge_forecast_history_rows_v144.jsonl"
TAIL_DRAWDOWN_MODEL_BINDING_PATH = ROOT / "artifacts/current_run/04_v148_model_map_binding_v1224/frozen_v148_model_map_binding_summary_v1224.json"
TAIL_DRAWDOWN_POLICY_SOURCE_PATH = ROOT / "tools/workflow/forecasting/materialize_drawdown_overlay_v100.py"

STAGE_FILES: dict[int, tuple[str, ...]] = {
    2: ("02_HISTORICAL_OPTION_CHAIN.COMPLETE.json", "historical_option_chain.jsonl", "historical_option_chain.jsonl.zst"),
    3: ("03_STATE.COMPLETE.json",),
    4: ("04_FORECAST.COMPLETE.json", "forecast.jsonl"),
    5: ("05_OPPORTUNITY.COMPLETE.json", "opportunity.jsonl"),
    6: ("06_CONSTRUCTION.COMPLETE.json", "construction.jsonl"),
    7: ("07_SURFACE_ELIGIBILITY.COMPLETE.json", "surface_valuation_eligible.jsonl", "surface_non_valuatable.jsonl"),
    8: ("08_12_VALUATION.COMPLETE.json", "corrected_forecast.jsonl", "surface_for_valuation.jsonl", "multiplier_authority_slice.jsonl", "valuation_stage08_12.jsonl"),
    9: ("08_12_VALUATION.COMPLETE.json", "corrected_forecast.jsonl", "surface_for_valuation.jsonl", "multiplier_authority_slice.jsonl", "valuation_stage08_12.jsonl"),
    10: ("08_12_VALUATION.COMPLETE.json", "corrected_forecast.jsonl", "surface_for_valuation.jsonl", "multiplier_authority_slice.jsonl", "valuation_stage08_12.jsonl"),
    11: ("08_12_VALUATION.COMPLETE.json", "corrected_forecast.jsonl", "surface_for_valuation.jsonl", "multiplier_authority_slice.jsonl", "valuation_stage08_12.jsonl"),
    12: ("08_12_VALUATION.COMPLETE.json", "corrected_forecast.jsonl", "surface_for_valuation.jsonl", "multiplier_authority_slice.jsonl", "valuation_stage08_12.jsonl"),
    13: ("13_PARETO_RETENTION.COMPLETE.json", "pareto_dispositions.jsonl"),
}
STAGE_NAMES = {
    2: "HISTORICAL_OPTION_CHAIN", 3: "STATE", 4: "FORECAST", 5: "OPPORTUNITY",
    6: "CONSTRUCTION", 7: "SURFACE_VALUATION_ELIGIBILITY", 8: "SCENARIO_IV",
    9: "LEG_REPRICING", 10: "MULTIPLIER_BINDING", 11: "CANONICAL_VALUATION",
    12: "STRUCTURE_HORIZON_AGGREGATION", 13: "PARETO_RETENTION",
}
RECOVERY_PATH_TOKEN_HEX_CHARS = 16
COMPOSITE_RECOVERY_SCHEMA = "signalforge_interrupted_composite_recovery_v101"
COMPOSITE_RECOVERY_MAX_PATH_CHARS = 248
STAGE_RECOVERY_SCHEMA = "signalforge_interrupted_stage_recovery_v102"
STAGE_RECOVERY_MAX_PATH_CHARS = 248


def _recovery_path_token() -> str:
    # Keep recovery paths below legacy Windows MAX_PATH for deep batch roots.
    # The full run/ledger identity remains in the surrounding records.
    return uuid.uuid4().hex[:RECOVERY_PATH_TOKEN_HEX_CHARS]


class WorkflowError(RuntimeError):
    pass


def _is_storage_pause(exc: BaseException) -> bool:
    from tools.workflow.historical_replay.historical_volume_budget_v100 import VolumeBudgetExceeded
    return isinstance(exc, VolumeBudgetExceeded)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")).hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".pending." + uuid.uuid4().hex)
    payload = (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8")
    try:
        with pending.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)
    except Exception:
        # Keep a failed pending write as evidence; never reuse it as a ledger.
        raise


def _win_creation_time(pid: int) -> int | None:
    if os.name != "nt":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME))
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    creation, exit_time, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
    try:
        ok = kernel.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_time), ctypes.byref(kernel_time), ctypes.byref(user_time))
        if not ok:
            return None
        return (creation.dwHighDateTime << 32) | creation.dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def process_identity(pid: int | None = None) -> dict[str, Any]:
    actual = os.getpid() if pid is None else int(pid)
    started = _win_creation_time(actual)
    if started is None:
        raise WorkflowError("PROCESS_IDENTITY_UNAVAILABLE")
    return {"pid": actual, "creation_filetime": started}


def process_is_same(identity: dict[str, Any]) -> bool:
    try:
        return _win_process_matches(int(identity["pid"]), int(identity["creation_filetime"])) is not False
    except Exception:
        return True  # Unknown identity fails closed as potentially alive.


def _win_process_matches(pid: int, creation_filetime: int) -> bool | None:
    if os.name != "nt":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME))
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x1000 | 0x00100000, False, pid)  # query + synchronize
    if not handle:
        error = ctypes.get_last_error()
        return False if error == 87 else None  # ERROR_INVALID_PARAMETER means no such process.
    try:
        wait = kernel.WaitForSingleObject(handle, 0)
        if wait == 0:
            return False
        if wait != 0x00000102:  # WAIT_TIMEOUT: process is still running.
            return None
        creation, exit_time, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_time), ctypes.byref(kernel_time), ctypes.byref(user_time)):
            return None
        actual = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
        return actual == creation_filetime
    finally:
        kernel.CloseHandle(handle)


def ensure_owned_root(path: Path, *, must_not_exist: bool = False) -> Path:
    base = RUNS_ROOT.resolve()
    resolved = path.resolve(strict=False)
    if resolved == base or not resolved.is_relative_to(base):
        raise WorkflowError("OUTPUT_ROOT_OUTSIDE_OPERATOR_RUNS")
    if any(parent.is_symlink() for parent in (resolved, *resolved.parents) if parent.exists()):
        raise WorkflowError("SYMLINK_OUTPUT_ROOT_REJECTED")
    if must_not_exist and resolved.exists():
        raise WorkflowError("OUTPUT_ROOT_ALREADY_EXISTS")
    return resolved


def _date_manifest(decision_date: str) -> tuple[Path, dict[str, Any], str]:
    try:
        parsed = datetime.strptime(decision_date, "%Y-%m-%d").date()
    except ValueError as exc:
        raise WorkflowError("INVALID_ISO_DATE") from exc
    if parsed.isoformat() != decision_date:
        raise WorkflowError("INVALID_ISO_DATE")
    index = json.loads(SOURCE_INDEX.read_text(encoding="utf-8"))
    refs = {row.get("decision_date"): row for row in index.get("manifests", [])}
    ref = refs.get(decision_date)
    if not isinstance(ref, dict) or ref.get("status") != "READY_FOR_FULL_MATERIALIZATION":
        raise WorkflowError("DATE_SOURCE_MANIFEST_NOT_READY")
    manifest = (ROOT / ref["path"]).resolve()
    if not manifest.is_relative_to(ROOT) or not manifest.is_file():
        raise WorkflowError("DATE_SOURCE_MANIFEST_PATH_INVALID")
    actual = sha256(manifest)
    if actual != ref.get("sha256"):
        raise WorkflowError("DATE_SOURCE_MANIFEST_HASH_MISMATCH")
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    if payload.get("decision_date") != decision_date or payload.get("future_bindings") != 0 or payload.get("cross_date_bindings") != 0:
        raise WorkflowError("DATE_SOURCE_MANIFEST_SCOPE_INVALID")
    return manifest, payload, actual


def _source_identity(manifest_path: Path, manifest_sha: str) -> dict[str, Any]:
    spec = importlib.util.spec_from_file_location("sf_single_operator_orchestrator", ORCHESTRATOR_PATH)
    if spec is None or spec.loader is None:
        raise WorkflowError("ORCHESTRATOR_IMPORT_UNAVAILABLE")
    orchestrator = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = orchestrator
    spec.loader.exec_module(orchestrator)
    sources = {
        "controller": sha256(Path(__file__)),
        "orchestrator": sha256(ORCHESTRATOR_PATH),
        "source_index": sha256(SOURCE_INDEX),
        "date_source_manifest": manifest_sha,
        "multiplier_registry": sha256(MULTIPLIER_REGISTRY),
    }
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT))
    for idx, (_, name, module_name, _, _) in enumerate(orchestrator.STAGES[:13], start=1):
        if not module_name:
            continue
        try:
            spec = importlib.util.find_spec(module_name)
        except Exception as exc:
            raise WorkflowError(f"STAGE_SOURCE_RESOLUTION_FAILED:{name}:{type(exc).__name__}") from exc
        if spec is None or not spec.origin:
            raise WorkflowError("STAGE_SOURCE_MISSING:" + name)
        source_path = Path(spec.origin).resolve()
        if not source_path.is_file():
            raise WorkflowError("STAGE_SOURCE_MISSING:" + name)
        sources[f"stage_{idx:02d}_{name}"] = sha256(source_path)
    for label, path in (
        ("state_history", orchestrator.STATE_PATH),
        ("forecast_history", orchestrator.FORECAST_HISTORY_PATH),
        ("date_surface_authority", orchestrator.SURFACE_ROOT / (manifest_path.stem.removeprefix("manifest_") + ".jsonl")),
        ("multiplier_registry", orchestrator.MULTIPLIER_REGISTRY),
        ("date_overlay", ROOT / "artifacts/current_run/191_historical_forecast_drawdown_overlay_v100/drawdown_overlay.jsonl"),
    ):
        if not path.is_file():
            raise WorkflowError("INPUT_SOURCE_MISSING:" + label)
        sources[label] = sha256(path)
    if manifest_path.stem.removeprefix("manifest_") in TAIL_RUNTIME_TRANSITION_DATES:
        if not TAIL_DRAWDOWN_HISTORY_PATH.is_file() or not TAIL_DRAWDOWN_MODEL_BINDING_PATH.is_file() or not TAIL_DRAWDOWN_POLICY_SOURCE_PATH.is_file():
            raise WorkflowError("TAIL_DRAWDOWN_AUTHORITY_SOURCE_MISSING")
        model_binding = json.loads(TAIL_DRAWDOWN_MODEL_BINDING_PATH.read_text(encoding="utf-8"))
        model_path = Path(model_binding["bound_model_map"]["path"]).resolve()
        if not model_path.is_file():
            raise WorkflowError("TAIL_DRAWDOWN_MODEL_MAP_MISSING")
        sources["tail_drawdown_history"] = sha256(TAIL_DRAWDOWN_HISTORY_PATH)
        sources["tail_drawdown_model_binding"] = sha256(TAIL_DRAWDOWN_MODEL_BINDING_PATH)
        sources["tail_drawdown_model_map"] = sha256(model_path)
        sources["tail_drawdown_policy"] = sha256(TAIL_DRAWDOWN_POLICY_SOURCE_PATH)
    forecast = orchestrator.ACCEPTED_FORECAST_ROOT / f"decision_date={manifest_path.stem.removeprefix('manifest_')}" / "signalforge_calibrated_forecast_replay_v148.jsonl"
    if forecast.is_file():
        sources["date_accepted_forecast"] = sha256(forecast)
    return {"sources": sources, "fingerprint": canonical_sha(sources)}


def _ledger_path(run_root: Path) -> Path:
    return run_root / "workflow_ledger_v100.json"


def _read_ledger(run_root: Path) -> dict[str, Any]:
    path = _ledger_path(run_root)
    if not path.is_file():
        raise WorkflowError("WORKFLOW_LEDGER_MISSING")
    data = json.loads(path.read_text(encoding="utf-8"))
    supplied = data.pop("ledger_sha256", None)
    if supplied != canonical_sha(data):
        raise WorkflowError("WORKFLOW_LEDGER_DIGEST_MISMATCH")
    data["ledger_sha256"] = supplied
    return data


def _write_ledger(run_root: Path, ledger: dict[str, Any]) -> None:
    to_write = dict(ledger)
    to_write.pop("ledger_sha256", None)
    to_write["ledger_sha256"] = canonical_sha(to_write)
    atomic_json(_ledger_path(run_root), to_write)
    ledger.clear()
    ledger.update(to_write)


def _acquire(run_root: Path) -> Path:
    run_root.mkdir(parents=True, exist_ok=True)
    lock = run_root / "operator.lock.json"
    if lock.exists():
        old = json.loads(lock.read_text(encoding="utf-8"))
        if process_is_same(old.get("process_identity", {})):
            raise WorkflowError("RUN_ALREADY_OWNED_BY_LIVE_PROCESS")
        evidence = run_root / "recovery_evidence" / ("stale_lock_" + _recovery_path_token() + ".json")
        evidence.parent.mkdir(parents=True, exist_ok=True)
        os.replace(lock, evidence)
    identity = process_identity()
    payload = {"process_identity": identity, "acquired_utc": now(), "run_root": str(run_root)}
    with lock.open("xb") as stream:
        stream.write((json.dumps(payload, sort_keys=True) + "\n").encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())
    return lock


def _release(lock: Path, state: str) -> None:
    if lock.exists():
        data = json.loads(lock.read_text(encoding="utf-8"))
        data["released_utc"] = now()
        data["terminal_status"] = state
        atomic_json(lock, data)


def _expected_stage_outputs(stage: int, engine_root: Path) -> list[Path]:
    names = STAGE_FILES[stage]
    checkpoint = engine_root / names[0]
    if not checkpoint.is_file():
        return []
    record = json.loads(checkpoint.read_text(encoding="utf-8"))
    if record.get("decision_date") is None and stage not in {3, 4}:
        raise WorkflowError(f"STAGE_{stage}_CHECKPOINT_DATE_MISSING")
    if stage == 2:
        output = Path(record.get("output_path", ""))
        if not output.is_absolute():
            output = engine_root / output.name
        if not output.is_file() or sha256(output) != record.get("output_sha256"):
            raise WorkflowError("STAGE_02_OUTPUT_HASH_MISMATCH")
        return [checkpoint, output]
    if stage == 3:
        if record.get("status") != "COMPLETE":
            raise WorkflowError("STAGE_03_CHECKPOINT_INVALID")
        return [checkpoint]
    if stage == 4:
        source = Path(record.get("source", ""))
        output = engine_root / "forecast.jsonl"
        if record.get("status") != "COMPLETE" or not record.get("reused") or not source.is_file() or not output.is_file():
            raise WorkflowError("STAGE_04_FROZEN_FORECAST_REUSE_UNVERIFIED")
        if not any(part.startswith("decision_date=") for part in source.parts):
            raise WorkflowError("STAGE_04_FORECAST_DATE_BINDING_MISSING")
        if sha256(source) != record.get("source_sha256") or sha256(output) != record.get("source_sha256"):
            raise WorkflowError("STAGE_04_FORECAST_HASH_MISMATCH")
        return [checkpoint, output]
    if stage == 5:
        out = record.get("output", {})
        output = Path(out.get("path", ""))
        if not output.is_file() or sha256(output) != out.get("sha256"):
            raise WorkflowError("STAGE_05_OUTPUT_HASH_MISMATCH")
        return [checkpoint, output]
    if stage == 6:
        output = Path(record.get("output_path", ""))
        if record.get("status") != "COMPLETE" or not output.is_file() or sha256(output) != record.get("output_sha256"):
            raise WorkflowError("STAGE_06_OUTPUT_HASH_MISMATCH")
        return [checkpoint, output]
    if stage == 7:
        outputs = [Path(record.get("eligible_output_path", "")), Path(record.get("non_valuatable_output_path", ""))]
        hashes = [record.get("eligible_output_sha256"), record.get("non_valuatable_output_sha256")]
        if record.get("status") != "COMPLETE" or record.get("unclassified_count") != 0 or any(not p.is_file() or sha256(p) != expected for p, expected in zip(outputs, hashes)):
            raise WorkflowError("STAGE_07_OUTPUT_HASH_MISMATCH")
        return [checkpoint, *outputs]
    if 8 <= stage <= 12:
        outputs = [engine_root / name for name in names[1:]]
        expected = [record.get("forecast_sha256"), record.get("surface_for_valuation_sha256"), record.get("multiplier_authority_sha256"), record.get("valuation_output_sha256")]
        if record.get("status") != "COMPLETE" or any(not p.is_file() or sha256(p) != h for p, h in zip(outputs, expected)):
            raise WorkflowError("STAGE_08_12_OUTPUT_HASH_MISMATCH")
        return [checkpoint, *outputs]
    output = Path(record.get("pareto_output_path", ""))
    if record.get("status") != "COMPLETE" or not output.is_file() or sha256(output) != record.get("pareto_output_sha256"):
        raise WorkflowError("STAGE_13_OUTPUT_HASH_MISMATCH")
    return [checkpoint, output]


def _record_completed_stages(run_root: Path, ledger: dict[str, Any], through: int) -> None:
    engine_root = run_root / "engine"
    for stage in range(2, through + 1):
        if stage in ledger["stages"] and ledger["stages"][str(stage)]["status"] == "COMPLETE_VERIFIED":
            continue
        outputs = _expected_stage_outputs(stage, engine_root)
        if not outputs:
            raise WorkflowError(f"STAGE_{stage}_CHECKPOINT_MISSING_AFTER_ENGINE_RETURN")
        previous = ledger["stages"].get(str(stage), {})
        ledger["stages"][str(stage)] = {
            "stage": STAGE_NAMES[stage], "status": "COMPLETE_VERIFIED", "started_utc": previous.get("started_utc"), "verified_utc": now(),
            "outputs": [{"path": str(p), "bytes": p.stat().st_size, "sha256": sha256(p)} for p in outputs],
            "implementation_fingerprint": ledger["source_identity"]["fingerprint"],
        }
    for stage in range(through + 1, 14):
        current = ledger["stages"][str(stage)]
        if current["status"] != "COMPLETE_VERIFIED":
            current["status"] = "PENDING"


def _verify_completed(ledger: dict[str, Any]) -> None:
    # Fully validated Zstandard retention is an alternate physical carrier for
    # ledger-listed JSONL outputs. Check its immutable receipt and decoded hashes
    # before falling back to the original raw-path contract.
    run_root = Path(ledger.get("run_root", "")).resolve()
    receipt_path = run_root / "zstd_retention_receipt_v101.json"
    if receipt_path.exists():
        from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
        receipt = retention.verify_zstd_retention(
            run_root, str(ledger.get("decision_date")), str(ledger.get("source_manifest_sha256"))
        )
        if ledger.get("status") != "COMPLETE_VERIFIED" or receipt.get("ledger_canonical_sha256") != ledger.get("ledger_sha256"):
            raise WorkflowError("ZSTD_RETENTION_NOT_BOUND_TO_COMPLETE_LEDGER")
        return
    engine_root = Path(ledger["engine_root"])
    for key, row in ledger["stages"].items():
        if row["status"] != "COMPLETE_VERIFIED":
            continue
        expected = _expected_stage_outputs(int(key), engine_root)
        recorded = {str(Path(item["path"]).resolve()): item["sha256"] for item in row.get("outputs", [])}
        for path in expected:
            if str(path.resolve()) not in recorded or recorded[str(path.resolve())] != sha256(path):
                raise WorkflowError(f"STAGE_CHECKPOINT_OR_OUTPUT_DISAGREES_WITH_LEDGER:{key}")
        for output in row.get("outputs", []):
            path = Path(output["path"])
            if not path.is_file() or path.stat().st_size != output["bytes"] or sha256(path) != output["sha256"]:
                raise WorkflowError(f"COMPLETED_STAGE_OUTPUT_CHANGED:{key}")


def _preflight_capacity(path: Path) -> dict[str, int]:
    usage = shutil.disk_usage(path.anchor or ROOT)
    required = CAPACITY_FLOOR_BYTES + CAPACITY_RESERVE_BYTES
    if usage.free < required:
        raise WorkflowError("CAPACITY_FLOOR_OR_RESERVE_FAILED")
    return {"free_bytes": usage.free, "floor_bytes": CAPACITY_FLOOR_BYTES, "reserve_bytes": CAPACITY_RESERVE_BYTES}


def _mark_running(ledger: dict[str, Any], first_stage: int, last_stage: int) -> None:
    stamp = now()
    for stage in range(first_stage, last_stage + 1):
        row = ledger["stages"][str(stage)]
        if row["status"] != "COMPLETE_VERIFIED":
            row.update({"status": "RUNNING", "started_utc": stamp})


def _existing_date_run(decision_date: str) -> Path | None:
    if not RUNS_ROOT.is_dir():
        return None
    for path in RUNS_ROOT.rglob("workflow_ledger_v100.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise WorkflowError("EXISTING_RUN_LEDGER_CORRUPT:" + str(path)) from exc
        if data.get("decision_date") == decision_date:
            return path.parent
    return None


def _same_calculation_identity(previous: dict[str, Any], current: dict[str, Any]) -> bool:
    old_sources = dict(previous.get("sources", {}))
    new_sources = dict(current.get("sources", {}))
    old_sources.pop("controller", None)
    new_sources.pop("controller", None)
    return old_sources == new_sources


def _verified_tail_transition_binding(run_root: Path, ledger: dict[str, Any],
                                      current_identity: dict[str, Any], manifest_path: Path,
                                      manifest_payload: dict[str, Any], manifest_sha: str) -> dict[str, Any] | None:
    """Independently bind this tail-date retry to the appended v111 record."""
    transition_path = Path(run_root).resolve().parent / TAIL_RUNTIME_TRANSITION_FILENAME
    if transition_path.is_symlink() or not transition_path.is_file():
        return None
    try:
        transition = json.loads(transition_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    supplied = transition.pop("canonical_sha256", None)
    if supplied != canonical_sha(transition):
        return None
    transition["canonical_sha256"] = supplied
    date_value = str(ledger.get("decision_date"))
    record = next((x for x in transition.get("tail_date_bindings", [])
                   if x.get("date") == date_value), None)
    old_sources = ledger.get("source_identity", {}).get("sources", {})
    new_sources = current_identity.get("sources", {})
    old_map = record.get("predecessor_source_identity", {}).get("sources", {}) if record else {}
    new_map = record.get("successor_source_identity", {}).get("sources", {}) if record else {}
    changed = sorted(k for k in set(old_sources) | set(new_sources)
                     if old_sources.get(k) != new_sources.get(k))
    expected_changed = ["controller"]
    parent_path = transition_path.parent / "batch_runtime_transition_v111.json"
    try:
        parent = json.loads(parent_path.read_text(encoding="utf-8"))
        parent_canonical = parent.pop("canonical_sha256", None)
        parent_digest_valid = parent_canonical == canonical_sha(parent)
    except Exception:
        parent = {}
        parent_canonical = None
        parent_digest_valid = False
    if (transition.get("schema") != TAIL_RUNTIME_TRANSITION_SCHEMA or
            Path(transition.get("batch_root", "")).resolve() != Path(run_root).resolve().parent or
            date_value not in TAIL_RUNTIME_TRANSITION_DATES or
            transition.get("activation_date") != "2026-08-24" or
            transition.get("completed_prefix_count") != 785 or
            not parent_digest_valid or
            sha256(parent_path) != "8b15ad40d857420846e5cbab8f43e47313d8aa9df040f396456a864a0c1d40e4" or
            parent_canonical != "5b4198b849c8dbde09e299851e74f2fe334667fe4c80d1042d793334b0b07e7e" or
            parent.get("schema") != "signalforge_historical_batch_runtime_transition_v111" or
            transition.get("parent_transition_path") != str(parent_path.resolve()) or
            transition.get("parent_transition_physical_sha256") != sha256(parent_path) or
            transition.get("parent_transition_canonical_sha256") != parent_canonical or
            transition.get("completed_prefix_evidence_canonical_sha256") != canonical_sha(parent.get("completed_prefix_evidence", [])) or
            not isinstance(record, dict) or
            record.get("manifest_path") != str(Path(manifest_path).resolve()) or
            record.get("manifest_sha256") != manifest_sha or
            record.get("manifest_payload_identity") != canonical_sha(manifest_payload) or
            record.get("predecessor_source_identity") != ledger.get("source_identity") or
            record.get("successor_source_identity") != current_identity or
            old_map != old_sources or new_map != new_sources or
            changed != expected_changed or
            record.get("changed_source_keys") != expected_changed or
            record.get("predecessor_source_identity") != next((x.get("successor_source_identity") for x in parent.get("tail_date_bindings", []) if x.get("date") == date_value), None) or
            transition.get("supersedes_unactivated_transition") != "v111" or
            any(k.startswith("stage_") and old_sources.get(k) != new_sources.get(k) for k in old_sources) or
            old_sources.get("orchestrator") != transition.get("predecessor_orchestrator_sha256") or
            new_sources.get("orchestrator") != transition.get("successor_orchestrator_sha256") or
            old_sources.get("controller") != transition.get("predecessor_single_date_controller_sha256") or
            new_sources.get("controller") != transition.get("successor_single_date_controller_sha256")):
        return None
    return transition


def run(date: str, output_root: Path, *, stop_after_stage: int = 13,
        storage_guard: Any | None = None) -> dict[str, Any]:
    if stop_after_stage not in {7, 13}:
        raise WorkflowError("STOP_STAGE_MUST_BE_7_OR_13")
    run_root = ensure_owned_root(output_root, must_not_exist=True)
    previous = _existing_date_run(date)
    if previous is not None:
        raise WorkflowError("DATE_ALREADY_HAS_OPERATOR_RUN:" + str(previous))
    manifest, manifest_payload, manifest_sha = _date_manifest(date)
    source_identity = _source_identity(manifest, manifest_sha)
    capacity = _preflight_capacity(run_root)
    run_root.mkdir(parents=True, exist_ok=False)
    stages = {str(i): {"stage": STAGE_NAMES[i], "status": "PENDING", "outputs": []} for i in range(2, 14)}
    ledger = {"schema": "signalforge_single_operator_historical_workflow_v100", "run_id": run_root.name, "decision_date": date, "run_root": str(run_root), "engine_root": str(run_root / "engine"), "source_manifest": str(manifest), "source_manifest_sha256": manifest_sha, "manifest_payload_identity": canonical_sha(manifest_payload), "source_identity": source_identity, "capacity_admission": capacity, "status": "PENDING", "stages": stages, "created_utc": now(), "updated_utc": now(), "completion_class": "ISOLATED_RESEARCH_ONLY_NOT_CANONICALLY_ACCEPTED"}
    _write_ledger(run_root, ledger)
    lock = _acquire(run_root)
    try:
        ledger["status"] = "RUNNING"
        ledger["active_process"] = process_identity()
        _mark_running(ledger, 2, stop_after_stage)
        ledger["updated_utc"] = now()
        _write_ledger(run_root, ledger)
        if storage_guard is None:
            result = _invoke_engine(date, manifest, Path(ledger["engine_root"]), stop_after_stage)
        else:
            result = _invoke_engine(date, manifest, Path(ledger["engine_root"]), stop_after_stage,
                                    storage_guard=storage_guard)
        expected = "STAGE_07_COMPLETE" if stop_after_stage == 7 else "STAGE_13_COMPLETE"
        if result.get("status") != expected:
            raise WorkflowError("ENGINE_RETURNED_UNEXPECTED_BOUNDARY:" + str(result.get("status")))
        _record_completed_stages(run_root, ledger, stop_after_stage)
        ledger["status"] = "INTERRUPTED" if stop_after_stage == 7 else "COMPLETE_VERIFIED"
        ledger["termination"] = "CONTROLLED_STAGE_BOUNDARY" if stop_after_stage == 7 else "STAGES_02_THROUGH_13_COMPLETE"
        ledger["engine_status"] = result.get("status")
        if result.get("session_role") == "RIGHT_CENSORED":
            ledger["session_role"] = "RIGHT_CENSORED"
            ledger["outcome_availability"] = result.get("outcome_availability")
        ledger["updated_utc"] = now()
        _write_ledger(run_root, ledger)
        return ledger
    except Exception as exc:
        storage_paused = _is_storage_pause(exc)
        ledger["status"] = "INTERRUPTED" if storage_paused else "FAILED"
        for row in ledger.get("stages", {}).values():
            if row.get("status") == "RUNNING":
                row["status"] = "INTERRUPTED" if storage_paused else "FAILED"
                row["interrupted_utc" if storage_paused else "failed_utc"] = now()
        ledger["error"] = {"type": type(exc).__name__, "message": str(exc)[:2000], "timestamp_utc": now()}
        if storage_paused:
            ledger["termination"] = "STORAGE_PAUSED_MINIMUM_FREE_SPACE_FLOOR"
        ledger["updated_utc"] = now()
        _write_ledger(run_root, ledger)
        raise
    finally:
        _release(lock, ledger.get("status", "UNKNOWN"))


def _invoke_engine(date: str, manifest: Path, engine_root: Path, stop_after: int,
                   storage_guard: Any | None = None) -> dict[str, Any]:
    spec = importlib.util.spec_from_file_location("sf_single_operator_orchestrator_runtime", ORCHESTRATOR_PATH)
    if spec is None or spec.loader is None:
        raise WorkflowError("ORCHESTRATOR_IMPORT_UNAVAILABLE")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    if storage_guard is None:
        return module.run_historical_decision_date(date, manifest, engine_root, MULTIPLIER_REGISTRY,
                                                   execute=True, max_stage=stop_after)
    from tools.workflow.historical_replay.guarded_stage_output_writer_v101 import guarded_stage_output_writes
    with guarded_stage_output_writes(engine_root, storage_guard):
        return module.run_historical_decision_date(date, manifest, engine_root, MULTIPLIER_REGISTRY,
                                                   execute=True, max_stage=stop_after,
                                                   storage_guard=storage_guard)


def resume(output_root: Path, *, storage_guard: Any | None = None) -> dict[str, Any]:
    run_root = ensure_owned_root(output_root)
    ledger = _read_ledger(run_root)
    if ledger.get("status") not in {"INTERRUPTED", "FAILED", "RUNNING"}:
        raise WorkflowError("RUN_NOT_RESUMABLE")
    manifest, payload, manifest_sha = _date_manifest(ledger["decision_date"])
    current_identity = _source_identity(manifest, manifest_sha)
    if canonical_sha(payload) != ledger["manifest_payload_identity"]:
        raise WorkflowError("SOURCE_OR_DATE_MANIFEST_IDENTITY_CHANGED")
    same_identity = _same_calculation_identity(ledger["source_identity"], current_identity)
    transition = None if same_identity else _verified_tail_transition_binding(
        run_root, ledger, current_identity, manifest, payload, manifest_sha
    )
    if not same_identity and transition is None:
        raise WorkflowError("SOURCE_OR_DATE_MANIFEST_IDENTITY_CHANGED")
    old_controller_hash = ledger["source_identity"].get("sources", {}).get("controller")
    new_controller_hash = current_identity.get("sources", {}).get("controller")
    if old_controller_hash != new_controller_hash or transition is not None:
        action = "OPERATOR_VERSIONED_TAIL_RUNTIME_TRANSITION_APPLIED" if transition is not None else "OPERATOR_CONTROLLER_HASH_UPDATED_WITH_CALCULATION_SOURCES_UNCHANGED"
        ledger.setdefault("recovery_actions", []).append({"action": action, "changed_source_keys": ["controller", "orchestrator"] if transition is not None else ["controller"], "previous_controller_sha256": old_controller_hash, "current_controller_sha256": new_controller_hash, "transition_canonical_sha256": transition.get("canonical_sha256") if transition else None, "timestamp_utc": now()})
        ledger["source_identity"] = current_identity
        _write_ledger(run_root, ledger)
    _preflight_capacity(run_root)
    lock = _acquire(run_root)
    try:
        if ledger.get("status") == "RUNNING" and process_is_same(ledger.get("active_process", {})):
            raise WorkflowError("RUN_ALREADY_OWNED_BY_LIVE_PROCESS")
        try:
            _verify_completed(ledger)
            # The engine can recover each checkpointed stage through Stage 07.
            # Stage 08-12 is one composite operation and is deliberately rerun
            # as a unit when interrupted; incomplete bytes are retained below.
            _record_completed_stages(run_root, ledger, 7)
            engine_root = Path(ledger["engine_root"])
            recovery_root = run_root / "recovery_evidence"
            incomplete_stage_recoveries = _incomplete_stage_recovery_journals(recovery_root) if recovery_root.exists() else []
            if len(incomplete_stage_recoveries) > 1:
                raise WorkflowError("MULTIPLE_INCOMPLETE_STAGE_RECOVERY_JOURNALS")
            if incomplete_stage_recoveries:
                journal_path = incomplete_stage_recoveries[0]
                journal = _read_stage_recovery_journal(journal_path, run_root)
                _finish_stage_recovery_journal(journal_path, journal, run_root)
                _record_stage_recovery_action(run_root, ledger, journal_path, journal)
            incomplete_recoveries = _incomplete_composite_recovery_journals(recovery_root) if recovery_root.exists() else []
            if len(incomplete_recoveries) > 1:
                raise WorkflowError("MULTIPLE_INCOMPLETE_COMPOSITE_RECOVERY_JOURNALS")
            if incomplete_recoveries:
                journal_path = incomplete_recoveries[0]
                journal = _read_composite_recovery_journal(journal_path, run_root)
                _finish_composite_recovery_journal(journal_path, journal, run_root)
                _record_composite_recovery_action(run_root, ledger, journal_path, journal)
            if (engine_root / "13_PARETO_RETENTION.COMPLETE.json").exists():
                try:
                    for stage in range(8, 14):
                        _expected_stage_outputs(stage, engine_root)
                    _record_completed_stages(run_root, ledger, 13)
                    ledger["status"] = "COMPLETE_VERIFIED"
                    ledger["termination"] = "RECOVERED_VERIFIED_STAGE_13_CHECKPOINT"
                    ledger["updated_utc"] = now()
                    _write_ledger(run_root, ledger)
                    return ledger
                except WorkflowError:
                    _preserve_and_restart_from_earliest_unverified(run_root, ledger)
            elif (engine_root / "08_12_VALUATION.COMPLETE.json").exists():
                _preserve_composite_stage_for_rerun(run_root, ledger)
        except WorkflowError:
            _preserve_and_restart_from_earliest_unverified(run_root, ledger)
        earliest = next((int(key) for key in map(str, range(2, 14)) if ledger["stages"][key]["status"] != "COMPLETE_VERIFIED"), 14)
        if earliest > 13:
            _write_ledger(run_root, ledger)
            return ledger
        ledger["status"] = "RUNNING"
        ledger["active_process"] = process_identity()
        _mark_running(ledger, earliest, 13)
        ledger["updated_utc"] = now()
        _write_ledger(run_root, ledger)
        if storage_guard is None:
            result = _invoke_engine(ledger["decision_date"], manifest, Path(ledger["engine_root"]), 13)
        else:
            result = _invoke_engine(ledger["decision_date"], manifest, Path(ledger["engine_root"]), 13,
                                    storage_guard=storage_guard)
        if result.get("status") != "STAGE_13_COMPLETE":
            raise WorkflowError("ENGINE_DID_NOT_REACH_STAGE_13")
        _record_completed_stages(run_root, ledger, 13)
        ledger["status"] = "COMPLETE_VERIFIED"
        ledger["termination"] = "STAGES_02_THROUGH_13_COMPLETE"
        ledger["engine_status"] = result.get("status")
        if result.get("session_role") == "RIGHT_CENSORED":
            ledger["session_role"] = "RIGHT_CENSORED"
            ledger["outcome_availability"] = result.get("outcome_availability")
        ledger["completed_utc"] = now()
        ledger["updated_utc"] = now()
        _write_ledger(run_root, ledger)
        return ledger
    except Exception as exc:
        storage_paused = _is_storage_pause(exc)
        ledger["status"] = "INTERRUPTED" if storage_paused else "FAILED"
        for row in ledger.get("stages", {}).values():
            if row.get("status") == "RUNNING":
                row["status"] = "INTERRUPTED" if storage_paused else "FAILED"
                row["interrupted_utc" if storage_paused else "failed_utc"] = now()
        ledger["error"] = {"type": type(exc).__name__, "message": str(exc)[:2000], "timestamp_utc": now()}
        if storage_paused:
            ledger["termination"] = "STORAGE_PAUSED_MINIMUM_FREE_SPACE_FLOOR"
        ledger["updated_utc"] = now()
        _write_ledger(run_root, ledger)
        raise
    finally:
        _release(lock, ledger.get("status", "UNKNOWN"))


def _preserve_and_restart_from_earliest_unverified(run_root: Path, ledger: dict[str, Any]) -> None:
    engine_root = Path(ledger["engine_root"])
    earliest = 2
    for stage in range(2, 14):
        row = ledger["stages"][str(stage)]
        if row["status"] == "COMPLETE_VERIFIED":
            try:
                _expected_stage_outputs(stage, engine_root)
                continue
            except Exception:
                earliest = stage
                break
        earliest = stage
        break
    recovery_root = run_root / "recovery_evidence"
    recovery_root.mkdir(parents=True, exist_ok=True)
    active = _incomplete_stage_recovery_journals(recovery_root)
    if len(active) > 1:
        raise WorkflowError("MULTIPLE_INCOMPLETE_STAGE_RECOVERY_JOURNALS")
    if active:
        journal_path = active[0]
        journal = _read_stage_recovery_journal(journal_path, run_root)
        _finish_stage_recovery_journal(journal_path, journal, run_root)
        _record_stage_recovery_action(run_root, ledger, journal_path, journal)
        evidence = Path(journal["evidence_root"])
        first_stage = int(journal["earliest_stage"])
    else:
        token, evidence, journal_path = _new_stage_recovery_paths(run_root, earliest)
        files = []
        seen: set[str] = set()
        for stage in range(earliest, 14):
            for name in STAGE_FILES[stage]:
                source = engine_root / name
                if source.is_symlink():
                    raise WorkflowError("STAGE_RECOVERY_OUTPUT_LINKED:" + name)
                if source.is_file() and name not in seen:
                    seen.add(name)
                    files.append({"name": name, "bytes": source.stat().st_size,
                                  "sha256": sha256(source), "status": "PENDING"})
        prior = _existing_prior_stage_evidence(run_root, ledger, earliest)
        if not files:
            # It is valid for the engine to have failed before producing an output.
            # Keep the recovery boundary in the ledger; never invent a marker.
            if prior:
                evidence = Path(prior[0]["path"]).parent
            else:
                evidence.mkdir(parents=True, exist_ok=True)
            for stage in range(earliest, 14):
                ledger["stages"][str(stage)] = {
                    "stage": STAGE_NAMES[stage], "status": "INTERRUPTED", "outputs": [],
                    "preserved_evidence": str(evidence),
                }
            actions = ledger.setdefault("recovery_actions", [])
            if not any(item.get("action") == "PRESERVE_UNVERIFIED_STAGE_OUTPUTS" and
                       item.get("earliest_stage") == earliest and
                       (item.get("recovery_journal") or item.get("evidence_root") == str(evidence))
                       for item in actions):
                actions.append({
                    "action": "PRESERVE_UNVERIFIED_STAGE_OUTPUTS", "earliest_stage": earliest,
                    "evidence_root": str(evidence), "preserved_files": [],
                    "retained_prior_evidence": prior, "timestamp_utc": now(),
                })
            return
        journal = {
            "schema": STAGE_RECOVERY_SCHEMA, "run_root": str(run_root.resolve()),
            "engine_root": str(engine_root.resolve()), "decision_date": ledger.get("decision_date"),
            "earliest_stage": earliest, "evidence_root": str(evidence.resolve()),
            "state": "IN_PROGRESS", "files": files, "retained_prior_evidence": prior,
            "created_utc": now(),
        }
        _write_composite_recovery_journal(journal_path, journal)
        evidence.mkdir(parents=False, exist_ok=False)
        _finish_stage_recovery_journal(journal_path, journal, run_root)
        _record_stage_recovery_action(run_root, ledger, journal_path, journal)
        first_stage = earliest

    for stage in range(first_stage, 14):
        ledger["stages"][str(stage)] = {
            "stage": STAGE_NAMES[stage], "status": "INTERRUPTED", "outputs": [],
            "preserved_evidence": str(evidence),
        }


def _new_stage_recovery_paths(run_root: Path, earliest: int) -> tuple[str, Path, Path]:
    recovery_root = run_root / "recovery_evidence"
    for _ in range(64):
        token = uuid.uuid4().hex[:8]
        evidence = recovery_root / f"s{token}"
        journal = recovery_root / f"r{token}.json"
        targets = [evidence / name for stage in range(earliest, 14) for name in STAGE_FILES[stage]]
        if (any(len(str(path.absolute())) > STAGE_RECOVERY_MAX_PATH_CHARS for path in targets) or
                len(str(journal.absolute())) > STAGE_RECOVERY_MAX_PATH_CHARS):
            raise WorkflowError("STAGE_RECOVERY_PATH_EXCEEDS_WINDOWS_SAFE_LIMIT")
        if not evidence.exists() and not journal.exists():
            return token, evidence, journal
    raise WorkflowError("STAGE_RECOVERY_PATH_COLLISION_LIMIT")


def _existing_prior_stage_evidence(run_root: Path, ledger: dict[str, Any], earliest: int) -> list[dict[str, Any]]:
    """Hash prior partial-recovery files without promoting them to stage outputs."""
    wanted = {name for stage in range(earliest, 14) for name in STAGE_FILES[stage]}
    found: dict[str, Path] = {}
    recovery_root = (run_root / "recovery_evidence").resolve()
    bases: set[Path] = set()
    for action in ledger.get("recovery_actions", []):
        raw = action.get("evidence_root")
        if not raw:
            continue
        base = Path(raw)
        try:
            base.resolve().relative_to(recovery_root)
        except ValueError:
            continue
        if base.is_symlink() or not base.is_dir():
            continue
        bases.add(base.resolve())
    if recovery_root.is_dir():
        for base in recovery_root.iterdir():
            if (base.is_symlink() or not base.is_dir() or
                    not (base.name.startswith("stage_") or re.fullmatch(r"s(?:[0-9a-f]{8}|812_[0-9a-f]{8})", base.name))):
                continue
            bases.add(base.resolve())
    for base in sorted(bases):
        for name in wanted:
            path = base / name
            if path.is_symlink() or not path.is_file():
                continue
            if name in found and found[name] != path:
                raise WorkflowError("STAGE_RECOVERY_PRIOR_EVIDENCE_AMBIGUOUS:" + name)
            found[name] = path
    return [{"path": str(path.resolve()), "name": name, "bytes": path.stat().st_size,
             "sha256": sha256(path)} for name, path in sorted(found.items())]


def _new_stage_recovery_journals(recovery_root: Path) -> list[Path]:
    paths = sorted(recovery_root.glob("r????????.json"))
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise WorkflowError("STAGE_RECOVERY_JOURNAL_LINKED_OR_INVALID")
        _read_stage_recovery_journal(path, recovery_root.parent)
    return paths


def _incomplete_stage_recovery_journals(recovery_root: Path) -> list[Path]:
    return [path for path in _new_stage_recovery_journals(recovery_root)
            if _read_stage_recovery_journal(path, recovery_root.parent).get("state") == "IN_PROGRESS"]


def _read_stage_recovery_journal(path: Path, run_root: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkflowError("STAGE_RECOVERY_JOURNAL_MALFORMED:" + path.name) from exc
    earliest = value.get("earliest_stage")
    token = path.stem.removeprefix("r") if isinstance(earliest, int) else ""
    recovery_root = (run_root / "recovery_evidence").resolve()
    evidence = Path(value.get("evidence_root", ""))
    try:
        path.parent.resolve().relative_to(recovery_root)
        evidence.resolve().relative_to(recovery_root)
    except ValueError as exc:
        raise WorkflowError("STAGE_RECOVERY_JOURNAL_ESCAPES_RUN_ROOT") from exc
    allowed = {name for stage in range(earliest, 14) for name in STAGE_FILES[stage]} if isinstance(earliest, int) and 2 <= earliest <= 13 else set()
    files = value.get("files")
    prior = value.get("retained_prior_evidence", [])
    if (value.get("schema") != STAGE_RECOVERY_SCHEMA or
            Path(value.get("run_root", "")).resolve() != run_root.resolve() or
            Path(value.get("engine_root", "")).resolve() != (run_root / "engine").resolve() or
            value.get("state") not in {"IN_PROGRESS", "COMPLETE"} or not token or
            not re.fullmatch(r"[0-9a-f]{8}", token) or evidence.name != f"s{token}" or
            path.name != f"r{token}.json" or evidence.is_symlink() or
            len(str(evidence.absolute())) > STAGE_RECOVERY_MAX_PATH_CHARS or
            not isinstance(files, list) or not files or
            any(not isinstance(item, dict) or item.get("name") not in allowed or
                item.get("status") not in {"PENDING", "MOVED"} or
                not isinstance(item.get("bytes"), int) or item["bytes"] < 0 or
                not isinstance(item.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                for item in files) or len({item["name"] for item in files}) != len(files) or
            not isinstance(prior, list) or
            any(not isinstance(item, dict) or Path(item.get("path", "")).is_symlink() or
                Path(item.get("path", "")).name != item.get("name") or item.get("name") not in allowed or
                not isinstance(item.get("bytes"), int) or not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", "")))
                for item in prior) or
            (value.get("state") == "COMPLETE" and any(item["status"] != "MOVED" for item in files))):
        raise WorkflowError("STAGE_RECOVERY_JOURNAL_BINDING_OR_INVENTORY_INVALID")
    for item in prior:
        try:
            Path(item["path"]).resolve().relative_to(recovery_root)
        except ValueError as exc:
            raise WorkflowError("STAGE_RECOVERY_PRIOR_EVIDENCE_ESCAPES_RUN_ROOT") from exc
    return value


def _finish_stage_recovery_journal(journal_path: Path, journal: dict[str, Any], run_root: Path) -> None:
    engine = run_root / "engine"
    evidence = Path(journal["evidence_root"])
    for item in journal["retained_prior_evidence"]:
        path = Path(item["path"])
        if (path.is_symlink() or not path.is_file() or path.stat().st_size != item["bytes"] or
                sha256(path) != item["sha256"]):
            raise WorkflowError("STAGE_RECOVERY_PRIOR_EVIDENCE_CHANGED:" + item["name"])
    for item in journal["files"]:
        source, target = engine / item["name"], evidence / item["name"]
        source_ok = source.is_file() and not source.is_symlink() and source.stat().st_size == item["bytes"] and sha256(source) == item["sha256"]
        target_ok = target.is_file() and not target.is_symlink() and target.stat().st_size == item["bytes"] and sha256(target) == item["sha256"]
        if item["status"] == "MOVED":
            if source.exists() or not target_ok:
                raise WorkflowError("STAGE_RECOVERY_COMPLETED_EVIDENCE_MISMATCH:" + item["name"])
            continue
        if source_ok and not target.exists():
            os.replace(source, target)
        elif source.exists() or not target_ok:
            raise WorkflowError("STAGE_RECOVERY_SOURCE_TARGET_IDENTITY_CONFLICT:" + item["name"])
        if not target.is_file() or target.is_symlink() or target.stat().st_size != item["bytes"] or sha256(target) != item["sha256"]:
            raise WorkflowError("STAGE_RECOVERY_MOVE_DID_NOT_PUBLISH:" + item["name"])
        item["status"] = "MOVED"
        _write_composite_recovery_journal(journal_path, journal)
    journal["state"] = "COMPLETE"
    _write_composite_recovery_journal(journal_path, journal)


def _record_stage_recovery_action(run_root: Path, ledger: dict[str, Any],
                                  journal_path: Path, journal: dict[str, Any]) -> None:
    action = {
        "action": "PRESERVE_UNVERIFIED_STAGE_OUTPUTS", "earliest_stage": journal["earliest_stage"],
        "evidence_root": journal["evidence_root"], "recovery_journal": str(journal_path.resolve()),
        "recovery_journal_sha256": sha256(journal_path),
        "preserved_files": [{"name": item["name"], "bytes": item["bytes"], "sha256": item["sha256"]}
                            for item in journal["files"]],
        "retained_prior_evidence": journal["retained_prior_evidence"], "timestamp_utc": now(),
    }
    actions = ledger.setdefault("recovery_actions", [])
    if not any(item.get("recovery_journal") == action["recovery_journal"] for item in actions):
        actions.append(action)


def _preserve_composite_stage_for_rerun(run_root: Path, ledger: dict[str, Any]) -> None:
    engine_root = Path(ledger["engine_root"])
    marker = engine_root / STAGE_FILES[8][0]
    if marker.is_symlink() or not marker.is_file():
        raise WorkflowError("COMPOSITE_STAGE_COMPLETION_MARKER_MISSING_OR_LINKED")
    recovery_root = run_root / "recovery_evidence"
    recovery_root.mkdir(parents=True, exist_ok=True)
    active = _incomplete_composite_recovery_journals(recovery_root)
    if len(active) > 1:
        raise WorkflowError("MULTIPLE_INCOMPLETE_COMPOSITE_RECOVERY_JOURNALS")
    if active:
        journal_path = active[0]
        journal = _read_composite_recovery_journal(journal_path, run_root)
    else:
        token, evidence, journal_path = _new_composite_recovery_paths(run_root)
        files = []
        for name in STAGE_FILES[8]:
            source = engine_root / name
            if source.is_symlink():
                raise WorkflowError("COMPOSITE_STAGE_OUTPUT_LINKED:" + name)
            if source.is_file():
                identity = {"bytes": source.stat().st_size, "sha256": sha256(source)}
                files.append({"name": name, **identity, "status": "PENDING"})
        if not any(item["name"] == marker.name for item in files):
            raise WorkflowError("COMPOSITE_STAGE_COMPLETION_MARKER_NOT_IN_RECOVERY_INVENTORY")
        journal = {
            "schema": COMPOSITE_RECOVERY_SCHEMA,
            "run_root": str(run_root.resolve()),
            "engine_root": str(engine_root.resolve()),
            "decision_date": ledger.get("decision_date"),
            "evidence_root": str(evidence.resolve()),
            "state": "IN_PROGRESS",
            "files": files,
            "created_utc": now(),
        }
        _write_composite_recovery_journal(journal_path, journal)
        evidence.mkdir(parents=False, exist_ok=False)

    _finish_composite_recovery_journal(journal_path, journal, run_root)
    _record_composite_recovery_action(run_root, ledger, journal_path, journal)


def _record_composite_recovery_action(run_root: Path, ledger: dict[str, Any],
                                      journal_path: Path, journal: dict[str, Any]) -> None:
    evidence = Path(journal["evidence_root"])
    for stage in range(8, 14):
        ledger["stages"][str(stage)] = {
            "stage": STAGE_NAMES[stage], "status": "INTERRUPTED", "outputs": [],
            "preserved_evidence": str(evidence),
        }
    action = {
        "action": "PRESERVE_AND_RERUN_COMPOSITE_STAGE_08_12",
        "earliest_stage": 8,
        "evidence_root": str(evidence),
        "recovery_journal": str(journal_path),
        "recovery_journal_sha256": sha256(journal_path),
        "timestamp_utc": now(),
    }
    actions = ledger.setdefault("recovery_actions", [])
    if not any(item.get("recovery_journal") == str(journal_path) for item in actions):
        actions.append(action)


def _incomplete_composite_recovery_journals(recovery_root: Path) -> list[Path]:
    journals = []
    for path in recovery_root.glob("c812_*.json"):
        if path.is_symlink() or not path.is_file():
            raise WorkflowError("COMPOSITE_RECOVERY_JOURNAL_LINKED_OR_INVALID")
        value = _read_composite_recovery_journal(path, recovery_root.parent)
        if value.get("state") == "IN_PROGRESS":
            journals.append(path)
    return sorted(journals)


def _new_composite_recovery_paths(run_root: Path) -> tuple[str, Path, Path]:
    recovery_root = run_root / "recovery_evidence"
    for _ in range(64):
        token = uuid.uuid4().hex[:8]
        evidence = recovery_root / ("s812_" + token)
        journal = recovery_root / ("c812_" + token + ".json")
        required_paths = [evidence / name for name in STAGE_FILES[8]]
        if any(len(str(path.absolute())) > COMPOSITE_RECOVERY_MAX_PATH_CHARS for path in required_paths):
            raise WorkflowError("COMPOSITE_RECOVERY_PATH_EXCEEDS_WINDOWS_SAFE_LIMIT")
        if len(str(journal.absolute())) > COMPOSITE_RECOVERY_MAX_PATH_CHARS:
            raise WorkflowError("COMPOSITE_RECOVERY_JOURNAL_PATH_EXCEEDS_WINDOWS_SAFE_LIMIT")
        if not evidence.exists() and not journal.exists():
            return token, evidence, journal
    raise WorkflowError("COMPOSITE_RECOVERY_PATH_COLLISION_LIMIT")


def _read_composite_recovery_journal(path: Path, run_root: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkflowError("COMPOSITE_RECOVERY_JOURNAL_MALFORMED:" + path.name) from exc
    recovery_root = (run_root / "recovery_evidence").resolve()
    evidence = Path(value.get("evidence_root", ""))
    try:
        path.parent.resolve().relative_to(recovery_root)
    except ValueError as exc:
        raise WorkflowError("COMPOSITE_RECOVERY_JOURNAL_ESCAPES_RUN_ROOT") from exc
    try:
        evidence.resolve().relative_to(recovery_root)
    except ValueError as exc:
        raise WorkflowError("COMPOSITE_RECOVERY_EVIDENCE_ESCAPES_RUN_ROOT") from exc
    token = path.stem.removeprefix("c812_")
    if (value.get("schema") != COMPOSITE_RECOVERY_SCHEMA or
            Path(value.get("run_root", "")).resolve() != run_root.resolve() or
            Path(value.get("engine_root", "")).resolve() != (run_root / "engine").resolve() or
            not token or evidence.name != "s812_" + token or
            path.name != "c812_" + token + ".json" or evidence.is_symlink() or
            value.get("state") not in {"IN_PROGRESS", "COMPLETE"} or
            len(str(evidence.absolute())) > COMPOSITE_RECOVERY_MAX_PATH_CHARS):
        raise WorkflowError("COMPOSITE_RECOVERY_JOURNAL_BINDING_INVALID")
    files = value.get("files")
    allowed = set(STAGE_FILES[8])
    if (not isinstance(files, list) or not files or
            any(not isinstance(item, dict) or item.get("name") not in allowed or item.get("status") not in {"PENDING", "MOVED"} or
                not isinstance(item.get("bytes"), int) or item["bytes"] < 0 or
                not isinstance(item.get("sha256"), str) or len(item["sha256"]) != 64 or
                any(char not in "0123456789abcdef" for char in item["sha256"])
                for item in files) or
            len({item["name"] for item in files}) != len(files) or
            STAGE_FILES[8][0] not in {item["name"] for item in files} or
            (value.get("state") == "COMPLETE" and any(item["status"] != "MOVED" for item in files))):
        raise WorkflowError("COMPOSITE_RECOVERY_JOURNAL_FILE_INVENTORY_INVALID")
    return value


def _write_composite_recovery_journal(path: Path, value: dict[str, Any]) -> None:
    from tools.workflow.historical_replay import guarded_stage_output_writer_v101 as writer
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name("j" + uuid.uuid4().hex[:8] + ".tmp")
    payload = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    with temporary.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    writer._windows_replace(
        temporary, path,
        expected_source=writer._file_identity(temporary),
        expected_destination=writer._file_identity(path),
    )


def _finish_composite_recovery_journal(journal_path: Path, journal: dict[str, Any], run_root: Path) -> None:
    from tools.workflow.historical_replay import guarded_stage_output_writer_v101 as writer
    journal = _read_composite_recovery_journal(journal_path, run_root)
    engine_root = run_root / "engine"
    evidence = Path(journal["evidence_root"])
    evidence.mkdir(parents=True, exist_ok=True)
    if journal["state"] == "COMPLETE":
        for item in journal["files"]:
            if writer._file_identity(evidence / item["name"]) != {"bytes": item["bytes"], "sha256": item["sha256"]}:
                raise WorkflowError("COMPOSITE_RECOVERY_COMPLETED_EVIDENCE_MISMATCH:" + item["name"])
        return
    for item in journal["files"]:
        source = engine_root / item["name"]
        target = evidence / item["name"]
        expected = {"bytes": item["bytes"], "sha256": item["sha256"]}
        source_identity = writer._file_identity(source)
        target_identity = writer._file_identity(target)
        if source_identity == expected and target_identity is None:
            writer._windows_replace(source, target, expected_source=expected, expected_destination=None)
            target_identity = writer._file_identity(target)
            source_identity = writer._file_identity(source)
        if source_identity is None and target_identity == expected:
            item["status"] = "MOVED"
        elif source_identity == expected and target_identity is None:
            raise WorkflowError("COMPOSITE_RECOVERY_MOVE_DID_NOT_PUBLISH:" + item["name"])
        else:
            raise WorkflowError("COMPOSITE_RECOVERY_SOURCE_TARGET_IDENTITY_CONFLICT:" + item["name"])
        journal["state"] = "IN_PROGRESS"
        _write_composite_recovery_journal(journal_path, journal)
    journal["state"] = "COMPLETE"
    journal["completed_utc"] = now()
    _write_composite_recovery_journal(journal_path, journal)


def status(output_root: Path) -> dict[str, Any]:
    return _read_ledger(ensure_owned_root(output_root))


def cleanup_report(output_root: Path) -> dict[str, Any]:
    run_root = ensure_owned_root(output_root)
    ledger = _read_ledger(run_root)
    # Cleanup reporting remains an inventory operation for active/incomplete
    # ledgers. If this run uses archived outputs, validate that alternate
    # carrier before describing its artifacts; raw-only reports retain the
    # original read-only behavior.
    if (run_root / "zstd_retention_receipt_v101.json").is_file():
        _verify_completed(ledger)
    report_path = run_root / "cleanup_report_v100.json"
    referenced = {str(Path(item["path"]).resolve()): key for key, stage in ledger["stages"].items() for item in stage.get("outputs", [])}
    rows = []
    for path in sorted(p for p in run_root.rglob("*") if p.is_file()):
        if path.resolve() == report_path.resolve():
            continue  # A report cannot contain its own final physical hash.
        if path.name.startswith("operator.lock.json.pending.") or ".pending." in path.name or path.name.endswith(".pending"):
            classification = "INCOMPLETE_CONTROL_EVIDENCE"
        elif "recovery_evidence" in path.parts:
            classification = "FAILED_OR_INTERRUPTED_EVIDENCE"
        elif path.name == "zstd_retention_receipt_v101.json":
            classification = "ZSTD_RETENTION_RECEIPT_REQUIRED_FOR_COMPLETED_DATE_VERIFICATION"
        elif path.name == "zstd_retention_journal_v101.json":
            classification = "ZSTD_RETENTION_RECOVERY_JOURNAL"
        elif path.name == "raw_retirement_journal_v100.json":
            classification = "RAW_RETIREMENT_PER_FILE_RECOVERY_JOURNAL"
        elif path.name == "zstd_retention_v101.lock":
            classification = "ZSTD_RETENTION_SERIALIZATION_LOCK_EVIDENCE"
        elif "storage_archives_v101" in path.parts:
            classification = "ZSTD_ARCHIVE_REQUIRED_FOR_COMPLETED_DATE_VERIFICATION"
        elif str(path.resolve()) in referenced:
            classification = "REFERENCED_VERIFIED_STAGE_OUTPUT"
        elif path.name == "workflow_ledger_v100.json":
            classification = "ACTIVE_WORKFLOW_LEDGER"
        elif path.name == "result_v100.json":
            classification = "RUN_RESULT_RECORD"
        elif path.name == "operator.lock.json":
            lock_record = json.loads(path.read_text(encoding="utf-8"))
            classification = "RELEASED_OPERATOR_LOCK_EVIDENCE" if lock_record.get("released_utc") else "ACTIVE_OPERATOR_LOCK"
        else:
            classification = "UNCLASSIFIED_REQUIRES_OPERATOR_REVIEW"
        rows.append({"path": str(path), "bytes": path.stat().st_size, "sha256": sha256(path), "owner_run": ledger["run_id"], "decision_date": ledger["decision_date"], "stage": referenced.get(str(path.resolve())), "classification": classification, "references": [k for k, stage in ledger["stages"].items() for item in stage.get("outputs", []) if str(Path(item["path"]).resolve()) == str(path.resolve())], "disposition_recommendation": "RETAIN; operator review required; no automatic deletion"})
    report = {"schema": "signalforge_cleanup_report_v100", "run_id": ledger["run_id"], "decision_date": ledger["decision_date"], "generated_utc": now(), "files": rows, "cleanup_report_excluded_from_own_inventory": True, "automatic_deletion_performed": False}
    report["canonical_sha256"] = canonical_sha(report)
    atomic_json(run_root / "cleanup_report_v100.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Single-date isolated historical Stage 02-13 operator workflow")
    sub = parser.add_subparsers(dest="command", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--date", required=True)
    p_run.add_argument("--output-root", required=True)
    p_run.add_argument("--stop-after-stage", type=int, choices=(7, 13), default=13)
    p_resume = sub.add_parser("resume")
    p_resume.add_argument("--output-root", required=True)
    p_status = sub.add_parser("status")
    p_status.add_argument("--output-root", required=True)
    p_cleanup = sub.add_parser("cleanup-report")
    p_cleanup.add_argument("--output-root", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "run": result = run(args.date, Path(args.output_root), stop_after_stage=args.stop_after_stage)
        elif args.command == "resume": result = resume(Path(args.output_root))
        elif args.command == "status": result = status(Path(args.output_root))
        else: result = cleanup_report(Path(args.output_root))
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        print(json.dumps({"decision": "BLOCKED", "error_type": type(exc).__name__, "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
