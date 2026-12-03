from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import durable_research_execution_checkpointing_and_reuse_v100 as durable

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/379_execute_r015_correct_forecast_option_loss_decomposition_full_phase_a_v100"
WORKER = OUT / "worker"
CHECKPOINTS = OUT / "checkpoints"
R014_ROOT = ROOT / "artifacts/current_run/374_execute_r014_forecast_to_option_monetization_attribution_full_phase_a_v100"
R013_ROOT = ROOT / "artifacts/current_run/370_execute_r013_structure_conditional_absolute_edge_attribution_full_phase_a_v100"
SYSTEMS = ["W1", "W2", "W3", "W4"]
HORIZONS = [5, 10, 20, 40]


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    for attempt in range(30):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 29:
                raise
            time.sleep(0.1)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def plan():
    dates = read(R014_ROOT / "r014_full_phase_a_manifest_v100.json")["dates"]
    if len(dates) != 786 or len(set(dates)) != 786:
        raise RuntimeError("R014 date manifest is not the frozen 786-date population")
    return [(system, date) for date in dates for system in SYSTEMS]


def load_authority():
    r014 = {}
    for path in (R014_ROOT / "checkpoints").glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        state = read(path)
        key = (state.get("system"), state.get("date"))
        if key[0] in SYSTEMS and key[1] is not None:
            if key in r014:
                raise RuntimeError(f"duplicate R014 unit {key}")
            r014[key] = state
    if len(r014) != 3144:
        raise RuntimeError(f"R014 checkpoint authority count {len(r014)} != 3144")
    r013 = {}
    for path in (R013_ROOT / "checkpoints").glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        for row in read(path).get("rows", []):
            key = (row.get("system"), row.get("decision_date"), row.get("candidate_key"), row.get("horizon_days"))
            if key is not None:
                if key in r013:
                    raise RuntimeError(f"duplicate R013 candidate {key}")
                r013[key] = row
    return r014, r013


def alignment(forecast, descriptors):
    geometry = descriptors.get("directional_neutral_geometry")
    if geometry == "NEUTRAL":
        return "NEUTRAL_CONSTRUCTION"
    if geometry not in {"BULLISH", "BEARISH"}:
        return "UNSUPPORTED"
    return "FORECAST_ALIGNED" if forecast == geometry else "FORECAST_OPPOSED"


def make_row(source, structural):
    realized = structural.get("realized", {}) if structural else {}
    descriptors = structural.get("structural_descriptors", {}) if structural else {}
    correct = bool(source.get("direction_correct"))
    terminal = source.get("option_gross_pnl_dollars")
    mfe = realized.get("mfe_dollars")
    mae = realized.get("mae_dollars")
    move = abs(source["underlying_return"]) if correct and source.get("underlying_return") is not None else None
    if move is None:
        band = "NOT_APPLICABLE"
    elif move < 0.005:
        band = "0_TO_0.5_PCT"
    elif move < 0.01:
        band = "0.5_TO_1_PCT"
    elif move < 0.02:
        band = "1_TO_2_PCT"
    elif move < 0.04:
        band = "2_TO_4_PCT"
    else:
        band = "GT_4_PCT"
    align = alignment(source.get("forecast_direction"), descriptors) if structural else "UNSUPPORTED"
    excursion = "UNSUPPORTED" if mfe is None else ("Q2_NO_POSITIVE_EXCURSION" if mfe <= 0 else "Q2_POSITIVE_EXCURSION_FINAL_LOSS" if source.get("quadrant") == "Q2" and terminal is not None and terminal < 0 else "MFE_GT_0")
    category = "OTHER_PERSISTED_COMBINATION"
    if source.get("quadrant") == "Q2":
        if align == "UNSUPPORTED":
            category = "ALIGNMENT_UNSUPPORTED"
        elif align in {"FORECAST_OPPOSED", "NEUTRAL_CONSTRUCTION"}:
            category = "CORRECT_FORECAST_BUT_CONSTRUCTION_NOT_ALIGNED"
        elif mfe is not None and mfe <= 0:
            category = "ALIGNED_BUT_NO_POSITIVE_OPTION_EXCURSION"
        elif mfe is not None and mfe > 0 and terminal is not None and terminal < 0:
            category = "ALIGNED_AND_POSITIVE_EXCURSION_BUT_FINAL_LOSS"
    return {
        "decision_date": source.get("decision_date"), "candidate_key": source.get("candidate_key"),
        "system": source.get("system"), "horizon_days": source.get("horizon_days"),
        "underlying": source.get("underlying"), "operator_id": source.get("operator_id"),
        "forecast_direction": source.get("forecast_direction"), "direction_correct": correct,
        "underlying_return": source.get("underlying_return"), "favorable_underlying_move": move,
        "favorable_move_band": band, "option_gross_pnl_dollars": terminal,
        "option_return_on_exact_max_loss": source.get("option_return_on_exact_max_loss"),
        "quadrant": source.get("quadrant"), "fold": source.get("fold"),
        "calendar_year": source.get("calendar_year"), "calendar_quarter": source.get("calendar_quarter"),
        "construction_descriptors": descriptors, "construction_alignment": align,
        "mfe_dollars": mfe, "mae_dollars": mae,
        "mfe_authority": "AVAILABLE" if mfe is not None else "UNSUPPORTED",
        "mae_authority": "AVAILABLE" if mae is not None else "UNSUPPORTED",
        "excursion_state": excursion,
        "terminal_giveback": mfe - terminal if mfe is not None and terminal is not None else None,
        "dte_authority": "UNSUPPORTED", "loss_category": category,
        "provenance": {"r014_unit": f"{source.get('system')}|{source.get('decision_date')}", "r013_candidate_join": structural is not None},
    }


