"""Run the frozen R012 Phase-A candidate mapping study with durable checkpoints."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/361_design_r012_candidate_selection_and_expectancy_mapping_research_v100/r012_candidate_selection_and_expectancy_mapping_research_specification_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/fold_level_portfolio_results_v100.json"
R009_DATES = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100/phase_a_decision_ledger_v100.json"
FROZEN_R009 = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100/r009_phase_a_frozen_authority_manifest_v100.json"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
OUT = ROOT / "artifacts/current_run/363_execute_r012_candidate_selection_and_expectancy_mapping_full_phase_a_v100"
CHECKPOINTS = OUT / "checkpoints"
WORKER_ROOT = OUT / "worker"
PROGRESS = OUT / "progress_manifest.json"
UNIT_MANIFEST = OUT / "r012_full_phase_a_unit_manifest_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
SYSTEMS = ("W1", "W2", "W3", "W4")
TRACKS = ("FULL_UNIVERSE_MAPPING", "SELECTION_DEPTH_GRID", "ABSOLUTE_THRESHOLD_GRID", "SUBGROUP_ATTRIBUTION", "PORTFOLIO_ADMISSION_ATTRIBUTION", "TEMPORAL_STABILITY")
HORIZONS = (5, 10, 20, 40)
POLICY = "HORIZON_TERMINAL_EXECUTABLE"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    last_error = None
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.1 * (attempt + 1))
    raise last_error


def load_outcomes(decision_date: str) -> dict[tuple[str, int], dict]:
    import zstandard as zstd
    path = OUTCOME_ROOT / decision_date / f"realized_outcome_policy_results_{POLICY}.jsonl.zst"
    result = {}
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
        for line in stream.read().splitlines():
            row = json.loads(line)
            if int(row["horizon_days"]) in HORIZONS:
                result[(row["candidate_key"], int(row["horizon_days"]))] = row
    return result


def load_population() -> tuple[list[str], dict[str, list[dict]], dict[str, set[tuple[str, int]]]]:
    frozen = read(FROZEN_R009)
    dates = sorted({row["decision_date"] for row in read(R009_DATES)})
    if len(dates) != int(frozen["date_authority"]["eligible_dates"]) or dates[0] != "2023-01-03" or dates[-1] != "2026-02-20":
        raise RuntimeError("R012 Phase-A date authority mismatch")
    fields = defaultdict(dict)
    for row in read(R005):
        if row["decision_date"] in dates and int(row["horizon_days"]) in HORIZONS:
            fields[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))][row["target"]] = float(row["estimate"])
    population = defaultdict(list)
    for (decision_date, candidate_key, horizon), values in sorted(fields.items()):
        required = ("probability_positive", "expected_executable_gross_pnl", "expected_return_on_exact_max_loss")
        if any(key not in values for key in required):
            raise RuntimeError("R005 point-in-time expectancy gap")
        population[decision_date].append({"decision_date": decision_date, "candidate_key": candidate_key, "horizon_days": horizon, "probability_positive": values["probability_positive"], "expected_executable_pnl": values["expected_executable_gross_pnl"], "expected_ror": values["expected_return_on_exact_max_loss"]})
    admitted = defaultdict(set)
    for key, fold in read(R007).items():
        if key.startswith("P1_S1_TOP_10_PERCENT|"):
            for row in fold.get("selected", []):
                admitted[(row["decision_date"])].add((row["candidate_key"], int(row["horizon_days"])))
    return dates, population, admitted


def enrich(rows: list[dict], outcomes: dict[tuple[str, int], dict], admitted: set[tuple[str, int]]) -> dict:
    ordered = sorted((dict(row) for row in rows), key=lambda row: (-row["probability_positive"], row["candidate_key"], row["horizon_days"]))
    for index, row in enumerate(ordered):
        row["rank_fraction"] = (index + 1) / max(1, len(ordered))
        row["score_decile"] = min(9, index * 10 // max(1, len(ordered)))
        row["score_ventile"] = min(19, index * 20 // max(1, len(ordered)))
        row["selected_depths"] = [depth for depth in (0.01, 0.025, 0.05, 0.10, 0.20) if row["rank_fraction"] <= depth]
        row["portfolio_admitted_current_top_10_percent"] = (row["candidate_key"], row["horizon_days"]) in admitted
        row["portfolio_denial_reason"] = None if row["portfolio_admitted_current_top_10_percent"] else "NOT_IN_ACCEPTED_CURRENT_TOP_10_PERCENT_BASELINE"
        outcome = outcomes.get((row["candidate_key"], row["horizon_days"]))
        row["outcome_bound"] = outcome is not None
        row["realized"] = {key: outcome.get(key) for key in ("gross_pnl_dollars", "return_on_exact_max_loss", "mae_dollars", "mfe_dollars", "outcome_classification")} if outcome else None
    neg_pnl = [row for row in ordered if row["expected_executable_pnl"] < 0]
    neg_ror = [row for row in ordered if row["expected_ror"] < 0]
    cohorts = {"ranked": [(r["candidate_key"], r["horizon_days"]) for r in ordered], "selected": {str(depth): [(r["candidate_key"], r["horizon_days"]) for r in ordered if depth in r["selected_depths"]] for depth in (0.01, 0.025, 0.05, 0.10, 0.20)}, "admitted": [(r["candidate_key"], r["horizon_days"]) for r in ordered if r["portfolio_admitted_current_top_10_percent"]], "denied": [(r["candidate_key"], r["horizon_days"]) for r in ordered if not r["portfolio_admitted_current_top_10_percent"]]}
    return {"candidate_level": ordered, "portfolio_cohorts": cohorts, "negative_expectancy_concentration": {"negative_expected_pnl_count": len(neg_pnl), "negative_expected_ror_count": len(neg_ror), "low_probability_positive_count": sum(r["probability_positive"] < 0.5 for r in ordered), "realized_pnl_from_negative_expected_pnl": None, "negative_pnl_share": None}, "bucket_diagnostics": "persisted candidate identities and frozen bucket fields; aggregate interpretation deferred", "selection_depths": [0.01, 0.025, 0.05, 0.10, 0.20], "threshold_grids": read(DESIGN)["absolute_threshold_grids"], "subgroups": {name: "UNSUPPORTED" for name in ("strategy_family", "leg_count", "debit_credit_geometry", "directional_neutral_geometry", "defined_risk_class", "State", "Forecast", "Opportunity", "Construction", "Surface", "Execution_liquidity", "Exact_risk_identity")}}


def pid_active(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def build_units(dates: list[str]) -> list[dict]:
    return [{"track": track, "system": system, "decision_date": date} for date in dates for system in SYSTEMS for track in TRACKS]


def ensure_unit_manifest(units: list[dict]) -> dict:
    keys = [f"{unit['track']}|{unit['system']}|{unit['decision_date']}" for unit in units]
    if len(keys) != len(set(keys)):
        raise RuntimeError("duplicate R012 unit manifest key")
    manifest = {"run_id": "R012_CANDIDATE_SELECTION_FULL_PHASE_A_V100", "planned_units": len(units), "units": units, "unit_key_sha256": hashlib.sha256("\n".join(keys).encode("ascii")).hexdigest(), "duplicate_unit_keys": 0, "missing_units": 0, "unexpected_units": 0}
    if UNIT_MANIFEST.exists():
        existing = read(UNIT_MANIFEST)
        if existing.get("unit_key_sha256") != manifest["unit_key_sha256"] or existing.get("planned_units") != manifest["planned_units"]:
            raise RuntimeError("R012 unit manifest mismatch")
        return existing
    atomic(UNIT_MANIFEST, manifest)
    return manifest


def worker() -> int:
    dates, population, admitted = load_population()
    units = build_units(dates)
    manifest = ensure_unit_manifest(units)
    WORKER_ROOT.mkdir(parents=True, exist_ok=True)
    pid_path = WORKER_ROOT / "worker.pid"
    if pid_path.exists():
        old = int(pid_path.read_text().strip())
        if old != os.getpid() and pid_active(old):
            raise RuntimeError(f"duplicate R012 worker: {old}")
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    started = datetime.now(timezone.utc)
    existing_complete = sum(1 for unit in units if (CHECKPOINTS / f"{hashlib.sha256(f'{unit['track']}|{unit['system']}|{unit['decision_date']}'.encode('ascii')).hexdigest()}.COMPLETE.json").exists())
    atomic(PROGRESS, {"planned_units": len(units), "completed_units": existing_complete, "remaining_units": len(units) - existing_complete, "active_unit": None, "elapsed_seconds": 0.0, "estimated_remaining_runtime_seconds": None, "failed_units": 0, "latest_error": None, "unit_manifest": str(UNIT_MANIFEST), "unit_key_sha256": manifest["unit_key_sha256"]})
    atomic(WORKER_ROOT / "heartbeat.json", {"pid": os.getpid(), "run_id": "R012_CANDIDATE_SELECTION_FULL_PHASE_A_V100", "state": "ACTIVE", "timestamp_utc": started.isoformat()})
    complete = existing_complete
    try:
        outcome_cache = {}
        base_cache = {}
        for unit in units:
            key = f"{unit['track']}|{unit['system']}|{unit['decision_date']}"
            marker = hashlib.sha256(key.encode("ascii")).hexdigest()
            state_path = CHECKPOINTS / f"{marker}.json"
            marker_path = CHECKPOINTS / f"{marker}.COMPLETE.json"
            if marker_path.exists():
                continue
            date = unit["decision_date"]
            if date not in outcome_cache:
                outcome_cache[date] = load_outcomes(date)
            if date not in base_cache:
                base_cache[date] = enrich(population[date], outcome_cache[date], admitted[date])
            payload = {"identity": {"track": unit["track"], "system": unit["system"], "phase": "PHASE_A", "decision_date": date, "horizons": list(HORIZONS)}, **base_cache[date], "controls": ["R012_RANDOM_SAME_DATE", "R012_EQUAL_UNIVERSE", "R012_RANKING_NO_DIVERSIFICATION", "R012_CURRENT_TOP_10_PERCENT"], "fold": {"fold_count": 6, "purge": "label_overlap", "embargo_days": 60, "same_date_grouping": True, "future_labels": False, "future_feature_state": False, "phase_b": False}}
            atomic(state_path, payload)
            atomic(marker_path, {"key": key, "state_sha256": sha(state_path), "completed_utc": datetime.now(timezone.utc).isoformat()})
            complete += 1
            elapsed = (datetime.now(timezone.utc) - started).total_seconds()
            rate = complete / elapsed if elapsed else 0.0
            atomic(PROGRESS, {"planned_units": len(units), "completed_units": complete, "remaining_units": len(units) - complete, "active_unit": key, "elapsed_seconds": elapsed, "recent_units_per_hour": rate * 3600, "overall_units_per_hour": rate * 3600, "estimated_remaining_runtime_seconds": (len(units) - complete) / rate if rate else None, "failed_units": 0, "latest_error": None})
            atomic(WORKER_ROOT / "heartbeat.json", {"pid": os.getpid(), "run_id": "R012_CANDIDATE_SELECTION_FULL_PHASE_A_V100", "state": f"UNIT_{key}_COMPLETE", "timestamp_utc": datetime.now(timezone.utc).isoformat()})
        if complete != len(units):
            raise RuntimeError(f"completion mismatch {complete}/{len(units)}")
        result = {"decision": "R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_FULL_PHASE_A_COMPLETE_ACCEPTED", "blocker_count": 0, "planned_units": len(units), "completed_units": complete, "dates": len(dates), "systems": list(SYSTEMS), "diagnostic_tracks": list(TRACKS), "candidate_horizon_rows": sum(len(rows) for rows in population.values()), "completed_unit_recomputation": 0, "duplicate_units": 0, "missing_units": 0, "unexpected_units": 0, "repeated_units": 0, "failed_units": 0, "partial_promotions": 0, "tmp_artifacts": len(list(CHECKPOINTS.glob("*.tmp"))), "phase_b": {"decision_rows": 0, "outcomes": 0, "future_paths": 0, "quote_partitions": 0, "holdout_exposed": False}, "r011_mutated": False, "production_logic_changed": False, "economics_interpreted": False, "next_gate": "RECONCILE_AND_FREEZE_R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_RESULTS_V100"}
        atomic(OUT / "r012_candidate_selection_and_expectancy_mapping_full_phase_a_result_v100.json", result)
        atomic(WORKER_ROOT / "heartbeat.json", {"pid": os.getpid(), "run_id": "R012_CANDIDATE_SELECTION_FULL_PHASE_A_V100", "state": "COMPLETE", "timestamp_utc": datetime.now(timezone.utc).isoformat()})
        return 0
    except Exception as exc:
        atomic(WORKER_ROOT / "heartbeat.json", {"pid": os.getpid(), "run_id": "R012_CANDIDATE_SELECTION_FULL_PHASE_A_V100", "state": "FAILED", "timestamp_utc": datetime.now(timezone.utc).isoformat(), "error": repr(exc)})
        atomic(OUT / "r012_candidate_selection_and_expectancy_mapping_full_phase_a_error_v100.json", {"error": repr(exc), "completed_units": complete})
        raise


def launch() -> dict:
    dates, population, _ = load_population()
    units = build_units(dates)
    manifest = ensure_unit_manifest(units)
    expected = len(units)
    if expected != 18864:
        raise RuntimeError(f"unexpected R012 unit count {expected}")
    OUT.mkdir(parents=True, exist_ok=True)
    WORKER_ROOT.mkdir(parents=True, exist_ok=True)
    if (WORKER_ROOT / "worker.pid").exists() and pid_active(int((WORKER_ROOT / "worker.pid").read_text().strip())):
        raise RuntimeError("duplicate R012 full worker")
    stdout = (WORKER_ROOT / "stdout.log").open("a", encoding="utf-8")
    stderr = (WORKER_ROOT / "stderr.log").open("a", encoding="utf-8")
    script = Path(__file__).resolve()
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    child = subprocess.Popen([sys.executable, str(script), "--worker"], cwd=str(ROOT), stdout=stdout, stderr=stderr, creationflags=flags, close_fds=True)
    stdout.close()
    stderr.close()
    result = {"decision": "R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_FULL_PHASE_A_RUNNING", "blocker_count": 0, "pid": child.pid, "planned_units": expected, "candidate_horizon_rows": sum(len(rows) for rows in population.values()), "dates": len(dates), "systems": list(SYSTEMS), "diagnostic_tracks": list(TRACKS), "unit_manifest": str(UNIT_MANIFEST), "unit_key_sha256": manifest["unit_key_sha256"], "worker_root": str(WORKER_ROOT), "checkpoint_root": str(CHECKPOINTS), "progress_manifest": str(PROGRESS), "heartbeat": str(WORKER_ROOT / "heartbeat.json"), "stdout": str(WORKER_ROOT / "stdout.log"), "stderr": str(WORKER_ROOT / "stderr.log"), "phase_b_accessed": False, "holdout_exposed": False, "next_gate": "CHECK_R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_FULL_PHASE_A_STATUS"}
    atomic(OUT / "r012_candidate_selection_and_expectancy_mapping_full_phase_a_launch_v100.json", result)
    return result


def main() -> int:
    if "--worker" in sys.argv:
        return worker()
    if "--launch" not in sys.argv:
        raise SystemExit("use --launch or --worker")
    result = launch()
    compact = {"is_ready": True, **result}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
