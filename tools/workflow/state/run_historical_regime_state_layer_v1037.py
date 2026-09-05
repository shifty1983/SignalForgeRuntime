from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.37"
WORKSTREAM = "HISTORICAL"
START_DATE = "2021-06-01"
END_DATE = "2026-05-31"
EXPECTED_LAST_SESSION = "2026-05-29"

FRED_SOURCE_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_support/fred_regime/fred_regime_pipeline/"
    "signalforge_fred_regime_pipeline.json"
)
MARKET_SOURCE_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_raw/market_price/"
    "signalforge_qc_replay_market_price_behavior_input.json"
)

WEEKLY_RUNNER_REL = Path("tools/workflow/refresh_current_fred_weekly_v1511.py")
MAP_RUNNER_REL = Path("tools/workflow/build_current_full_calendar_regime_date_map.py")

WEEKLY_DIR_REL = Path("artifacts/current_run/01_state/fred_weekly")
WEEKLY_FILE_REL = WEEKLY_DIR_REL / "signalforge_weekly_regime_feature_history_v1511.jsonl"

MAP_DIR_REL = Path("artifacts/current_run/01_state/regime_date_map")
MAP_FILE_REL = MAP_DIR_REL / "signalforge_historical_regime_date_map.json"

REPORT_DIR_REL = Path("artifacts/current_run/01_state/regime_rebuild_v1037")
SUMMARY_REL = REPORT_DIR_REL / "signalforge_historical_regime_state_layer_v1037_summary.json"
WEEKLY_LOG_REL = REPORT_DIR_REL / "fred_weekly_v1511_stdout.log"
MAP_LOG_REL = REPORT_DIR_REL / "regime_date_map_stdout.log"
HISTORICAL_BASELINE_DIR_REL = REPORT_DIR_REL / "historical_baseline"
HISTORICAL_BASELINE_FILE_REL = HISTORICAL_BASELINE_DIR_REL / "signalforge_weekly_regime_feature_history_v1511.jsonl"

TRACKER_REL = Path("workflow/current/historical_canonical_rebuild_tracker_v100.json")
TRACKER_MD_REL = Path("workflow/current/historical_canonical_rebuild_tracker_v100.md")
WORKFLOW_CONTRACT_REL = Path("workflow/current/workflow_contract.json")

# Discarded package from the sequencing mistake immediately before this stage.
V1034_PATHS = (
    Path("run_signalforge_historical_option_state_from_thetadata_v1034.ps1"),
    Path("tools/workflow/state/build_historical_option_state_from_thetadata_v1034.py"),
    Path("artifacts/current_run/01_state/option_behavior_thetadata_v1034"),
)

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".next")
    temp.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(temp, path)


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".next")
    temp.write_text(text, encoding="ascii", errors="replace")
    os.replace(temp, path)


def cleanup_discarded_v1034(repo: Path) -> list[str]:
    removed = []
    for rel in V1034_PATHS:
        p = repo / rel
        if not p.exists():
            continue
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()
        removed.append(str(rel).replace("\\", "/"))
    return removed