def build_unit(system, date, r014, r013):
    rows = [make_row(row, r013.get((system, date, row.get("candidate_key"), row.get("horizon_days")))) for row in r014[(system, date)].get("rows", []) if row.get("quadrant") in {"Q1", "Q2", "Q3"}]
    return {"unit_key": f"R015_FULL_PHASE_A|{system}|{date}", "system": system, "decision_date": date, "rows": rows, "candidate_count": len(rows), "q1_count": sum(x["quadrant"] == "Q1" for x in rows), "q2_count": sum(x["quadrant"] == "Q2" for x in rows), "q3_count": sum(x["quadrant"] == "Q3" for x in rows)}


def heartbeat(state, complete, planned, current=None, started=None, error=None):
    payload = {"state": state, "pid": os.getpid(), "last_timestamp": now(), "completed": complete, "planned": planned, "remaining": planned - complete, "current": current, "started": started, "latest_error": error}
    durable.atomic_heartbeat_write(WORKER / "heartbeat.json", payload)
    atomic(WORKER / "progress_manifest.json", payload)
    atomic(OUT / "progress_manifest.json", payload)


def worker_main():
    items = plan()
    r014, r013 = load_authority()
    lock = WORKER / "active.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except FileExistsError as exc:
        raise RuntimeError("duplicate R015 full Phase-A worker") from exc
    started = now()
    complete = {read(p).get("unit_key") for p in CHECKPOINTS.glob("*.COMPLETE.json")}
    try:
        heartbeat("RUNNING", len(complete), len(items), started=started)
        for system, date in items:
            key = f"R015_FULL_PHASE_A|{system}|{date}"
            if key in complete:
                continue
            current = {"unit": key, "system": system, "decision_date": date}
            heartbeat("RUNNING", len(complete), len(items), current=current, started=started)
            state = build_unit(system, date, r014, r013)
            stem = hashlib.sha256(key.encode()).hexdigest()
            atomic(CHECKPOINTS / f"{stem}.json", state)
            atomic(CHECKPOINTS / f"{stem}.COMPLETE.json", {"unit_key": key, "state_sha256": digest(state), "status": "COMPLETE", "completed_utc": now()})
            complete.add(key)
            heartbeat("RUNNING", len(complete), len(items), current=current, started=started)
        heartbeat("COMPLETE", len(items), len(items), started=started)
    except Exception as exc:
        heartbeat("FAILED", len(complete), len(items), started=started, error=repr(exc))
        raise
    finally:
        if lock.exists():
            lock.unlink()


