
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.225"

V1222_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_feature_history_replay_binding_v1222/"
    "v148_feature_history_replay_binding_summary_v1222.json"
)
V1224_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_model_map_binding_v1224/"
    "frozen_v148_model_map_binding_summary_v1224.json"
)
V1220_SUMMARY_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "full_physical_surface_targets_summary_v1220.json"
)
CALENDAR_REL = Path(
    "artifacts/current_run/04_located_historical_quote_index_inspector_v1211/"
    "historical_option_observation_calendar_v1211.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_bound_model_map_v148_replay_v1225"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_ANCHORS = [
    "2022-06-01",
    "2024-01-02",
    "2026-07-10",
]

EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = {
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
}

HORIZON_ALIASES = [
    "horizon",
    "horizon_days",
    "forecast_horizon",
    "forecast_horizon_days",
]
DATE_ALIASES = [
    "decision_date",
    "date",
    "as_of",
    "as_of_date",
    "forecast_date",
]
SYMBOL_ALIASES = [
    "symbol",
    "ticker",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def parse_date(value: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except Exception:
        return None


def nearest_on_or_after(
    dates: list[str],
    anchor: str,
) -> str:
    target = parse_date(anchor)
    parsed = sorted(
        (parse_date(x), x)
        for x in dates
        if parse_date(x) is not None
    )
    for d, raw in parsed:
        if d >= target:
            return raw
    return parsed[-1][1]


def bind_key(
    obj: dict[str, Any],
    aliases: list[str],
) -> str | None:
    lower = {
        str(k).lower(): k
        for k in obj.keys()
    }
    for alias in aliases:
        hit = lower.get(alias.lower())
        if hit is not None:
            return hit
    return None


def finite(value: Any) -> bool:
    try:
        x = float(value)
    except Exception:
        return False
    return x == x and abs(x) != float("inf")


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
    date_values = set()

    finite_counts = {
        field: 0
        for field in EXPECTED_FIELDS
    }

    schema = None
    bindings = None
    samples = []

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

            if len(samples) < 3:
                samples.append(obj)

            if bindings:
                sym_key = bindings.get("symbol")
                date_key = bindings.get("date")
                horizon_key = bindings.get("horizon")

                if sym_key is not None:
                    symbols.add(str(obj.get(sym_key)))

                if date_key is not None:
                    date_values.add(str(obj.get(date_key))[:10])

                if horizon_key is not None:
                    try:
                        horizons.add(int(obj.get(horizon_key)))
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
        "date_values": sorted(date_values),
        "expected_date_present": expected_date in date_values,
        "schema": schema,
        "bindings": bindings,
        "finite_field_counts": finite_counts,
        "sample_rows": samples,
    }


def choose_valid_profile(
    profiles: list[dict[str, Any]],
    expected_date: str,
) -> dict[str, Any] | None:
    valid = []

    for p in profiles:
        bindings = p.get("bindings") or {}

        if p["row_count"] <= 0:
            continue
        if bindings.get("symbol") is None:
            continue
        if bindings.get("horizon") is None:
            continue
        if set(p["horizons"]) != EXPECTED_HORIZONS:
            continue
        if any(
            p["finite_field_counts"][field] != p["row_count"]
            for field in EXPECTED_FIELDS
        ):
            continue

        date_key = bindings.get("date")
        if date_key is not None and not p["expected_date_present"]:
            continue

        valid.append(p)

    valid.sort(
        key=lambda p: (
            -p["row_count"],
            p["path"],
        )
    )
    return valid[0] if valid else None


def run_replay(
    repo: Path,
    producer: Path,
    history: Path,
    model_map: Path,
    decision_date: str,
    output_root: Path,
) -> dict[str, Any]:
    if output_root.exists():
        shutil.rmtree(output_root)
    output_root.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-u",
        str(producer),
        "--repository-root",
        str(repo),
        "--history",
        str(history),
        "--model-map",
        str(model_map),
        "--decision-date",
        decision_date,
        "--output-root",
        str(output_root),
    ]

    proc = subprocess.run(
        cmd,
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=900,
    )

    outputs = find_jsonl_outputs(output_root)
    profiles = [
        profile_output(path, decision_date)
        for path in outputs
    ]

    selected = choose_valid_profile(
        profiles,
        decision_date,
    )

    return {
        "decision_date": decision_date,
        "command": cmd,
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout[-30000:],
        "stderr_tail": proc.stderr[-30000:],
        "output_root": str(output_root),
        "jsonl_output_count": len(outputs),
        "profiles": profiles,
        "selected_profile": selected,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1222_summary": repo / V1222_SUMMARY_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
        "v1220_summary": repo / V1220_SUMMARY_REL,
        "calendar": repo / CALENDAR_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    workflow = read_json(required["workflow"])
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
        raise RuntimeError("disk safety floor failed")

    s1222 = read_json(required["v1222_summary"])
    if (
        s1222.get("decision")
        != "V148_HISTORICAL_FEATURE_HISTORY_AND_REPLAY_PRODUCER_BOUND"
    ):
        raise RuntimeError(
            "v1.0.222 producer/history binding is not proven"
        )

    s1224 = read_json(required["v1224_summary"])
    if (
        s1224.get("decision")
        != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.224 model-map binding is not proven"
        )

    s1220 = read_json(required["v1220_summary"])
    if (
        s1220.get("decision")
        != "FULL_PHYSICAL_SURFACE_PANELS_AND_FORWARD_TARGETS_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.220 physical targets are not proven"
        )

    producer = repo / s1222["best_producer"]["relative_path"]
    history = Path(s1222["best_feature_path"]["resolved"])

    bound = s1224.get("bound_model_map")
    if not bound:
        raise RuntimeError(
            "v1.0.224 summary missing bound_model_map"
        )

    model_map = Path(bound["path"])

    for label, path in {
        "producer": producer,
        "history": history,
        "model_map": model_map,
    }.items():
        if not path.is_file():
            raise RuntimeError(
                f"bound {label} missing: {path}"
            )

    calendar = read_json(required["calendar"])
    dates = sorted(
        set(calendar.get("dates") or [])
    )
    replay_dates = [
        nearest_on_or_after(
            dates,
            anchor,
        )
        for anchor in TARGET_ANCHORS
    ]

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print("--- bound-model-map v1.4.8 replay v1.0.225 ---")
    print(f"producer:                     {producer}")
    print(f"history:                      {history}")
    print(f"model_map:                    {model_map}")
    print(f"replay_dates:                 {replay_dates}")
    print("model-map discovery:          NO")
    print("Opportunity input:            NO")
    print("Construction input:           NO")
    print("option input:                 NO")
    print()

    runs = []

    for i, day in enumerate(replay_dates, 1):
        print(
            f"--- replay {i}/{len(replay_dates)}: {day} ---",
            flush=True,
        )

        run_root = out_dir / f"replay_{day}"

        try:
            result = run_replay(
                repo,
                producer,
                history,
                model_map,
                day,
                run_root,
            )
        except subprocess.TimeoutExpired as exc:
            result = {
                "decision_date": day,
                "command": exc.cmd,
                "returncode": None,
                "timeout": True,
                "stdout_tail": (
                    (exc.stdout or "")[-30000:]
                    if isinstance(exc.stdout, str)
                    else ""
                ),
                "stderr_tail": (
                    (exc.stderr or "")[-30000:]
                    if isinstance(exc.stderr, str)
                    else ""
                ),
                "output_root": str(run_root),
                "jsonl_output_count": 0,
                "profiles": [],
                "selected_profile": None,
            }

        runs.append(result)

        selected = result["selected_profile"]

        print(
            f"returncode={result['returncode']} "
            f"jsonl_files={result['jsonl_output_count']} "
            f"rows={selected['row_count'] if selected else None} "
            f"symbols={selected['symbol_count'] if selected else None} "
            f"horizons={selected['horizons'] if selected else None}",
            flush=True,
        )

        if result["returncode"] not in (0,):
            if result.get("stdout_tail"):
                print("--- stdout tail ---")
                print(result["stdout_tail"])
            if result.get("stderr_tail"):
                print("--- stderr tail ---")
                print(result["stderr_tail"])

        print()

    blockers = []
    warnings = []

    for result in runs:
        day = result["decision_date"]

        if result.get("timeout"):
            blockers.append(
                f"v148_replay_timeout:{day}"
            )
            continue

        if result["returncode"] != 0:
            blockers.append(
                f"v148_replay_nonzero_exit:{day}:{result['returncode']}"
            )
            continue

        selected = result["selected_profile"]

        if selected is None:
            blockers.append(
                f"no_valid_v148_replay_output:{day}"
            )
            continue

        if set(selected["horizons"]) != EXPECTED_HORIZONS:
            blockers.append(
                f"missing_horizons:{day}:{selected['horizons']}"
            )

        if selected["row_count"] < 5:
            blockers.append(
                f"too_few_rows:{day}:{selected['row_count']}"
            )

        for field in EXPECTED_FIELDS:
            if (
                selected["finite_field_counts"][field]
                != selected["row_count"]
            ):
                blockers.append(
                    f"forecast_field_nonfinite:"
                    f"{day}:{field}:"
                    f"{selected['finite_field_counts'][field]}/"
                    f"{selected['row_count']}"
                )

    ready = not blockers

    if ready:
        decision = (
            "BOUNDED_MULTI_DATE_V148_HISTORICAL_REPLAY_PROVEN"
        )
        next_gate = (
            "MATERIALIZE_FULL_HISTORICAL_V148_FORECAST_PANEL_AND_JOIN_PHYSICAL_TARGETS"
        )
    else:
        decision = (
            "BOUND_MODEL_MAP_V148_HISTORICAL_REPLAY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_PRODUCER_RUNTIME_OR_OUTPUT_SCHEMA"
        )

    evidence = {
        "artifact_type": (
            "signalforge_bound_model_map_v148_replay_evidence"
        ),
        "runtime_version": VERSION,
        "producer": str(producer),
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "model_map": str(model_map),
        "model_map_binding": bound,
        "replay_dates": replay_dates,
        "runs": runs,
        "expected_horizons": sorted(EXPECTED_HORIZONS),
        "expected_fields": sorted(EXPECTED_FIELDS),
        "model_map_discovery_used": False,
        "opportunity_input_used": False,
        "construction_input_used": False,
        "option_input_used": False,
    }

    evidence_path = (
        out_dir
        / "bound_model_map_v148_replay_evidence_v1225.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_bound_model_map_v148_replay_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "producer": str(producer),
        "history": str(history),
        "model_map": str(model_map),
        "replay_dates": replay_dates,
        "replay_count": len(runs),
        "successful_replay_count": sum(
            1
            for r in runs
            if (
                r.get("returncode") == 0
                and r.get("selected_profile") is not None
            )
        ),
        "selected_profiles": {
            r["decision_date"]: r["selected_profile"]
            for r in runs
        },
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "bound_model_map_v148_replay_summary_v1225.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"producer:                     {producer}")
    print(f"history:                      {history}")
    print(f"model_map:                    {model_map}")
    print(f"replay_dates:                 {replay_dates}")
    print(f"replay_count:                 {len(runs)}")
    print(
        f"successful_replay_count:      "
        f"{summary['successful_replay_count']}"
    )

    for r in runs:
        p = r.get("selected_profile")
        print(
            f"  {r['decision_date']}: "
            f"returncode={r.get('returncode')} "
            f"rows={p['row_count'] if p else None} "
            f"symbols={p['symbol_count'] if p else None} "
            f"horizons={p['horizons'] if p else None}"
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
