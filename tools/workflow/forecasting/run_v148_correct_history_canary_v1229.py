
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.229"

PRODUCER_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_replay.py"
)
FORECAST_HISTORY_REL = Path(
    "artifacts/current_run/02_forecast/02B_forecast_history/"
    "signalforge_forecast_history_rows_v144_current.jsonl"
)
V1224_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_model_map_binding_v1224/"
    "frozen_v148_model_map_binding_summary_v1224.json"
)
V1220_SUMMARY_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "full_physical_surface_targets_summary_v1220.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229"
)

CANARY_DATE = "2026-07-10"

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

REQUIRED_HISTORY_KEYS = {
    "feature_as_of",
    "horizon_days",
    "regime",
    "symbol",
    "target_end",
}

EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = {
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
}

SYMBOL_ALIASES = ["symbol", "ticker"]
DATE_ALIASES = [
    "decision_date",
    "date",
    "as_of",
    "as_of_date",
    "forecast_date",
]
HORIZON_ALIASES = [
    "horizon",
    "horizon_days",
    "forecast_horizon",
    "forecast_horizon_days",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def finite(value: Any) -> bool:
    try:
        x = float(value)
    except Exception:
        return False
    return x == x and abs(x) != float("inf")


def bind_key(
    obj: dict[str, Any],
    aliases: list[str],
) -> str | None:
    lower = {
        str(k).lower(): k
        for k in obj
    }
    for alias in aliases:
        hit = lower.get(alias.lower())
        if hit is not None:
            return hit
    return None


def validate_history_schema(
    path: Path,
    sample_rows: int = 500,
) -> dict[str, Any]:
    rows = 0
    parse_errors = 0
    key_union = set()
    horizons = set()
    symbols = set()
    feature_dates = []
    target_dates = []

    with path.open("rb") as fh:
        for _ in range(sample_rows):
            raw = fh.readline()
            if not raw:
                break

            try:
                obj = json.loads(
                    raw.decode("utf-8-sig")
                )
            except Exception:
                parse_errors += 1
                continue

            if not isinstance(obj, dict):
                continue

            rows += 1
            key_union.update(obj.keys())

            try:
                horizons.add(int(obj.get("horizon_days")))
            except Exception:
                pass

            if obj.get("symbol") not in (None, ""):
                symbols.add(str(obj["symbol"]).strip().upper())

            if obj.get("feature_as_of") not in (None, ""):
                feature_dates.append(str(obj["feature_as_of"])[:10])

            if obj.get("target_end") not in (None, ""):
                target_dates.append(str(obj["target_end"])[:10])

    missing = sorted(
        REQUIRED_HISTORY_KEYS - set(key_union)
    )

    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "sample_row_count": rows,
        "parse_errors": parse_errors,
        "sample_keys": sorted(key_union),
        "missing_required_keys": missing,
        "required_keys_present": not missing,
        "sample_horizons": sorted(horizons),
        "sample_symbol_count": len(symbols),
        "sample_feature_date_min": min(feature_dates) if feature_dates else None,
        "sample_feature_date_max": max(feature_dates) if feature_dates else None,
        "sample_target_date_min": min(target_dates) if target_dates else None,
        "sample_target_date_max": max(target_dates) if target_dates else None,
    }


def find_jsonl_outputs(root: Path) -> list[Path]:
    files = [
        p for p in root.rglob("*.jsonl")
        if p.is_file()
    ]
    files.sort(
        key=lambda p: (
            -p.stat().st_size,
            str(p),
        )
    )
    return files


def profile_output(
    path: Path,
    expected_date: str,
) -> dict[str, Any]:
    row_count = 0
    symbols = set()
    horizons = set()
    dates = set()
    schema = None
    bindings = None
    finite_counts = {
        field: 0
        for field in EXPECTED_FIELDS
    }
    sample_rows = []

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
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
                bindings = {
                    "symbol": bind_key(obj, SYMBOL_ALIASES),
                    "date": bind_key(obj, DATE_ALIASES),
                    "horizon": bind_key(obj, HORIZON_ALIASES),
                }

            if len(sample_rows) < 3:
                sample_rows.append(obj)

            if bindings:
                if bindings["symbol"]:
                    symbols.add(
                        str(obj.get(bindings["symbol"]))
                    )
                if bindings["date"]:
                    dates.add(
                        str(obj.get(bindings["date"]))[:10]
                    )
                if bindings["horizon"]:
                    try:
                        horizons.add(
                            int(obj.get(bindings["horizon"]))
                        )
                    except Exception:
                        pass

            for field in EXPECTED_FIELDS:
                if finite(obj.get(field)):
                    finite_counts[field] += 1

    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "row_count": row_count,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "date_values": sorted(dates),
        "expected_date_present": expected_date in dates,
        "schema": schema,
        "bindings": bindings,
        "finite_field_counts": finite_counts,
        "sample_rows": sample_rows,
    }