def build_historical_baseline(
    source_path: Path,
    destination_path: Path,
    *,
    start_date: str,
    last_session: str,
) -> dict[str, Any]:
    if not source_path.is_file():
        raise RuntimeError(
            f"Accepted FRED Weekly baseline is missing: {source_path}"
        )

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temp = destination_path.with_name(destination_path.name + ".next")

    kept = 0
    excluded_before = 0
    excluded_after = 0
    dates = set()

    with source_path.open("r", encoding="utf-8-sig") as src, \
         temp.open("w", encoding="utf-8", newline="\n") as dst:
        for line_number, raw in enumerate(src, start=1):
            line = raw.strip()
            if not line:
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise RuntimeError(
                    f"Baseline contains non-object row at line {line_number}"
                )
            d = str(
                row.get("date")
                or row.get("decision_date")
                or row.get("feature_date")
                or ""
            )[:10]
            if not ISO_DATE.match(d):
                raise RuntimeError(
                    f"Baseline row {line_number} has no valid date."
                )
            if d < start_date:
                excluded_before += 1
                continue
            if d > last_session:
                excluded_after += 1
                continue
            if d in dates:
                raise RuntimeError(
                    f"Accepted baseline has duplicate date within historical window: {d}"
                )
            dates.add(d)
            dst.write(json.dumps(row, sort_keys=True, default=str) + "\n")
            kept += 1

    os.replace(temp, destination_path)

    if not dates:
        raise RuntimeError("Historically scoped FRED Weekly baseline is empty.")
    if min(dates) != start_date:
        raise RuntimeError(
            f"Historical baseline min date mismatch: {min(dates)} != {start_date}"
        )
    if max(dates) != last_session:
        raise RuntimeError(
            f"Historical baseline max date mismatch: {max(dates)} != {last_session}"
        )

    return {
        "source_path": str(source_path),
        "destination_path": str(destination_path),
        "kept_row_count": kept,
        "excluded_before_start_count": excluded_before,
        "excluded_after_last_session_count": excluded_after,
        "min_date": min(dates),
        "max_date": max(dates),
    }


def run_logged(
    cmd: list[str],
    *,
    cwd: Path,
    log_path: Path,
    label: str,
) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"\n--- {label} ---", flush=True)
    print("command:", " ".join(cmd), flush=True)

    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    captured = []
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line, end="", flush=True)
        captured.append(line)

    rc = proc.wait()
    log_path.write_text("".join(captured), encoding="utf-8")

    if rc != 0:
        raise RuntimeError(f"{label} failed with exit code {rc}")


def load_weekly_dates(path: Path) -> tuple[set[str], int]:
    dates = set()
    rows = 0
    duplicates = 0

    with path.open("r", encoding="utf-8-sig") as f:
        for line_number, raw in enumerate(f, start=1):
            line = raw.strip()
            if not line:
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise RuntimeError(
                    f"Weekly output contains non-object row at line {line_number}"
                )
            d = str(
                row.get("date")
                or row.get("decision_date")
                or row.get("feature_date")
                or ""
            )[:10]
            if not ISO_DATE.match(d):
                raise RuntimeError(
                    f"Weekly output row {line_number} has no valid date field. "
                    f"keys={sorted(row.keys())}"
                )
            if d in dates:
                duplicates += 1
            dates.add(d)
            rows += 1

    if duplicates:
        raise RuntimeError(f"Weekly output has duplicate dates: {duplicates}")

    return dates, rows


def candidate_date_sets(obj: Any) -> list[tuple[str, set[str]]]:
    found: list[tuple[str, set[str]]] = []

    def walk(x: Any, path: str) -> None:
        if isinstance(x, dict):
            date_keys = {
                str(k) for k in x.keys()
                if isinstance(k, str) and ISO_DATE.match(k)
            }
            if len(date_keys) >= 10:
                found.append((path + "::<date_keys>", date_keys))

            row_dates = set()
            for field in (
                "date",
                "decision_date",
                "market_date",
                "feature_date",
                "quote_date",
            ):
                v = x.get(field)
                if isinstance(v, str) and ISO_DATE.match(v[:10]):
                    row_dates.add(v[:10])
            if row_dates:
                found.append((path + "::<row_date>", row_dates))

            for k, v in x.items():
                walk(v, f"{path}.{k}")

        elif isinstance(x, list):
            values = set()
            for item in x:
                if isinstance(item, str) and ISO_DATE.match(item[:10]):
                    values.add(item[:10])
                elif isinstance(item, dict):
                    for field in (
                        "date",
                        "decision_date",
                        "market_date",
                        "feature_date",
                        "quote_date",
                    ):
                        v = item.get(field)
                        if isinstance(v, str) and ISO_DATE.match(v[:10]):
                            values.add(v[:10])
                            break
            if len(values) >= 10:
                found.append((path + "::<list_dates>", values))

            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")

    walk(obj, "$")
    return found


