
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.226"

V1225_EVIDENCE_REL = Path(
    "artifacts/current_run/04_bound_model_map_v148_replay_v1225/"
    "bound_model_map_v148_replay_evidence_v1225.json"
)
V1225_SUMMARY_REL = Path(
    "artifacts/current_run/04_bound_model_map_v148_replay_v1225/"
    "bound_model_map_v148_replay_summary_v1225.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_runtime_failure_reconciliation_v1226"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

CANARY_DATE = "2026-07-10"
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = {
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
}

TRACE_RE = re.compile(
    r'File "([^"]+)", line (\d+), in ([^\r\n]+)'
)
EXCEPTION_RE = re.compile(
    r'^\s*([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception)):\s*(.*)$'
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def last_exception(stderr: str) -> dict[str, Any] | None:
    for line in reversed(stderr.splitlines()):
        m = EXCEPTION_RE.match(line)
        if m:
            return {
                "type": m.group(1),
                "message": m.group(2),
                "line": line.strip(),
            }
    # Some import errors omit the Error suffix shape above.
    for line in reversed(stderr.splitlines()):
        s = line.strip()
        if s.startswith("ModuleNotFoundError:"):
            return {
                "type": "ModuleNotFoundError",
                "message": s.split(":", 1)[1].strip(),
                "line": s,
            }
        if "attempted relative import" in s:
            return {
                "type": "ImportError",
                "message": s,
                "line": s,
            }
    return None


def normalize_failure(stderr: str) -> str:
    lines = [
        line.strip()
        for line in stderr.splitlines()
        if line.strip()
    ]
    if not lines:
        return ""

    # Focus on the exception tail, removing absolute paths and dates so
    # otherwise identical failures compare equal.
    tail = "\n".join(lines[-12:])
    tail = re.sub(r"[A-Za-z]:\\[^\"\n]+", "<PATH>", tail)
    tail = re.sub(r"\d{4}-\d{2}-\d{2}", "<DATE>", tail)
    tail = re.sub(r"line \d+", "line <N>", tail)
    return tail


def classify_failure(stderr: str) -> str:
    lower = stderr.lower()

    if (
        "modulenotfounderror" in lower
        or "no module named 'signalforge'" in lower
        or 'no module named "signalforge"' in lower
    ):
        return "python_import_path"

    if "attempted relative import with no known parent package" in lower:
        return "relative_import_invocation"

    if "filenotfounderror" in lower:
        if "model" in lower or ".pkl" in lower or ".joblib" in lower or ".json" in lower:
            return "missing_model_artifact"
        if "history" in lower or ".jsonl" in lower:
            return "missing_history_artifact"
        return "missing_runtime_file"

    if "keyerror" in lower:
        if "model" in lower or "horizon" in lower:
            return "model_map_schema"
        return "runtime_keyerror"

    if "jsondecodeerror" in lower:
        return "runtime_json_decode"

    if "no rows" in lower or "no history" in lower or "decision date" in lower:
        return "historical_date_or_history_selection"

    if "valueerror" in lower:
        return "runtime_value_error"

    if "typeerror" in lower:
        return "runtime_type_error"

    if "attributeerror" in lower:
        return "runtime_attribute_error"

    return "unclassified_runtime_failure"


def source_context_from_trace(
    repo: Path,
    stderr: str,
) -> list[dict[str, Any]]:
    out = []
    seen = set()

    for path_text, line_text, function in TRACE_RE.findall(stderr):
        try:
            line_no = int(line_text)
        except Exception:
            continue

        p = Path(path_text)
        if not p.is_file():
            # If traceback path is stale but under repo, try current repo path.
            try:
                lower = path_text.lower()
                marker = "signalforgeruntime"
                idx = lower.find(marker)
                if idx >= 0:
                    suffix = path_text[idx + len(marker):].lstrip("\\/")
                    p = repo / Path(
                        suffix.replace("\\", os.sep).replace("/", os.sep)
                    )
            except Exception:
                pass

        key = (str(p), line_no)
        if key in seen:
            continue
        seen.add(key)

        rec = {
            "trace_path": path_text,
            "resolved_path": str(p),
            "exists": p.is_file(),
            "line": line_no,
            "function": function.strip(),
            "context": [],
        }

        if p.is_file():
            try:
                lines = p.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                ).splitlines()
                start = max(1, line_no - 6)
                end = min(len(lines), line_no + 8)
                rec["context"] = [
                    {
                        "line": i,
                        "text": lines[i - 1][:2500],
                    }
                    for i in range(start, end + 1)
                ]
            except Exception as exc:
                rec["context_error"] = str(exc)

        out.append(rec)

    return out


def find_jsonl_outputs(root: Path) -> list[Path]:
    files = [
        p for p in root.rglob("*.jsonl")
        if p.is_file()
    ]
    files.sort(
        key=lambda p: (-p.stat().st_size, str(p))
    )
    return files


def bind_key(obj: dict[str, Any], aliases: list[str]) -> str | None:
    lower = {str(k).lower(): k for k in obj}
    for alias in aliases:
        if alias.lower() in lower:
            return lower[alias.lower()]
    return None


def finite(value: Any) -> bool:
    try:
        x = float(value)
    except Exception:
        return False
    return x == x and abs(x) != float("inf")


def profile_output(path: Path, expected_date: str) -> dict[str, Any]:
    symbol_aliases = ["symbol", "ticker"]
    date_aliases = [
        "decision_date", "date", "as_of", "as_of_date", "forecast_date"
    ]
    horizon_aliases = [
        "horizon", "horizon_days", "forecast_horizon",
        "forecast_horizon_days",
    ]

    row_count = 0
    symbols = set()
    dates = set()
    horizons = set()
    finite_counts = {field: 0 for field in EXPECTED_FIELDS}
    bindings = None
    schema = None

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            row_count += 1
            if bindings is None:
                schema = sorted(obj.keys())
                bindings = {
                    "symbol": bind_key(obj, symbol_aliases),
                    "date": bind_key(obj, date_aliases),
                    "horizon": bind_key(obj, horizon_aliases),
                }

            if bindings:
                if bindings["symbol"]:
                    symbols.add(str(obj.get(bindings["symbol"])))
                if bindings["date"]:
                    dates.add(str(obj.get(bindings["date"]))[:10])
                if bindings["horizon"]:
                    try:
                        horizons.add(int(obj.get(bindings["horizon"])))
                    except Exception:
                        pass

            for field in EXPECTED_FIELDS:
                if finite(obj.get(field)):
                    finite_counts[field] += 1

    return {
        "path": str(path),
        "row_count": row_count,
        "symbol_count": len(symbols),
        "date_values": sorted(dates),
        "horizons": sorted(horizons),
        "finite_field_counts": finite_counts,
        "bindings": bindings,
        "schema": schema,
        "expected_date_present": expected_date in dates,
    }


def valid_profile(p: dict[str, Any]) -> bool:
    if p["row_count"] <= 0:
        return False
    bindings = p.get("bindings") or {}
    if bindings.get("symbol") is None or bindings.get("horizon") is None:
        return False
    if set(p["horizons"]) != EXPECTED_HORIZONS:
        return False
    if any(
        p["finite_field_counts"][field] != p["row_count"]
        for field in EXPECTED_FIELDS
    ):
        return False
    if bindings.get("date") is not None and not p["expected_date_present"]:
        return False
    return True


def module_name_from_producer(repo: Path, producer: Path) -> str | None:
    src_root = repo / "src"
    try:
        rel = producer.relative_to(src_root)
    except Exception:
        return None

    if rel.suffix.lower() != ".py":
        return None

    parts = list(rel.with_suffix("").parts)
    return ".".join(parts)


def run_import_path_canary(
    repo: Path,
    producer: Path,
    history: Path,
    model_map: Path,
    output_root: Path,
) -> dict[str, Any]:
    if output_root.exists():
        shutil.rmtree(output_root)
    output_root.mkdir(parents=True, exist_ok=True)

    module_name = module_name_from_producer(repo, producer)
    if module_name is None:
        return {
            "attempted": False,
            "reason": "producer_not_under_src_python_package",
        }

    env = dict(os.environ)
    src_text = str(repo / "src")
    old_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        src_text if not old_pythonpath
        else src_text + os.pathsep + old_pythonpath
    )

    cmd = [
        sys.executable,
        "-u",
        "-m",
        module_name,
        "--repository-root",
        str(repo),
        "--history",
        str(history),
        "--model-map",
        str(model_map),
        "--decision-date",
        CANARY_DATE,
        "--output-root",
        str(output_root),
    ]

    try:
        proc = subprocess.run(
            cmd,
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=900,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "attempted": True,
            "command": cmd,
            "returncode": None,
            "timeout": True,
            "stdout_tail": (
                exc.stdout[-30000:]
                if isinstance(exc.stdout, str)
                else ""
            ),
            "stderr_tail": (
                exc.stderr[-30000:]
                if isinstance(exc.stderr, str)
                else ""
            ),
            "output_root": str(output_root),
            "profiles": [],
            "selected_profile": None,
        }

    outputs = find_jsonl_outputs(output_root)
    profiles = [
        profile_output(path, CANARY_DATE)
        for path in outputs
    ]
    candidates = [p for p in profiles if valid_profile(p)]
    candidates.sort(key=lambda p: (-p["row_count"], p["path"]))

    return {
        "attempted": True,
        "command": cmd,
        "module_name": module_name,
        "pythonpath_prepend": src_text,
        "returncode": proc.returncode,
        "timeout": False,
        "stdout_tail": proc.stdout[-30000:],
        "stderr_tail": proc.stderr[-30000:],
        "output_root": str(output_root),
        "profiles": profiles,
        "selected_profile": candidates[0] if candidates else None,
    }


