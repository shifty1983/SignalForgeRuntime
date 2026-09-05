
from __future__ import annotations

import argparse
import hashlib
import importlib
import inspect
import json
import math
import shutil
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.237"

V1236_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_private_history_contract_v1236/"
    "v148_private_history_contract_summary_v1236.json"
)
V1224_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_model_map_binding_v1224/"
    "frozen_v148_model_map_binding_summary_v1224.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_three_date_single_load_replay_v1237"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"

HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"
REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

REPLAY_DATES = [
    "2022-06-01",
    "2024-01-02",
    "2026-07-10",
]
PARITY_DATE = "2026-07-10"

EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = {
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
}

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def disk_guard(repo: Path, phase: str) -> dict[str, Any]:
    free_gib = shutil.disk_usage(repo).free / (1024**3)
    post_reserve = free_gib - DISK_RESERVE_GIB
    rec = {
        "phase": phase,
        "disk_free_gib": round(free_gib, 3),
        "reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": round(post_reserve, 3),
        "hard_floor_gib": DISK_FLOOR_GIB,
    }
    print(json.dumps(rec), flush=True)
    if post_reserve < DISK_FLOOR_GIB:
        raise RuntimeError(
            f"disk safety floor failed at {phase}: "
            f"{post_reserve:.3f} GiB after reserve"
        )
    return rec


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def canonical_row(obj: dict[str, Any]) -> bytes:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def semantic_multiset_hash(path: Path) -> tuple[str, int]:
    digests: list[bytes] = []
    count = 0
    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue
            digests.append(hashlib.sha256(canonical_row(obj)).digest())
            count += 1

    digests.sort()
    h = hashlib.sha256()
    for digest in digests:
        h.update(digest)
    return h.hexdigest(), count


def profile_forecast_file(path: Path, expected_date: str) -> dict[str, Any]:
    row_count = 0
    symbols = set()
    horizons = set()
    decision_dates = set()
    schema = None
    finite_counts = {field: 0 for field in EXPECTED_FIELDS}
    seen_keys = set()
    duplicate_keys = 0

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            row_count += 1
            if schema is None:
                schema = sorted(obj.keys())

            symbol = str(obj.get("symbol", "")).strip().upper()
            if symbol:
                symbols.add(symbol)

            d = obj.get("decision_date")
            if d not in (None, ""):
                decision_dates.add(str(d)[:10])

            hv = (
                obj.get("horizon_days")
                if obj.get("horizon_days") not in (None, "")
                else obj.get("horizon")
            )
            try:
                horizon = int(hv)
                horizons.add(horizon)
            except Exception:
                horizon = None

            if symbol and horizon is not None:
                key = (symbol, horizon)
                if key in seen_keys:
                    duplicate_keys += 1
                seen_keys.add(key)

            for field in EXPECTED_FIELDS:
                if finite(obj.get(field)):
                    finite_counts[field] += 1

    semantic_hash, semantic_count = semantic_multiset_hash(path)

    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "semantic_multiset_sha256": semantic_hash,
        "semantic_row_count": semantic_count,
        "row_count": row_count,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "decision_dates": sorted(decision_dates),
        "expected_date_present": (
            expected_date in decision_dates if decision_dates else None
        ),
        "schema": schema,
        "finite_field_counts": finite_counts,
        "duplicate_symbol_horizon_keys": duplicate_keys,
        "all_expected_fields_finite": all(
            finite_counts[field] == row_count
            for field in EXPECTED_FIELDS
        ),
        "all_expected_horizons_present": horizons == EXPECTED_HORIZONS,
    }