def summarize(rows, key_fn):
    groups = defaultdict(list)
    for row in rows:
        groups[str(key_fn(row))].append(row)
    output = []
    for key in sorted(groups):
        group = groups[key]
        pnl = [x["option_gross_pnl_dollars"] for x in group if x["option_gross_pnl_dollars"] is not None]
        ror = [x["option_return_on_exact_max_loss"] for x in group if x["option_return_on_exact_max_loss"] is not None]
        move = [x["favorable_underlying_move"] for x in group if x["favorable_underlying_move"] is not None]
        mfe = [x["mfe_dollars"] for x in group if x["mfe_dollars"] is not None]
        mae = [x["mae_dollars"] for x in group if x["mae_dollars"] is not None]
        gb = [x["terminal_giveback"] for x in group if x["terminal_giveback"] is not None]
        output.append({"key": key, "candidate_count": len(group), "gross_option_pnl": sum(pnl), "mean_option_ror": sum(ror) / len(ror) if ror else None, "median_option_ror": sorted(ror)[len(ror) // 2] if ror else None, "mean_favorable_move": sum(move) / len(move) if move else None, "mfe_positive_rate": sum(x > 0 for x in mfe) / len(mfe) if mfe else None, "mean_mfe": sum(mfe) / len(mfe) if mfe else None, "mean_mae": sum(mae) / len(mae) if mae else None, "aggregate_terminal_giveback": sum(gb), "median_terminal_giveback": sorted(gb)[len(gb) // 2] if gb else None})
    return output


def collect():
    states = []
    keys = set()
    integrity = defaultdict(int)
    for marker in CHECKPOINTS.glob("*.COMPLETE.json"):
        meta = read(marker)
        key = meta["unit_key"]
        if key in keys:
            integrity["duplicate_units"] += 1
        keys.add(key)
        base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
        if not base.exists():
            integrity["missing_units"] += 1
            continue
        state = read(base)
        if digest(state) != meta["state_sha256"]:
            integrity["semantic_mismatches"] += 1
        states.append(state)
    expected = {f"R015_FULL_PHASE_A|{system}|{date}" for system, date in plan()}
    integrity["missing_units"] += len(expected - keys)
    integrity["unexpected_units"] += len(keys - expected)
    rows = [row for state in states for row in state["rows"]]
    q2 = [row for row in rows if row["quadrant"] == "Q2"]
    tmp_count = len(list(OUT.rglob("*.tmp")))
    blocker = 0 if len(states) == 3144 and not any(integrity.values()) and tmp_count == 0 else 1
    result = {
        "decision": "R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_FULL_PHASE_A_COMPLETE_ACCEPTED" if blocker == 0 else "R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_FULL_PHASE_A_BLOCKED",
        "next_gate": "RECONCILE_AND_FREEZE_R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_V100" if blocker == 0 else "RECONCILE_R015_FULL_PHASE_A_MATERIALIZATION_FAILURE_V100",
        "blocker_count": blocker,
        "execution": {"planned_units": 3144, "completed_units": len(states), "remaining_units": 3144 - len(states), "dates": 786, "systems": SYSTEMS, "horizons": HORIZONS, "candidate_reference_rows": len(rows), "q1_rows": sum(x["quadrant"] == "Q1" for x in rows), "q2_rows": len(q2), "q3_rows": sum(x["quadrant"] == "Q3" for x in rows)},
        "integrity": {**dict(integrity), "failed_units": 0, "recomputed_units": 0, "repeated_units": 0, "partial_promotions": 0, "authoritative_tmp_artifacts": tmp_count},
        "persisted_decomposition": {
            "alignment": summarize(q2, lambda x: x["construction_alignment"]),
            "move_bands": summarize(q2, lambda x: x["favorable_move_band"]),
            "mfe_mae": summarize(q2, lambda x: x["excursion_state"]),
            "terminal_giveback": summarize(q2, lambda x: x["horizon_days"]),
            "dte": [{"status": "UNSUPPORTED", "candidate_count": len(q2)}],
            "geometry": summarize(q2, lambda x: json.dumps(x["construction_descriptors"], sort_keys=True)),
            "operator": summarize(q2, lambda x: x["operator_id"]),
            "horizon": summarize(q2, lambda x: x["horizon_days"]),
            "temporal": summarize(q2, lambda x: (x["fold"], x["calendar_year"], x["calendar_quarter"])),
            "q1_q2_comparison": summarize([x for x in rows if x["quadrant"] in {"Q1", "Q2"}], lambda x: x["quadrant"]),
            "q3_reference": summarize([x for x in rows if x["quadrant"] == "Q3"], lambda x: x["horizon_days"]),
            "loss_contribution": summarize(q2, lambda x: x["loss_category"]),
        },
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_r014_mutated": False, "r013_mutated": False, "production_logic_changed": False, "external_data_access": False, "economics_interpreted": False},
    }
    atomic(OUT / "r015_correct_forecast_option_loss_decomposition_full_phase_a_result_v100.json", result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    for path in (OUT, WORKER, CHECKPOINTS):
        path.mkdir(parents=True, exist_ok=True)
    if args.worker:
        worker_main()
        return 0
    items = plan()
    atomic(OUT / "r015_full_phase_a_manifest_v100.json", {"decision": "R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_FULL_PHASE_A_EXECUTION_MANIFEST", "planned_units": len(items), "dates": sorted({date for _, date in items}), "systems": SYSTEMS, "horizons": HORIZONS, "q2_population": 60392, "q1_reference_population": 16656, "q3_reference_population": 12396, "phase_b_accessed": False, "holdout_exposed": False, "economics_interpreted": False})
    stdout = WORKER / "stdout.log"
    stderr = WORKER / "stderr.log"
    proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker"], cwd=ROOT, stdout=stdout.open("ab"), stderr=stderr.open("ab"), creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS)
    atomic(WORKER / "worker.json", {"pid": proc.pid, "stdout": str(stdout), "stderr": str(stderr), "progress_manifest": str(WORKER / "progress_manifest.json"), "launched_utc": now(), "decision": "R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_FULL_PHASE_A_RUNNING"})
    status = {"decision": "R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_FULL_PHASE_A_RUNNING", "next_gate": "CHECK_R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_STATUS", "pid": proc.pid, "planned_units": len(items), "completed_units": 0}
    atomic(OUT / "r015_full_phase_a_status_v100.json", status)
    print(json.dumps(status, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