def inspect_model_map(path: Path) -> dict[str, Any]:
    rec = {
        "path": str(path),
        "exists": path.is_file(),
        "size_bytes": path.stat().st_size if path.is_file() else None,
        "top_level_type": None,
        "top_level_keys": [],
        "referenced_paths": [],
    }
    if not path.is_file():
        return rec

    try:
        obj = read_json(path)
    except Exception as exc:
        rec["error"] = str(exc)
        return rec

    rec["top_level_type"] = type(obj).__name__
    if isinstance(obj, dict):
        rec["top_level_keys"] = sorted(obj.keys())[:500]

    refs = []

    def walk(v: Any, jp: str = "$", depth: int = 0) -> None:
        if depth > 8:
            return
        if isinstance(v, dict):
            for k, child in v.items():
                walk(child, f"{jp}.{k}", depth + 1)
        elif isinstance(v, list):
            for i, child in enumerate(v[:500]):
                walk(child, f"{jp}[{i}]", depth + 1)
        elif isinstance(v, str):
            lower = v.lower()
            if (
                "\\" in v or "/" in v
            ) and any(
                token in lower
                for token in (
                    ".json", ".pkl", ".joblib", ".parquet",
                    ".csv", ".jsonl",
                )
            ):
                p = Path(v)
                if not p.is_absolute():
                    p = path.parent / Path(
                        v.replace("\\", os.sep).replace("/", os.sep)
                    )
                refs.append({
                    "json_path": jp,
                    "raw": v,
                    "resolved": str(p),
                    "exists": p.exists(),
                    "is_file": p.is_file(),
                })

    walk(obj)
    rec["referenced_paths"] = refs[:1000]
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "evidence": repo / V1225_EVIDENCE_REL,
        "summary": repo / V1225_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }
    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1225 = read_json(required["summary"])
    if s1225.get("decision") != "BOUND_MODEL_MAP_V148_HISTORICAL_REPLAY_BLOCKED":
        raise RuntimeError("v1.0.225 is not in expected blocked state")

    ev1225 = read_json(required["evidence"])
    runs = ev1225.get("runs") or []

    producer = Path(s1225["producer"])
    history = Path(s1225["history"])
    model_map = Path(s1225["model_map"])

    for label, path in {
        "producer": producer,
        "history": history,
        "model_map": model_map,
    }.items():
        if not path.is_file():
            raise RuntimeError(f"bound {label} missing: {path}")

    print("--- v1.4.8 runtime failure reconciliation v1.0.226 ---")
    print(f"producer:                     {producer}")
    print(f"history:                      {history}")
    print(f"model_map:                    {model_map}")
    print(f"failed runs:                  {len(runs)}")
    print("new data discovery:           NO")
    print("source mutation:              NO")
    print()

    failure_records = []
    normalized = []

    for run in runs:
        day = run.get("decision_date")
        stderr = run.get("stderr_tail") or ""
        stdout = run.get("stdout_tail") or ""
        exc = last_exception(stderr)
        cls = classify_failure(stderr)
        norm = normalize_failure(stderr)
        normalized.append(norm)

        contexts = source_context_from_trace(repo, stderr)

        rec = {
            "decision_date": day,
            "returncode": run.get("returncode"),
            "classification": cls,
            "exception": exc,
            "stderr_tail": stderr,
            "stdout_tail": stdout,
            "normalized_failure_tail": norm,
            "trace_contexts": contexts,
        }
        failure_records.append(rec)

        print(f"--- {day} ---")
        print(f"classification:               {cls}")
        print(
            f"exception:                    "
            f"{exc['line'] if exc else None}"
        )
        if stderr:
            print("--- stderr tail ---")
            print(stderr[-8000:])
        print()

    identical_failure = (
        len(normalized) > 0
        and all(x == normalized[0] for x in normalized)
    )
    classes = sorted(set(
        rec["classification"]
        for rec in failure_records
    ))

    print("--- failure synthesis ---")
    print(f"identical_failure_tail:       {identical_failure}")
    print(f"classifications:              {classes}")
    print()

    model_map_profile = inspect_model_map(model_map)
    missing_model_refs = [
        x for x in model_map_profile.get("referenced_paths") or []
        if not x["exists"]
    ]

    print("--- model-map referenced paths ---")
    print(
        f"referenced_path_count:        "
        f"{len(model_map_profile.get('referenced_paths') or [])}"
    )
    print(f"missing_referenced_paths:     {len(missing_model_refs)}")
    for rec in missing_model_refs[:40]:
        print(
            f"  MISSING: {rec['json_path']} -> {rec['resolved']}"
        )
    print()

    import_like = (
        classes
        and all(
            cls in {
                "python_import_path",
                "relative_import_invocation",
            }
            for cls in classes
        )
    )

    canary = None
    if import_like:
        print(
            "--- bounded corrected module-invocation canary "
            f"{CANARY_DATE} ---",
            flush=True,
        )
        canary = run_import_path_canary(
            repo,
            producer,
            history,
            model_map,
            repo / OUT_DIR_REL / f"module_canary_{CANARY_DATE}",
        )
        print(
            f"attempted={canary.get('attempted')} "
            f"returncode={canary.get('returncode')} "
            f"rows="
            f"{(canary.get('selected_profile') or {}).get('row_count')}"
        )
        if canary.get("returncode") not in (0, None):
            if canary.get("stderr_tail"):
                print("--- module canary stderr tail ---")
                print(canary["stderr_tail"])
        print()

    blockers = []
    warnings = []

    if not failure_records:
        blockers.append("no_v1225_failure_records")

    if not identical_failure:
        warnings.append(
            "v1225_failures_are_not_identical_across_dates"
        )

    if import_like and canary:
        if (
            canary.get("returncode") == 0
            and canary.get("selected_profile") is not None
        ):
            ready = True
            decision = "V148_RUNTIME_INVOCATION_RECONCILED"
            next_gate = (
                "RERUN_THREE_DATE_V148_REPLAY_USING_MODULE_INVOCATION"
            )
        else:
            ready = False
            blockers.append(
                "corrected_module_invocation_canary_not_proven"
            )
            decision = "V148_RUNTIME_FAILURE_CLASSIFIED_BUT_NOT_RECONCILED"
            next_gate = "RECONCILE_ONLY_MODULE_CANARY_FAILURE"
    elif classes == ["missing_model_artifact"] or missing_model_refs:
        ready = False
        blockers.append(
            f"frozen_model_map_has_missing_runtime_artifacts:"
            f"{len(missing_model_refs)}"
        )
        decision = "V148_RUNTIME_MISSING_MODEL_ARTIFACT_PROVEN"
        next_gate = (
            "RECONCILE_ONLY_MODEL_MAP_REFERENCED_ARTIFACT_PATHS"
        )
    elif classes == ["model_map_schema"]:
        ready = False
        blockers.append("producer_model_map_schema_mismatch")
        decision = "V148_RUNTIME_MODEL_MAP_SCHEMA_MISMATCH_PROVEN"
        next_gate = (
            "RECONCILE_ONLY_MODEL_MAP_SCHEMA_EXPECTED_BY_PRODUCER"
        )
    else:
        ready = False
        blockers.append(
            "runtime_failure_classified_without_authorized_automatic_repair:"
            + ",".join(classes)
        )
        decision = "V148_RUNTIME_FAILURE_CLASSIFIED"
        next_gate = (
            "RECONCILE_ONLY_REPORTED_EXCEPTION_AND_SOURCE_CONTEXT"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_runtime_failure_reconciliation_evidence"
        ),
        "runtime_version": VERSION,
        "producer": str(producer),
        "history": str(history),
        "model_map": str(model_map),
        "failure_records": failure_records,
        "identical_failure_tail": identical_failure,
        "classifications": classes,
        "model_map_profile": model_map_profile,
        "missing_model_reference_count": len(missing_model_refs),
        "module_invocation_canary": canary,
        "new_data_discovery_used": False,
        "source_mutation_used": False,
    }
    evidence_path = (
        out_dir / "v148_runtime_failure_reconciliation_evidence_v1226.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_runtime_failure_reconciliation_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "failed_run_count": len(failure_records),
        "identical_failure_tail": identical_failure,
        "classifications": classes,
        "exceptions": {
            rec["decision_date"]: rec["exception"]
            for rec in failure_records
        },
        "missing_model_reference_count": len(missing_model_refs),
        "module_invocation_canary": (
            {
                "attempted": canary.get("attempted"),
                "returncode": canary.get("returncode"),
                "selected_profile": canary.get("selected_profile"),
                "stderr_tail": canary.get("stderr_tail"),
            }
            if canary
            else None
        ),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir / "v148_runtime_failure_reconciliation_summary_v1226.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"failed_run_count:             {len(failure_records)}")
    print(f"identical_failure_tail:       {identical_failure}")
    print(f"classifications:              {classes}")
    for rec in failure_records:
        print(
            f"  {rec['decision_date']}: "
            f"{rec['exception']['line'] if rec['exception'] else None}"
        )
    print(
        f"missing_model_references:     "
        f"{len(missing_model_refs)}"
    )
    if canary:
        p = canary.get("selected_profile")
        print(
            f"module_canary_returncode:     "
            f"{canary.get('returncode')}"
        )
        print(
            f"module_canary_rows:           "
            f"{p.get('row_count') if p else None}"
        )
        print(
            f"module_canary_horizons:       "
            f"{p.get('horizons') if p else None}"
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