def valid_profile(
    profile: dict[str, Any],
) -> bool:
    if profile["row_count"] <= 0:
        return False

    bindings = profile.get("bindings") or {}

    if bindings.get("symbol") is None:
        return False

    if bindings.get("horizon") is None:
        return False

    if set(profile["horizons"]) != EXPECTED_HORIZONS:
        return False

    if any(
        profile["finite_field_counts"][field]
        != profile["row_count"]
        for field in EXPECTED_FIELDS
    ):
        return False

    if (
        bindings.get("date") is not None
        and not profile["expected_date_present"]
    ):
        return False

    return True


def run_canary(
    repo: Path,
    producer: Path,
    history: Path,
    model_map: Path,
    output_root: Path,
) -> dict[str, Any]:
    if output_root.exists():
        shutil.rmtree(output_root)

    output_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    module_name = (
        "signalforge.engines.forecasting.calibrated_replay"
    )

    env = dict(os.environ)
    old_pythonpath = env.get("PYTHONPATH", "")

    prepend = [
        str(repo / "src"),
        str(repo),
    ]

    if old_pythonpath:
        prepend.append(old_pythonpath)

    env["PYTHONPATH"] = os.pathsep.join(prepend)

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
            timeout=1800,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "command": cmd,
            "returncode": None,
            "timeout": True,
            "stdout_tail": (
                exc.stdout[-40000:]
                if isinstance(exc.stdout, str)
                else ""
            ),
            "stderr_tail": (
                exc.stderr[-40000:]
                if isinstance(exc.stderr, str)
                else ""
            ),
            "output_root": str(output_root),
            "profiles": [],
            "selected_profile": None,
        }

    outputs = find_jsonl_outputs(
        output_root
    )

    profiles = [
        profile_output(
            path,
            CANARY_DATE,
        )
        for path in outputs
    ]

    valid = [
        p for p in profiles
        if valid_profile(p)
    ]

    valid.sort(
        key=lambda p: (
            -p["row_count"],
            p["path"],
        )
    )

    return {
        "command": cmd,
        "returncode": proc.returncode,
        "timeout": False,
        "stdout_tail": proc.stdout[-40000:],
        "stderr_tail": proc.stderr[-40000:],
        "output_root": str(output_root),
        "jsonl_output_count": len(outputs),
        "profiles": profiles,
        "selected_profile": (
            valid[0]
            if valid
            else None
        ),
        "pythonpath": env["PYTHONPATH"],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "producer": repo / PRODUCER_REL,
        "history": repo / FORECAST_HISTORY_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
        "v1220_summary": repo / V1220_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    workflow = read_json(
        required["workflow"]
    )

    if (
        workflow.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free / (1024**3)
    )

    if (
        free_gib - DISK_RESERVE_GIB
        < DISK_FLOOR_GIB
    ):
        raise RuntimeError(
            "disk safety floor failed"
        )

    s1224 = read_json(
        required["v1224_summary"]
    )

    if (
        s1224.get("decision")
        != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.224 model map binding is not proven"
        )

    s1220 = read_json(
        required["v1220_summary"]
    )

    if (
        s1220.get("decision")
        != "FULL_PHYSICAL_SURFACE_PANELS_AND_FORWARD_TARGETS_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.220 physical targets are not proven"
        )

    bound = s1224.get(
        "bound_model_map"
    )

    if not bound:
        raise RuntimeError(
            "v1.0.224 summary lacks bound model map"
        )

    model_map = Path(
        bound["path"]
    )

    if not model_map.is_file():
        raise RuntimeError(
            f"bound model map missing: {model_map}"
        )

    print("--- v1.4.8 correct-history replay canary v1.0.229 ---")
    print(
        f"producer:                     "
        f"{required['producer']}"
    )
    print(
        f"forecast history:             "
        f"{required['history']}"
    )
    print(
        f"forecast history bytes:       "
        f"{required['history'].stat().st_size}"
    )
    print(
        f"model map:                    "
        f"{model_map}"
    )
    print(
        f"decision date:                "
        f"{CANARY_DATE}"
    )
    print(
        "candidate discovery:          NO"
    )
    print(
        "history source:               EXACT V1228 TOP MATCH"
    )
    print(
        "module invocation:            YES"
    )
    print(
        "Opportunity input:            NO"
    )
    print(
        "Construction input:           NO"
    )
    print()

    schema = validate_history_schema(
        required["history"]
    )

    print("--- Forecast-history schema proof ---")
    print(
        f"sample rows:                  "
        f"{schema['sample_row_count']}"
    )
    print(
        f"sample keys:                  "
        f"{schema['sample_keys']}"
    )
    print(
        f"required keys present:        "
        f"{schema['required_keys_present']}"
    )
    print(
        f"missing required keys:        "
        f"{schema['missing_required_keys']}"
    )
    print(
        f"sample horizons:              "
        f"{schema['sample_horizons']}"
    )
    print(
        f"sample symbols:               "
        f"{schema['sample_symbol_count']}"
    )
    print()

    blockers = []
    warnings = []

    if not schema["required_keys_present"]:
        blockers.append(
            "forecast_history_missing_required_loader_keys:"
            + ",".join(schema["missing_required_keys"])
        )

    canary = None

    if not blockers:
        print(
            "--- run one-date module replay canary ---",
            flush=True,
        )

        canary = run_canary(
            repo=repo,
            producer=required["producer"],
            history=required["history"],
            model_map=model_map,
            output_root=(
                repo
                / OUT_DIR_REL
                / f"replay_{CANARY_DATE}"
            ),
        )

        selected = canary.get(
            "selected_profile"
        )

        print(
            f"returncode:                   "
            f"{canary.get('returncode')}"
        )
        print(
            f"jsonl outputs:                "
            f"{canary.get('jsonl_output_count', 0)}"
        )
        print(
            f"selected rows:                "
            f"{selected['row_count'] if selected else None}"
        )
        print(
            f"selected symbols:             "
            f"{selected['symbol_count'] if selected else None}"
        )
        print(
            f"selected horizons:            "
            f"{selected['horizons'] if selected else None}"
        )

        if canary.get("returncode") != 0:
            if canary.get("stdout_tail"):
                print("--- stdout tail ---")
                print(
                    canary["stdout_tail"]
                )
            if canary.get("stderr_tail"):
                print("--- stderr tail ---")
                print(
                    canary["stderr_tail"]
                )

        print()

        if canary.get("timeout"):
            blockers.append(
                "correct_history_replay_canary_timeout"
            )
        elif canary.get("returncode") != 0:
            blockers.append(
                "correct_history_replay_canary_nonzero_exit:"
                f"{canary.get('returncode')}"
            )
        elif selected is None:
            blockers.append(
                "correct_history_replay_canary_no_valid_output_profile"
            )

    ready = not blockers

    if ready:
        decision = (
            "CORRECT_FORECAST_HISTORY_ONE_DATE_V148_REPLAY_PROVEN"
        )
        next_gate = (
            "RERUN_THREE_DATE_V148_REPLAY_WITH_CORRECT_HISTORY"
        )
    else:
        decision = (
            "CORRECT_FORECAST_HISTORY_V148_REPLAY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_CORRECT_HISTORY_CANARY_EXCEPTION_OR_OUTPUT_SCHEMA"
        )

    out_dir = (
        repo / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_correct_history_canary_evidence"
        ),
        "runtime_version": VERSION,
        "producer": str(
            required["producer"]
        ),
        "history": str(
            required["history"]
        ),
        "history_bytes": (
            required["history"].stat().st_size
        ),
        "model_map": str(
            model_map
        ),
        "decision_date": CANARY_DATE,
        "history_schema": schema,
        "canary": canary,
        "candidate_discovery_used": False,
        "history_binding_basis": (
            "v1.0.228 top candidate: exact 5/5 loader key match "
            "under current_run/02_forecast/02B_forecast_history"
        ),
        "opportunity_input_used": False,
        "construction_input_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_correct_history_canary_evidence_v1229.json"
    )

    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_correct_history_canary_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "history": str(
            required["history"]
        ),
        "history_schema_ready": (
            schema["required_keys_present"]
        ),
        "model_map": str(
            model_map
        ),
        "decision_date": CANARY_DATE,
        "canary_returncode": (
            canary.get("returncode")
            if canary
            else None
        ),
        "selected_profile": (
            canary.get("selected_profile")
            if canary
            else None
        ),
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(
            evidence_path
        ),
    }

    summary_path = (
        out_dir
        / "v148_correct_history_canary_summary_v1229.json"
    )

    write_json(
        summary_path,
        summary,
    )

    print("--- compact result ---")
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        f"history:                      "
        f"{required['history']}"
    )
    print(
        f"history_schema_ready:         "
        f"{schema['required_keys_present']}"
    )
    print(
        f"model_map:                    "
        f"{model_map}"
    )
    print(
        f"decision_date:                "
        f"{CANARY_DATE}"
    )

    if canary:
        selected = canary.get(
            "selected_profile"
        )

        print(
            f"canary_returncode:            "
            f"{canary.get('returncode')}"
        )
        print(
            f"canary_rows:                  "
            f"{selected['row_count'] if selected else None}"
        )
        print(
            f"canary_symbols:               "
            f"{selected['symbol_count'] if selected else None}"
        )
        print(
            f"canary_horizons:              "
            f"{selected['horizons'] if selected else None}"
        )

    print(
        f"warning_count:                "
        f"{len(warnings)}"
    )

    for warning in warnings:
        print(
            f"  WARNING: {warning}"
        )

    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"next_gate:                    "
        f"{next_gate}"
    )
    print(
        f"evidence:                     "
        f"{evidence_path}"
    )
    print(
        f"summary:                      "
        f"{summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