def validate_profile(profile: dict[str, Any]) -> list[str]:
    blockers = []

    if profile["row_count"] <= 0:
        blockers.append("zero_forecast_rows")

    if not profile["all_expected_fields_finite"]:
        blockers.append(
            "one_or_more_required_forecast_fields_nonfinite_or_missing"
        )

    if not profile["all_expected_horizons_present"]:
        blockers.append(f"unexpected_horizons:{profile['horizons']}")

    if profile["expected_date_present"] is False:
        blockers.append(
            f"expected_decision_date_absent:{profile['decision_dates']}"
        )

    if profile["duplicate_symbol_horizon_keys"] != 0:
        blockers.append(
            "duplicate_symbol_horizon_keys:"
            f"{profile['duplicate_symbol_horizon_keys']}"
        )

    return blockers


def invoke_replay_main(replay_module: Any, argv: list[str]) -> dict[str, Any]:
    fn = replay_module.main
    sig = inspect.signature(fn)
    prior_argv = list(sys.argv)
    start = time.time()

    try:
        if len(sig.parameters) == 0:
            sys.argv = [
                str(getattr(replay_module, "__file__", "calibrated_replay")),
                *argv,
            ]
            result = fn()
        else:
            result = fn(argv)

        if result is None:
            code = 0
        elif isinstance(result, int):
            code = result
        else:
            try:
                code = int(result)
            except Exception:
                code = 0

        return {
            "returncode": code,
            "elapsed_seconds": round(time.time() - start, 3),
            "main_signature": str(sig),
            "result_repr": repr(result),
        }

    except SystemExit as exc:
        code = exc.code
        if code is None:
            code = 0
        try:
            code = int(code)
        except Exception:
            code = 1
        return {
            "returncode": code,
            "elapsed_seconds": round(time.time() - start, 3),
            "main_signature": str(sig),
            "system_exit": True,
        }
    finally:
        sys.argv = prior_argv


def existing_valid_partition(final_dir: Path, day: str) -> dict[str, Any] | None:
    meta = final_dir / "partition_meta_v1237.json"
    replay_file = final_dir / REPLAY_FILENAME

    if not meta.is_file() or not replay_file.is_file():
        return None

    try:
        m = read_json(meta)
    except Exception:
        return None

    if m.get("decision_date") != day:
        return None

    profile = profile_forecast_file(replay_file, day)
    blockers = validate_profile(profile)
    if blockers:
        return None

    return {
        "decision_date": day,
        "status": "reused_valid_partition",
        "output_dir": str(final_dir),
        "replay_file": str(replay_file),
        "profile": profile,
        "blockers": [],
        "history_load_reused": True,
    }


