
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.223"

V1222_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_feature_history_replay_binding_v1222/"
    "v148_feature_history_replay_binding_summary_v1222.json"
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
    "artifacts/current_run/04_bounded_v148_historical_replay_v1223"
)

FROZEN_FORECAST_ROOT_REL = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148"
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

PATH_LITERAL_RE = re.compile(
    r'["\']([^"\']+\.(?:json|jsonl|csv|pkl|joblib|parquet))["\']',
    re.IGNORECASE,
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def parse_date(s: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except Exception:
        return None


def resolve_recorded_path(repo: Path, raw: str) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    return repo / Path(raw.replace("\\", os.sep).replace("/", os.sep))


def nearest_on_or_after(
    dates: list[str],
    anchor: str,
) -> str:
    target = parse_date(anchor)
    parsed = [
        (parse_date(x), x)
        for x in dates
        if parse_date(x) is not None
    ]
    parsed.sort()
    for d, raw in parsed:
        if d >= target:
            return raw
    return parsed[-1][1]


def source_literal_candidates(
    repo: Path,
    producer: Path,
) -> list[Path]:
    out = []
    try:
        text = producer.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
    except Exception:
        return out

    seen = set()
    for m in PATH_LITERAL_RE.finditer(text):
        raw = m.group(1)
        lower = raw.lower()
        if not (
            "model" in lower
            or "map" in lower
            or "forecast" in lower
            or "v148" in lower
        ):
            continue

        path = resolve_recorded_path(repo, raw)
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        if path.is_file():
            out.append(path)

    return out


def frozen_root_candidates(repo: Path) -> list[Path]:
    root = repo / FROZEN_FORECAST_ROOT_REL
    if not root.is_dir():
        return []

    candidates = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        lower = path.name.lower()
        if path.suffix.lower() != ".json":
            continue
        if "model" in lower or "map" in lower:
            candidates.append(path)

    return candidates


def json_key_inventory(path: Path) -> set[str]:
    try:
        obj = read_json(path)
    except Exception:
        return set()

    keys = set()

    def walk(v: Any, depth: int = 0) -> None:
        if depth > 5:
            return
        if isinstance(v, dict):
            for k, child in v.items():
                keys.add(str(k).lower())
                walk(child, depth + 1)
        elif isinstance(v, list):
            for child in v[:20]:
                walk(child, depth + 1)

    walk(obj)
    return keys


def score_model_map(path: Path) -> int:
    lower = path.name.lower()
    score = 0

    if "model_map" in lower or "model-map" in lower:
        score += 250
    elif "model" in lower and "map" in lower:
        score += 200
    elif "model" in lower:
        score += 80

    if "v148" in str(path).lower():
        score += 100

    keys = json_key_inventory(path)

    if any("horizon" in k for k in keys):
        score += 80
    if any("model" in k for k in keys):
        score += 80
    if any(
        str(h) in keys
        for h in EXPECTED_HORIZONS
    ):
        score += 25

    return score


def choose_model_map(
    repo: Path,
    producer: Path,
) -> tuple[Path | None, list[dict[str, Any]]]:
    candidates = []
    seen = set()

    for path in (
        source_literal_candidates(repo, producer)
        + frozen_root_candidates(repo)
    ):
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)

        candidates.append({
            "path": str(path),
            "relative_path": (
                str(path.relative_to(repo))
                if path.is_relative_to(repo)
                else None
            ),
            "size_bytes": path.stat().st_size,
            "score": score_model_map(path),
            "keys": sorted(json_key_inventory(path))[:250],
        })

    candidates.sort(
        key=lambda x: (
            -x["score"],
            x["path"],
        )
    )

    if not candidates or candidates[0]["score"] <= 0:
        return None, candidates

    return Path(candidates[0]["path"]), candidates


def find_output_jsonl(root: Path) -> list[Path]:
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


def bind_key(
    obj: dict[str, Any],
    aliases: list[str],
) -> str | None:
    lower = {
        str(k).lower(): k
        for k in obj
    }
    for alias in aliases:
        if alias.lower() in lower:
            return lower[alias.lower()]
    return None


def profile_replay_output(
    path: Path,
    expected_date: str,
) -> dict[str, Any]:
    row_count = 0
    symbols = set()
    horizons = set()
    date_values = set()
    missing_expected_fields = 0
    finite_field_counts = {
        field: 0
        for field in EXPECTED_FIELDS
    }
    sample_rows = []
    schema = None
    bindings = None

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
                sym_key = bindings["symbol"]
                date_key = bindings["date"]
                h_key = bindings["horizon"]

                if sym_key is not None:
                    symbols.add(str(obj.get(sym_key)))
                if date_key is not None:
                    date_values.add(str(obj.get(date_key))[:10])
                if h_key is not None:
                    try:
                        horizons.add(int(obj.get(h_key)))
                    except Exception:
                        pass

            missing_here = False
            for field in EXPECTED_FIELDS:
                value = obj.get(field)
                try:
                    x = float(value)
                    if x == x and abs(x) != float("inf"):
                        finite_field_counts[field] += 1
                    else:
                        missing_here = True
                except Exception:
                    missing_here = True

            if missing_here:
                missing_expected_fields += 1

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
        "finite_field_counts": finite_field_counts,
        "rows_with_missing_expected_fields": missing_expected_fields,
        "sample_rows": sample_rows,
    }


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
        timeout=600,
    )

    jsonls = find_output_jsonl(output_root)
    profiles = [
        profile_replay_output(
            path,
            decision_date,
        )
        for path in jsonls
    ]

    valid_profiles = [
        p for p in profiles
        if p["row_count"] > 0
        and p["bindings"]
        and p["bindings"]["symbol"] is not None
        and p["bindings"]["horizon"] is not None
        and set(p["horizons"]) == EXPECTED_HORIZONS
        and all(
            p["finite_field_counts"][field] == p["row_count"]
            for field in EXPECTED_FIELDS
        )
    ]

    valid_profiles.sort(
        key=lambda p: (
            not p["expected_date_present"],
            -p["row_count"],
            p["path"],
        )
    )

    return {
        "decision_date": decision_date,
        "command": cmd,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-20000:],
        "stderr": proc.stderr[-20000:],
        "output_root": str(output_root),
        "jsonl_profiles": profiles,
        "selected_profile": (
            valid_profiles[0]
            if valid_profiles
            else None
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1222_summary": repo / V1222_SUMMARY_REL,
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
            "v1.0.222 replay binding is not proven"
        )

    s1220 = read_json(required["v1220_summary"])
    if (
        s1220.get("decision")
        != "FULL_PHYSICAL_SURFACE_PANELS_AND_FORWARD_TARGETS_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.220 physical targets are not proven"
        )

    producer_rel = (
        s1222["best_producer"]["relative_path"]
    )
    producer = repo / producer_rel
    history = Path(
        s1222["best_feature_path"]["resolved"]
    )

    if not producer.is_file():
        raise RuntimeError(
            f"bound producer missing: {producer}"
        )
    if not history.is_file():
        raise RuntimeError(
            f"bound feature history missing: {history}"
        )

    calendar = read_json(required["calendar"])
    calendar_dates = sorted(
        set(calendar.get("dates") or [])
    )
    replay_dates = [
        nearest_on_or_after(
            calendar_dates,
            anchor,
        )
        for anchor in TARGET_ANCHORS
    ]

    model_map, model_candidates = choose_model_map(
        repo,
        producer,
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print("--- bounded v1.4.8 historical replay v1.0.223 ---")
    print(f"producer:                     {producer}")
    print(f"feature history:              {history}")
    print(f"feature history bytes:        {history.stat().st_size}")
    print(f"replay dates:                 {replay_dates}")
    print("Opportunity input:            NO")
    print("Construction input:           NO")
    print("option input:                 NO")
    print()

    print("--- model-map candidates ---")
    for rec in model_candidates[:30]:
        print(
            f"score={rec['score']} "
            f"bytes={rec['size_bytes']} "
            f"{rec['path']}"
        )
    print()

    if model_map is None:
        blockers = [
            "no_frozen_v148_model_map_bound_from_producer_or_accepted_forecast_root"
        ]
        summary = {
            "artifact_type": (
                "signalforge_bounded_v148_historical_replay_summary"
            ),
            "runtime_version": VERSION,
            "is_ready": False,
            "decision": "BOUNDED_V148_HISTORICAL_REPLAY_BLOCKED",
            "producer": str(producer),
            "history": str(history),
            "replay_dates": replay_dates,
            "model_map_candidates": model_candidates,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": 0,
            "warnings": [],
            "next_gate": (
                "INSPECT_ONLY_FROZEN_V148_MODEL_MAP_BINDING"
            ),
        }
        summary_path = (
            out_dir
            / "bounded_v148_historical_replay_summary_v1223.json"
        )
        write_json(summary_path, summary)

        print("--- compact result ---")
        print("is_ready:                     False")
        print(
            "decision:                     "
            "BOUNDED_V148_HISTORICAL_REPLAY_BLOCKED"
        )
        print(f"producer:                     {producer}")
        print(f"history:                      {history}")
        print(f"model_map:                    None")
        print(f"replay_dates:                 {replay_dates}")
        print(f"blocker_count:                {len(blockers)}")
        for blocker in blockers:
            print(f"  BLOCKER: {blocker}")
        print(
            "next_gate:                    "
            "INSPECT_ONLY_FROZEN_V148_MODEL_MAP_BINDING"
        )
        print(f"summary:                      {summary_path}")
        return 0

    print(f"selected model map:           {model_map}")
    print()

    runs = []
    for i, day in enumerate(replay_dates, 1):
        print(
            f"--- replay {i}/{len(replay_dates)}: {day} ---",
            flush=True,
        )
        run_root = out_dir / f"replay_{day}"
        result = run_replay(
            repo,
            producer,
            history,
            model_map,
            day,
            run_root,
        )
        runs.append(result)

        selected = result["selected_profile"]

        print(
            f"returncode={result['returncode']} "
            f"jsonl_files={len(result['jsonl_profiles'])} "
            f"selected_rows="
            f"{selected['row_count'] if selected else None} "
            f"symbols="
            f"{selected['symbol_count'] if selected else None} "
            f"horizons="
            f"{selected['horizons'] if selected else None}",
            flush=True,
        )

        if result["returncode"] != 0:
            print("--- stderr tail ---")
            print(result["stderr"])
        print()

    blockers = []
    warnings = []

    for result in runs:
        day = result["decision_date"]

        if result["returncode"] != 0:
            blockers.append(
                f"v148_replay_nonzero_exit:{day}:{result['returncode']}"
            )
            continue

        selected = result["selected_profile"]
        if selected is None:
            blockers.append(
                f"no_valid_v148_replay_output_profile:{day}"
            )
            continue

        if set(selected["horizons"]) != EXPECTED_HORIZONS:
            blockers.append(
                f"missing_expected_horizons:{day}:{selected['horizons']}"
            )

        if selected["row_count"] < 5:
            blockers.append(
                f"too_few_forecast_rows:{day}:{selected['row_count']}"
            )

        if (
            selected["bindings"]["date"] is not None
            and not selected["expected_date_present"]
        ):
            blockers.append(
                f"decision_date_not_present_in_output:{day}"
            )

        for field in EXPECTED_FIELDS:
            if (
                selected["finite_field_counts"][field]
                != selected["row_count"]
            ):
                blockers.append(
                    f"nonfinite_or_missing_forecast_field:"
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
            "BOUNDED_V148_HISTORICAL_REPLAY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPLAY_MODEL_MAP_OR_OUTPUT_SCHEMA"
        )

    evidence = {
        "artifact_type": (
            "signalforge_bounded_v148_historical_replay_evidence"
        ),
        "runtime_version": VERSION,
        "producer": str(producer),
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "model_map": str(model_map),
        "model_map_candidates": model_candidates,
        "target_anchors": TARGET_ANCHORS,
        "replay_dates": replay_dates,
        "runs": runs,
        "expected_horizons": sorted(EXPECTED_HORIZONS),
        "expected_fields": sorted(EXPECTED_FIELDS),
        "opportunity_input_used": False,
        "construction_input_used": False,
        "option_input_used": False,
    }
    evidence_path = (
        out_dir
        / "bounded_v148_historical_replay_evidence_v1223.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_bounded_v148_historical_replay_summary"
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
            if r["returncode"] == 0
            and r["selected_profile"] is not None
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
        / "bounded_v148_historical_replay_summary_v1223.json"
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
        p = r["selected_profile"]
        print(
            f"  {r['decision_date']}: "
            f"returncode={r['returncode']} "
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