def select_map_date_set(obj: Any, weekly_dates: set[str]) -> tuple[str, set[str]]:
    candidates = candidate_date_sets(obj)
    if not candidates:
        raise RuntimeError(
            "Could not resolve a historical date surface from regime date-map output."
        )

    # Prefer exact parity with the weekly surface. Otherwise choose the candidate
    # with highest overlap, then greatest size. This is validation only; it does
    # not alter regime semantics.
    ranked = sorted(
        candidates,
        key=lambda item: (
            len(item[1] & weekly_dates),
            len(item[1]),
        ),
        reverse=True,
    )
    return ranked[0]


def output_readiness_blockers(obj: Any) -> list[str]:
    blockers = []
    if isinstance(obj, dict):
        if obj.get("is_ready") is False:
            blockers.append("regime_date_map_is_ready_false")
        if obj.get("blocker_count") not in (None, 0):
            blockers.append(
                f"regime_date_map_blocker_count:{obj.get('blocker_count')}"
            )
        direct = obj.get("blockers")
        if isinstance(direct, list) and direct:
            blockers.append(f"regime_date_map_blockers:{direct[:10]}")
    return blockers


def update_tracker_success(repo: Path, summary_path: Path, weekly_rows: int) -> None:
    tracker_path = repo / TRACKER_REL
    if tracker_path.is_file():
        tracker = read_json(tracker_path)

        stages = tracker.get("stages")
        if isinstance(stages, list):
            for item in stages:
                if not isinstance(item, dict):
                    continue
                if item.get("stage") in {
                    "01_historical_source_materialization",
                    "01_historical_state",
                }:
                    item["stage"] = "01_historical_state"
                    item["status"] = "ACTIVE"
                    item["decision"] = "REGIME_STATE_ACCEPTED_ASSET_BEHAVIOR_NEXT"
                    item["substage"] = "asset_behavior"

        tracker["active_stage"] = {
            "stage": "01_historical_state",
            "status": "ACTIVE",
            "workstream": WORKSTREAM,
            "decision_window": {
                "start_date": START_DATE,
                "end_date": END_DATE,
                "last_market_session": EXPECTED_LAST_SESSION,
            },
            "historical_baseline_scope": baseline_info,
            "state_engines": {
                "01A_regime": {
                    "status": "ACCEPTED",
                    "decision": "HISTORICAL_REGIME_STATE_READY",
                    "weekly_row_count": weekly_rows,
                    "summary": str(summary_path.relative_to(repo)).replace("\\", "/"),
                },
                "01B_asset_behavior": {"status": "NEXT"},
                "01C_option_behavior": {"status": "WAITING"},
                "01D_state_alignment": {"status": "WAITING"},
            },
        }
        tracker["decision"] = "HISTORICAL_REGIME_STATE_READY"
        tracker["next_gate"] = "RUN_HISTORICAL_ASSET_BEHAVIOR_STATE"
        tracker["updated_utc"] = utc_now()
        atomic_json(tracker_path, tracker)

    contract_path = repo / WORKFLOW_CONTRACT_REL
    if contract_path.is_file():
        contract = read_json(contract_path)
        active = contract.setdefault("active_canonical_rebuild", {})
        active["workstream"] = WORKSTREAM
        active["active_stage"] = {
            "stage_id": "01_historical_state",
            "substage": "01B_asset_behavior",
            "status": "next",
            "completed_state_engines": {
                "01A_regime": {
                    "status": "accepted",
                    "decision": "HISTORICAL_REGIME_STATE_READY",
                }
            },
        }
        active["decision"] = "HISTORICAL_REGIME_STATE_READY"
        active["next_gate"] = "RUN_HISTORICAL_ASSET_BEHAVIOR_STATE"
        active["updated_utc"] = utc_now()
        atomic_json(contract_path, contract)


def update_tracker_failure(repo: Path, error: str) -> None:
    tracker_path = repo / TRACKER_REL
    if not tracker_path.is_file():
        return
    try:
        tracker = read_json(tracker_path)
        tracker["decision"] = "HISTORICAL_REGIME_STATE_BLOCKED"
        tracker["next_gate"] = "REPAIR_ONLY_REPORTED_REGIME_STATE_BLOCKER"
        tracker["last_failure"] = {
            "stage": "01A_historical_regime_state",
            "error": error,
            "utc": utc_now(),
        }
        atomic_json(tracker_path, tracker)
    except Exception:
        pass