def original_bound_classmethod(cls: type, name: str) -> tuple[Any, Any]:
    descriptor = cls.__dict__.get(name)
    if descriptor is None:
        raise RuntimeError(f"{cls.__name__}.{name} descriptor missing")

    if isinstance(descriptor, classmethod):
        return descriptor, descriptor.__get__(None, cls)

    if isinstance(descriptor, staticmethod):
        return descriptor, descriptor.__get__(None, cls)

    return descriptor, getattr(cls, name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1236_summary": repo / V1236_SUMMARY_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    disk_events = [disk_guard(repo, "v1237_start")]

    s1236 = read_json(required["v1236_summary"])
    if (
        s1236.get("decision")
        != "V148_PRIVATE_HISTORY_CLASS_AND_ENGINE_CONTRACT_PROVEN"
    ):
        raise RuntimeError("v1.0.236 private history contract is not proven")

    if s1236.get("history_class_name") != HISTORY_CLASS_NAME:
        raise RuntimeError(
            "v1.0.236 history class differs from expected exact binding: "
            f"{s1236.get('history_class_name')}"
        )

    if not s1236.get("history_runtime_visible"):
        raise RuntimeError("v1.0.236 history class is not runtime visible")

    s1224 = read_json(required["v1224_summary"])
    if s1224.get("decision") != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN":
        raise RuntimeError("v1.0.224 model map binding is not proven")

    ev1229 = read_json(required["v1229_evidence"])
    history = Path(ev1229["history"])
    model_map = Path(s1224["bound_model_map"]["path"])
    july10_reference = (
        Path(ev1229["canary"]["output_root"]) / REPLAY_FILENAME
    )

    for label, path in {
        "history": history,
        "model_map": model_map,
        "july10_reference": july10_reference,
    }.items():
        if not path.is_file():
            raise RuntimeError(f"required {label} missing: {path}")

    src_root = str(repo / "src")
    if src_root not in sys.path:
        sys.path.insert(0, src_root)

    repo_text = str(repo)
    if repo_text not in sys.path:
        sys.path.insert(0, repo_text)

    core_module = importlib.import_module(CORE_MODULE)
    replay_module = importlib.import_module(REPLAY_MODULE)

    HistoryStore = getattr(core_module, HISTORY_CLASS_NAME, None)
    if HistoryStore is None:
        raise RuntimeError(
            f"{HISTORY_CLASS_NAME} not present in {CORE_MODULE}"
        )

    original_descriptor, original_loader = original_bound_classmethod(
        HistoryStore, "from_jsonl"
    )

    print("--- v1.4.8 corrected three-date single-load replay v1.0.237 ---")
    print(f"history class:                {HISTORY_CLASS_NAME}")
    print(f"history loader signature:     {inspect.signature(original_loader)}")
    print(f"history:                      {history}")
    print(f"history bytes:                {history.stat().st_size}")
    print(f"model map:                    {model_map}")
    print(f"replay dates:                 {REPLAY_DATES}")
    print(f"July10 reference:             {july10_reference}")
    print("process count:                1")
    print("date multiprocessing:         NO")
    print("physical history load target: 1")
    print("persistence:                  EXACT calibrated_replay.main path")
    print()

    out_dir = repo / OUT_DIR_REL
    partitions_root = out_dir / "date_partitions"
    partitions_root.mkdir(parents=True, exist_ok=True)

    results = []
    pending_dates = []

    for day in REPLAY_DATES:
        final_dir = partitions_root / day
        reused = existing_valid_partition(final_dir, day)
        if reused is not None:
            print(f"reuse valid partition:         {day}", flush=True)
            results.append(reused)
        else:
            pending_dates.append(day)

    cached_history = None
    actual_history_load_count = 0
    history_load_seconds = 0.0
    intercepted_calls: list[str] = []

    if pending_dates:
        print()
        print("--- one-time ChronologySafeForecastHistoryStore load ---", flush=True)
        start = time.time()
        cached_history = original_loader(history)
        history_load_seconds = round(time.time() - start, 3)
        actual_history_load_count = 1

        print(
            f"physical history load seconds: {history_load_seconds}",
            flush=True,
        )
        print("physical history load count:   1", flush=True)
        print()

        def cached_from_jsonl(cls: type, path: Any) -> Any:
            intercepted_calls.append(str(path))
            return cached_history

        # v1.0.236 proved from_jsonl is a runtime-visible classmethod-style API.
        HistoryStore.from_jsonl = classmethod(cached_from_jsonl)

    try:
        for day in pending_dates:
            disk_events.append(disk_guard(repo, f"before_{day}"))

            temp_dir = partitions_root / f".{day}.tmp_v1237"
            final_dir = partitions_root / day

            if temp_dir.exists():
                shutil.rmtree(temp_dir)
            temp_dir.mkdir(parents=True, exist_ok=True)

            argv = [
                "--repository-root",
                str(repo),
                "--history",
                str(history),
                "--model-map",
                str(model_map),
                "--decision-date",
                day,
                "--output-root",
                str(temp_dir),
            ]

            print(
                f"--- replay {day} using cached {HISTORY_CLASS_NAME} ---",
                flush=True,
            )

            invoke = invoke_replay_main(replay_module, argv)
            replay_file = temp_dir / REPLAY_FILENAME

            blockers = []
            profile = None

            if invoke["returncode"] != 0:
                blockers.append(f"replay_nonzero_exit:{invoke['returncode']}")

            if replay_file.is_file():
                profile = profile_forecast_file(replay_file, day)
                blockers.extend(validate_profile(profile))
            else:
                blockers.append(f"expected_replay_file_missing:{replay_file}")

            print(
                f"returncode={invoke['returncode']} "
                f"elapsed={invoke['elapsed_seconds']} "
                f"rows={profile['row_count'] if profile else None} "
                f"symbols={profile['symbol_count'] if profile else None} "
                f"horizons={profile['horizons'] if profile else None}",
                flush=True,
            )

            if blockers:
                results.append({
                    "decision_date": day,
                    "status": "blocked",
                    "temp_dir": str(temp_dir),
                    "invoke": invoke,
                    "replay_file": str(replay_file) if replay_file.is_file() else None,
                    "profile": profile,
                    "blockers": blockers,
                    "history_load_reused": True,
                })
                continue

            meta = {
                "artifact_type": (
                    "signalforge_v148_three_date_single_load_partition_meta"
                ),
                "runtime_version": VERSION,
                "decision_date": day,
                "history_class": HISTORY_CLASS_NAME,
                "history": str(history),
                "model_map": str(model_map),
                "replay_file": REPLAY_FILENAME,
                "profile": profile,
                "invoke": invoke,
                "history_physical_load_count_for_process": actual_history_load_count,
                "history_reused_in_process": True,
            }
            write_json(temp_dir / "partition_meta_v1237.json", meta)

            if final_dir.exists():
                shutil.rmtree(final_dir)
            temp_dir.replace(final_dir)

            final_replay = final_dir / REPLAY_FILENAME
            final_profile = profile_forecast_file(final_replay, day)

            results.append({
                "decision_date": day,
                "status": "completed",
                "output_dir": str(final_dir),
                "invoke": invoke,
                "replay_file": str(final_replay),
                "profile": final_profile,
                "blockers": [],
                "history_load_reused": True,
            })

            disk_events.append(disk_guard(repo, f"after_{day}"))

    finally:
        # Restore exact class dictionary descriptor.
        HistoryStore.from_jsonl = original_descriptor

    by_date = {rec["decision_date"]: rec for rec in results}
    ordered = [by_date[d] for d in REPLAY_DATES if d in by_date]

    blockers = []
    warnings = []

    for day in REPLAY_DATES:
        if day not in by_date:
            blockers.append(f"{day}:missing_date_result")

    for rec in ordered:
        for blocker in rec.get("blockers") or []:
            blockers.append(f"{rec['decision_date']}:{blocker}")

    parity = None
    july = by_date.get(PARITY_DATE)

    if july and july.get("profile"):
        reference_profile = profile_forecast_file(
            july10_reference, PARITY_DATE
        )
        candidate_profile = july["profile"]

        semantic_parity = (
            reference_profile["semantic_multiset_sha256"]
            == candidate_profile["semantic_multiset_sha256"]
            and reference_profile["row_count"]
            == candidate_profile["row_count"]
        )
        byte_parity = (
            reference_profile["sha256"]
            == candidate_profile["sha256"]
        )

        parity = {
            "reference": reference_profile,
            "candidate": candidate_profile,
            "semantic_multiset_parity": semantic_parity,
            "exact_file_sha256_parity": byte_parity,
        }

        if not semantic_parity:
            blockers.append("2026-07-10:semantic_persistence_parity_failed")

        if not byte_parity:
            warnings.append(
                "2026-07-10 exact byte parity differs; semantic row-multiset parity is authoritative"
            )
    else:
        blockers.append("2026-07-10:parity_candidate_missing")

    if actual_history_load_count > 1:
        blockers.append(
            f"history_physical_load_count_exceeded_one:{actual_history_load_count}"
        )

    # Every actual replay invocation should have gone through the patched loader.
    if pending_dates and len(intercepted_calls) < len(pending_dates):
        blockers.append(
            "cached_history_loader_not_intercepted_for_every_pending_replay:"
            f"{len(intercepted_calls)}/{len(pending_dates)}"
        )

    ready = not blockers

    if ready:
        decision = (
            "THREE_DATE_SINGLE_LOAD_V148_REPLAY_WITH_JULY10_PARITY_PROVEN"
        )
        next_gate = (
            "DESIGN_FULL_HISTORY_SINGLE_LOAD_MATERIALIZATION_AND_PHYSICAL_TARGET_JOIN"
        )
    else:
        decision = "THREE_DATE_SINGLE_LOAD_V148_REPLAY_BLOCKED"
        next_gate = "RECONCILE_ONLY_BLOCKED_DATE_OR_JULY10_PARITY"

    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_corrected_three_date_single_load_replay_evidence"
        ),
        "runtime_version": VERSION,
        "history_class": HISTORY_CLASS_NAME,
        "history_loader_signature": str(inspect.signature(original_loader)),
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "model_map": str(model_map),
        "replay_dates": REPLAY_DATES,
        "process_count": 1,
        "date_multiprocessing_used": False,
        "pending_dates_at_start": pending_dates,
        "actual_history_physical_load_count": actual_history_load_count,
        "history_load_seconds": history_load_seconds,
        "intercepted_from_jsonl_calls": intercepted_calls,
        "results": ordered,
        "july10_persistence_parity": parity,
        "disk_events": disk_events,
        "persistence_path": "calibrated_replay.main exact existing persistence",
        "full_history_materialization_authorized": ready,
    }

    evidence_path = (
        out_dir
        / "v148_three_date_single_load_replay_evidence_v1237.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_corrected_three_date_single_load_replay_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "history_class": HISTORY_CLASS_NAME,
        "history": str(history),
        "model_map": str(model_map),
        "replay_dates": REPLAY_DATES,
        "process_count": 1,
        "date_multiprocessing_used": False,
        "history_physical_load_count": actual_history_load_count,
        "history_load_seconds": history_load_seconds,
        "cached_loader_intercept_count": len(intercepted_calls),
        "date_results": {
            rec["decision_date"]: {
                "status": rec["status"],
                "row_count": rec["profile"]["row_count"] if rec.get("profile") else None,
                "symbol_count": rec["profile"]["symbol_count"] if rec.get("profile") else None,
                "horizons": rec["profile"]["horizons"] if rec.get("profile") else None,
                "blockers": rec.get("blockers") or [],
            }
            for rec in ordered
        },
        "july10_semantic_parity": (
            parity["semantic_multiset_parity"] if parity else False
        ),
        "july10_exact_byte_parity": (
            parity["exact_file_sha256_parity"] if parity else False
        ),
        "full_history_materialization_authorized": ready,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_three_date_single_load_replay_summary_v1237.json"
    )
    write_json(summary_path, summary)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"history_class:                {HISTORY_CLASS_NAME}")
    print("process_count:                1")
    print("date_multiprocessing_used:    False")
    print(
        f"history_physical_load_count:  {actual_history_load_count}"
    )
    print(
        f"cached_loader_intercept_count:{len(intercepted_calls)}"
    )
    print(
        f"history_load_seconds:         {history_load_seconds}"
    )

    for rec in ordered:
        p = rec.get("profile")
        print(
            f"  {rec['decision_date']}: "
            f"status={rec['status']} "
            f"rows={p['row_count'] if p else None} "
            f"symbols={p['symbol_count'] if p else None} "
            f"horizons={p['horizons'] if p else None}"
        )

    print(
        f"july10_semantic_parity:       {summary['july10_semantic_parity']}"
    )
    print(
        f"july10_exact_byte_parity:     {summary['july10_exact_byte_parity']}"
    )
    print(
        f"full_history_authorized:      {summary['full_history_materialization_authorized']}"
    )
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