def build_ledger(repo: Path, summary: dict[str, Any]) -> None:
    lines = [
        "# SignalForge Historical Canonical Rebuild Tracker",
        "",
        "```text",
        "workstream  : HISTORICAL",
        f"window      : {START_DATE} through {END_DATE}",
        f"last session: {EXPECTED_LAST_SESSION}",
        "tracker     : workflow/current",
        "run files   : artifacts/current_run",
        "",
        "00 data acquisition             ACCEPTED",
        "00 data validation              ACCEPTED",
        "00 options normalization        ACCEPTED",
        "01 historical State             ACTIVE",
        "   01A regime                   ACCEPTED",
        "   01B asset behavior           NEXT",
        "   01C option behavior          WAITING",
        "   01D State alignment          WAITING",
        "02 historical Forecast          WAITING",
        "03 historical Opportunity       WAITING",
        "04 strategy-family eligibility  WAITING",
        "05 Construction                 WAITING",
        "06 outcomes                     WAITING",
        "07 Expectancy                   WAITING",
        "",
        "next gate : RUN_HISTORICAL_ASSET_BEHAVIOR_STATE",
        "```",
        "",
        "## 01A Historical Regime State",
        "",
        f"- FRED Weekly rows: {summary['weekly_row_count']}",
        f"- mapped dates: {summary['map_date_count']}",
        f"- date coverage: {summary['min_date']} through {summary['max_date']}",
        "- source: accepted canonical FRED regime support",
        "- historical State engines were rerun; no current-date workflow was invoked.",
        "- canonical mutation: NONE",
        "",
    ]
    atomic_text(repo / TRACKER_MD_REL, "\n".join(lines))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    python = repo / ".venv/Scripts/python.exe"

    fred_source = repo / FRED_SOURCE_REL
    market_source = repo / MARKET_SOURCE_REL
    weekly_runner = repo / WEEKLY_RUNNER_REL
    map_runner = repo / MAP_RUNNER_REL
    weekly_dir = repo / WEEKLY_DIR_REL
    weekly_file = repo / WEEKLY_FILE_REL
    map_dir = repo / MAP_DIR_REL
    map_file = repo / MAP_FILE_REL
    report_dir = repo / REPORT_DIR_REL
    summary_path = repo / SUMMARY_REL
    weekly_log = repo / WEEKLY_LOG_REL
    map_log = repo / MAP_LOG_REL
    historical_baseline_dir = repo / HISTORICAL_BASELINE_DIR_REL
    historical_baseline_file = repo / HISTORICAL_BASELINE_FILE_REL

    print("\n--- 01A rerun complete HISTORICAL Regime State v1.0.37 ---", flush=True)
    print(f"repository root:      {repo}", flush=True)
    print(f"workstream:           {WORKSTREAM}", flush=True)
    print(f"historical window:    {START_DATE} .. {END_DATE}", flush=True)
    print(f"last market session:  {EXPECTED_LAST_SESSION}", flush=True)
    print("data stage:           CLOSED / REUSED AS INPUT", flush=True)
    print("State engine policy:  RERUN", flush=True)
    print("current-date workflow:NOT RUN", flush=True)
    print("canonical mutation:   NONE", flush=True)

    required = [
        (python, "venv_python"),
        (fred_source, "accepted_fred_regime_support"),
        (market_source, "accepted_market_price_source"),
        (weekly_runner, "frozen_v1511_weekly_runner"),
        (map_runner, "full_calendar_regime_map_runner"),
        (repo / TRACKER_REL, "historical_rebuild_tracker"),
    ]
    blockers = [
        f"missing:{label}:{path}"
        for path, label in required
        if not path.exists()
    ]
    if blockers:
        for blocker in blockers:
            print(f"BLOCKER: {blocker}", flush=True)
        return 2

    removed = cleanup_discarded_v1034(repo)
    if removed:
        print("\n--- remove discarded out-of-sequence v1.0.34 files ---", flush=True)
        for rel in removed:
            print(f"removed: {rel}", flush=True)

    report_dir.mkdir(parents=True, exist_ok=True)
    weekly_dir.mkdir(parents=True, exist_ok=True)
    map_dir.mkdir(parents=True, exist_ok=True)

    try:
        # The accepted FRED Weekly baseline extends beyond this historical
        # replay window. The frozen runner exposes --baseline-dir specifically
        # for this dependency, so give it a scoped copy through the last
        # executable market session. This is a date-scope repair only; rows are
        # copied verbatim and are not transformed.
        baseline_info = build_historical_baseline(
            weekly_file,
            historical_baseline_file,
            start_date=START_DATE,
            last_session=EXPECTED_LAST_SESSION,
        )
        print("\n--- 01A historical baseline scope ---", flush=True)
        print(f"baseline rows kept:      {baseline_info['kept_row_count']:,}", flush=True)
        print(f"post-window rows removed:{baseline_info['excluded_after_last_session_count']:,}", flush=True)
        print(f"baseline coverage:       {baseline_info['min_date']} .. {baseline_info['max_date']}", flush=True)

        # Existing workflow engine, historical semantics. We invoke the Python
        # runner directly so the stale hard-coded date in the current wrapper is
        # never used.
        weekly_cmd = [
            str(python),
            "-u",
            str(weekly_runner),
            "--repo",
            str(repo),
            "--target-date",
            EXPECTED_LAST_SESSION,
            "--baseline-dir",
            str(historical_baseline_dir),
            "--fred-source",
            str(fred_source),
            "--market-price",
            str(market_source),
            "--output-dir",
            str(weekly_dir),
            "--max-macro-lookback-months",
            "18",
            "--periods",
            "1",
            "--weekly-lookback-days",
            "7",
        ]
        run_logged(
            weekly_cmd,
            cwd=repo,
            log_path=weekly_log,
            label="01A.1 frozen v1.5.11 FRED Weekly historical rebuild",
        )

        if not weekly_file.is_file():
            raise RuntimeError(
                f"FRED Weekly runner completed but expected output is missing: {weekly_file}"
            )

        # Existing regime-map engine. Its defaults already target the standard
        # accepted FRED source/current_run regime-map location; only the locked
        # historical date window and frozen parameters are supplied.
        map_cmd = [
            str(python),
            "-u",
            str(map_runner),
            "--start-date",
            START_DATE,
            "--end-date",
            END_DATE,
            "--max-macro-lookback-months",
            "18",
            "--periods",
            "1",
            "--weekly-lookback-days",
            "7",
        ]
        run_logged(
            map_cmd,
            cwd=repo,
            log_path=map_log,
            label="01A.2 historical full-calendar regime date-map rebuild",
        )

        if not map_file.is_file():
            raise RuntimeError(
                f"Regime date-map runner completed but expected output is missing: {map_file}"
            )

        weekly_dates, weekly_rows = load_weekly_dates(weekly_file)
        if not weekly_dates:
            raise RuntimeError("Historical FRED Weekly output is empty.")

        min_date = min(weekly_dates)
        max_date = max(weekly_dates)

        if min_date != START_DATE:
            raise RuntimeError(
                f"Historical FRED Weekly minimum date mismatch: {min_date} != {START_DATE}"
            )
        if max_date != EXPECTED_LAST_SESSION:
            raise RuntimeError(
                "Historical FRED Weekly maximum date mismatch: "
                f"{max_date} != {EXPECTED_LAST_SESSION}"
            )
        if any(d > END_DATE for d in weekly_dates):
            raise RuntimeError("Historical FRED Weekly output contains post-window dates.")

        map_obj = read_json(map_file)
        readiness = output_readiness_blockers(map_obj)
        if readiness:
            raise RuntimeError(";".join(readiness))

        map_surface, map_dates = select_map_date_set(map_obj, weekly_dates)
        if map_dates != weekly_dates:
            missing = sorted(weekly_dates - map_dates)
            extra = sorted(map_dates - weekly_dates)
            raise RuntimeError(
                "Historical regime date-map parity mismatch with FRED Weekly surface. "
                f"map_surface={map_surface}; missing={missing[:10]}; extra={extra[:10]}; "
                f"weekly_count={len(weekly_dates)}; map_count={len(map_dates)}"
            )

        summary = {
            "artifact_type": "signalforge_historical_regime_state_layer",
            "version": VERSION,
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "workstream": WORKSTREAM,
            "decision_window": {
                "start_date": START_DATE,
                "end_date": END_DATE,
                "last_market_session": EXPECTED_LAST_SESSION,
            },
            "data_stage": {
                "status": "CLOSED",
                "fred_input": str(fred_source.relative_to(repo)).replace("\\", "/"),
                "market_calendar_input": str(market_source.relative_to(repo)).replace("\\", "/"),
                "canonical_mutation": "NONE",
            },
            "historical_baseline_scope": baseline_info,
            "state_engines": {
                "fred_weekly_v1511": {
                    "runner": str(weekly_runner.relative_to(repo)).replace("\\", "/"),
                    "status": "RERUN_ACCEPTED",
                    "output": str(weekly_file.relative_to(repo)).replace("\\", "/"),
                },
                "historical_regime_date_map": {
                    "runner": str(map_runner.relative_to(repo)).replace("\\", "/"),
                    "status": "RERUN_ACCEPTED",
                    "output": str(map_file.relative_to(repo)).replace("\\", "/"),
                    "validated_date_surface": map_surface,
                },
            },
            "weekly_row_count": weekly_rows,
            "weekly_unique_date_count": len(weekly_dates),
            "map_date_count": len(map_dates),
            "min_date": min_date,
            "max_date": max_date,
            "date_surface_exact_parity": True,
            "discarded_v1034_paths_removed": removed,
            "current_date_workflow_invoked": False,
            "decision": "HISTORICAL_REGIME_STATE_READY",
            "next_gate": "RUN_HISTORICAL_ASSET_BEHAVIOR_STATE",
            "created_utc": utc_now(),
        }
        atomic_json(summary_path, summary)
        update_tracker_success(repo, summary_path, weekly_rows)
        build_ledger(repo, summary)

        print("\n--- 01A historical Regime State compact ---", flush=True)
        print(f"FRED Weekly rows:         {weekly_rows:,}", flush=True)
        print(f"baseline post-window cut:{baseline_info['excluded_after_last_session_count']:,}", flush=True)
        print(f"unique historical dates: {len(weekly_dates):,}", flush=True)
        print(f"regime mapped dates:      {len(map_dates):,}", flush=True)
        print(f"coverage:                 {min_date} .. {max_date}", flush=True)
        print("weekly/map parity:        EXACT", flush=True)
        print("current-date workflow:    NOT RUN", flush=True)
        print("canonical mutation:       NONE", flush=True)
        print("workflow/current updated: True", flush=True)
        print("decision:                 HISTORICAL_REGIME_STATE_READY", flush=True)
        print("next gate:                RUN_HISTORICAL_ASSET_BEHAVIOR_STATE", flush=True)
        print(f"summary:                  {summary_path}", flush=True)
        return 0

    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        update_tracker_failure(repo, error)
        failure_path = report_dir / "signalforge_historical_regime_state_layer_v1037_failure.json"
        atomic_json(
            failure_path,
            {
                "artifact_type": "signalforge_historical_regime_state_layer_failure",
                "version": VERSION,
                "workstream": WORKSTREAM,
                "is_ready": False,
                "error": error,
                "current_date_workflow_invoked": False,
                "canonical_mutation": "NONE",
                "next_gate": "REPAIR_ONLY_REPORTED_REGIME_STATE_BLOCKER",
                "created_utc": utc_now(),
            },
        )
        print("\n--- 01A concrete blocker ---", flush=True)
        print(error, flush=True)
        print("current-date workflow: NOT RUN", flush=True)
        print("canonical mutation:    NONE", flush=True)
        print(f"failure:               {failure_path}", flush=True)
        print("next gate:             REPAIR_ONLY_REPORTED_REGIME_STATE_BLOCKER", flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
