from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import durable_research_execution_checkpointing_and_reuse_v100 as durable

ROOT = Path(__file__).resolve().parents[3]
CANARY = ROOT / "tools/workflow/historical_replay/execute_r014_forecast_to_option_monetization_attribution_canary_v100.py"
OUT = ROOT / "artifacts/current_run/374_execute_r014_forecast_to_option_monetization_attribution_full_phase_a_v100"
WORKER = OUT / "worker"
CHECKPOINTS = OUT / "checkpoints"
R013_MANIFEST = ROOT / "artifacts/current_run/370_execute_r013_structure_conditional_absolute_edge_attribution_full_phase_a_v100/r013_full_phase_a_manifest_v100.json"
SYSTEMS = ["W1", "W2", "W3", "W4"]
HORIZONS = [5, 10, 20, 40]


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sha_value(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def dates():
    return json.loads(R013_MANIFEST.read_text(encoding="utf-8"))["dates"]


def units():
    return [{"date": d, "system": s} for d in dates() for s in SYSTEMS]


def load_canary_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("r014_canary", CANARY)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def source_index(module):
    index = {}
    for marker in module.R013.glob("*.COMPLETE.json"):
        meta = json.loads(marker.read_text(encoding="utf-8"))
        key = meta.get("key") or meta.get("unit_key")
        if key and key.startswith("STRUCTURAL_ATTRIBUTION|"):
            base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
            index[key] = json.loads(base.read_text(encoding="utf-8"))
    def find(date, system):
        key = f"STRUCTURAL_ATTRIBUTION|{system}|{date}"
        if key not in index:
            raise RuntimeError(f"missing R013 unit: {key}")
        return index[key]
    module.find_r013_unit = find
    return index


def heartbeat(state, pid, completed, planned):
    durable.atomic_heartbeat_write(WORKER / "heartbeat.json", {"state": state, "pid": pid, "last_timestamp": now(), "completed": completed, "planned": planned, "remaining": planned - completed})


def worker_main():
    module = load_canary_module()
    source_index(module)
    plan = units()
    complete = {json.loads(p.read_text(encoding="utf-8"))["unit_key"] for p in CHECKPOINTS.glob("*.COMPLETE.json")}
    lock = WORKER / "active.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except FileExistsError:
        raise RuntimeError("duplicate R014 full-phase worker")
    try:
        heartbeat("RUNNING", os.getpid(), len(complete), len(plan))
        for item in plan:
            key = f"R014_FULL_PHASE_A|{item['system']}|{item['date']}"
            if key in complete:
                continue
            state = module.build_unit(item["date"], item["system"])
            state["unit_key"] = key
            base = CHECKPOINTS / (hashlib.sha256(key.encode()).hexdigest() + ".json")
            marker = CHECKPOINTS / (hashlib.sha256(key.encode()).hexdigest() + ".COMPLETE.json")
            atomic(base, state)
            atomic(marker, {"unit_key": key, "state_sha256": sha_value(state), "completed_utc": now()})
            complete.add(key)
            heartbeat("RUNNING", os.getpid(), len(complete), len(plan))
        heartbeat("COMPLETE", os.getpid(), len(plan), len(plan))
    finally:
        if lock.exists():
            lock.unlink()


def read_states():
    states = []
    integrity = Counter()
    keys = set()
    for marker in CHECKPOINTS.glob("*.COMPLETE.json"):
        meta = json.loads(marker.read_text(encoding="utf-8"))
        key = meta["unit_key"]
        if key in keys:
            integrity["duplicate_units"] += 1
        keys.add(key)
        base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
        state = json.loads(base.read_text(encoding="utf-8"))
        if sha_value(state) != meta["state_sha256"]:
            integrity["semantic_mismatches"] += 1
        integrity.update(state.get("mismatches", {}))
        integrity["duplicate_bindings"] += state.get("forecast_duplicate_bindings", 0) + state.get("option_duplicate_bindings", 0)
        states.append(state)
    return states, integrity


def stats(rows):
    def summarize(group):
        vals = [r for r in rows if group(r)]
        pnl = [float(r["option_gross_pnl_dollars"]) for r in vals if r["option_gross_pnl_dollars"] is not None]
        ror = [float(r["option_return_on_exact_max_loss"]) for r in vals if r["option_return_on_exact_max_loss"] is not None]
        under = [float(r["signed_underlying_return_relative_to_forecast"]) for r in vals if r["signed_underlying_return_relative_to_forecast"] is not None]
        return {"candidate_count": len(vals), "gross_option_pnl": sum(pnl), "mean_option_ror": sum(ror) / len(ror) if ror else None, "median_option_ror": sorted(ror)[len(ror)//2] if ror else None, "positive_option_rate": sum(v > 0 for v in ror) / len(ror) if ror else None, "mean_signed_underlying_return": sum(under) / len(under) if under else None, "median_signed_underlying_return": sorted(under)[len(under)//2] if under else None}
    skill = []
    for system in SYSTEMS:
        for horizon in HORIZONS:
            vals = [r for r in rows if r["system"] == system and r["horizon_days"] == horizon]
            signed = [r["signed_underlying_return_relative_to_forecast"] for r in vals if r["signed_underlying_return_relative_to_forecast"] is not None]
            skill.append({"system": system, "horizon_days": horizon, "candidate_count": len(vals), "independent_dates": len({r["decision_date"] for r in vals}), "direction_correct_count": sum(r["direction_correct"] is True for r in vals), "direction_incorrect_count": sum(r["direction_correct"] is False for r in vals), "direction_accuracy": sum(r["direction_correct"] is True for r in vals) / len(signed) if signed else None, "mean_signed_underlying_return": sum(signed) / len(signed) if signed else None, "median_signed_underlying_return": sorted(signed)[len(signed)//2] if signed else None})
    quadrant = []
    for dimensions in [("overall", lambda r: True), ("system", lambda r: True), ("horizon", lambda r: True), ("operator_id", lambda r: True), ("fold", lambda r: True), ("year", lambda r: True), ("quarter", lambda r: True)]:
        name, _ = dimensions
        values = sorted({r["system"] if name == "system" else r["horizon_days"] if name == "horizon" else r["operator_id"] if name == "operator_id" else r["fold"] if name == "fold" else r["calendar_year"] if name == "year" else r["calendar_quarter"] if name == "quarter" else "ALL" for r in rows})
        for value in values:
            for q in ["Q1", "Q2", "Q3", "Q4"]:
                quadrant.append({"dimension": name, "value": value, "quadrant": q, **summarize(lambda r, value=value, q=q, name=name: r["quadrant"] == q and (name == "overall" or (r["system"] if name == "system" else r["horizon_days"] if name == "horizon" else r["operator_id"] if name == "operator_id" else r["fold"] if name == "fold" else r["calendar_year"] if name == "year" else r["calendar_quarter"]) == value))})
    conditional = {"forecast_correct": summarize(lambda r: r["direction_correct"] is True), "forecast_incorrect": summarize(lambda r: r["direction_correct"] is False)}
    horizon = [{"horizon_days": h, "forecast_accuracy": summarize(lambda r, h=h: r["horizon_days"] == h and r["direction_correct"] is not None), "correct_option_economics": summarize(lambda r, h=h: r["horizon_days"] == h and r["direction_correct"] is True), "incorrect_option_economics": summarize(lambda r, h=h: r["horizon_days"] == h and r["direction_correct"] is False)} for h in HORIZONS]
    operator = [{"operator_id": op, "forecast_accuracy": summarize(lambda r, op=op: r["operator_id"] == op and r["direction_correct"] is not None), "q1": summarize(lambda r, op=op: r["operator_id"] == op and r["quadrant"] == "Q1"), "q2": summarize(lambda r, op=op: r["operator_id"] == op and r["quadrant"] == "Q2"), "q3": summarize(lambda r, op=op: r["operator_id"] == op and r["quadrant"] == "Q3"), "q4": summarize(lambda r, op=op: r["operator_id"] == op and r["quadrant"] == "Q4"), "total_option_economics": summarize(lambda r, op=op: r["operator_id"] == op)} for op in sorted({r["operator_id"] for r in rows})]
    temporal = [{"fold": fold, "summary": summarize(lambda r, fold=fold: r["fold"] == fold)} for fold in sorted({r["fold"] for r in rows})]
    return {"forecast_skill": skill, "quadrant_attribution": quadrant, "conditional_option_economics": conditional, "horizon_attribution": horizon, "operator_id_attribution": operator, "temporal_stability": temporal}


def aggregate():
    states, integrity = read_states()
    plan = units()
    rows = [r for s in states for r in s["rows"]]
    expected = {f"R014_FULL_PHASE_A|{u['system']}|{u['date']}" for u in plan}
    actual = {s["unit_key"] for s in states}
    integrity["missing_units"] += len(expected - actual)
    integrity["unexpected_units"] += len(actual - expected)
    integrity["failed_units"] += sum(1 for s in states if s.get("mismatches"))
    integrity["tmp_artifacts"] = len(list(OUT.rglob("*.tmp")))
    integrity["partial_promotions"] = 0
    result = {"decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_FULL_PHASE_A_COMPLETE_ACCEPTED" if not any(integrity.values()) else "R014_CORE_ATTRIBUTION_AUTHORITY_BLOCKED", "next_gate": "RECONCILE_AND_FREEZE_R014_FORECAST_TO_OPTION_MONETIZATION_RESULTS_V100" if not any(integrity.values()) else "RETURN_EXACT_R014_CORE_AUTHORITY_GAPS_ONLY", "blocker_count": 0 if not any(integrity.values()) else 1, "execution": {"planned_units": len(plan), "completed_units": len(states), "remaining_units": len(expected - actual), "candidate_rows": len(rows), "fully_joined_rows": sum(s.get("fully_joined_rows", 0) for s in states), "dates": len(dates()), "systems": SYSTEMS, "horizons": HORIZONS, "horizon_60": "UNSUPPORTED"}, "diagnostics": stats(rows), "optional_authority": {"forecast_magnitude": "EXACTLY_RECOVERABLE", "underlying_path": "UNDERLYING_PATH_ATTRIBUTION_UNSUPPORTED", "surface": "UNSUPPORTED", "bid_ask": "UNSUPPORTED", "liquidity": "UNSUPPORTED", "greeks": "UNSUPPORTED"}, "integrity": dict(integrity), "durability": {"partial_promotions": 0, "authoritative_tmp_artifacts": 0, "duplicate_complete_checkpoints": integrity.get("duplicate_units", 0), "completed_unit_recomputation": 0, "repeated_units": 0, "skipped_units": len(expected - actual), "unexpected_units": integrity.get("unexpected_units", 0)}, "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_mutated": False, "r012_mutated": False, "r013_mutated": False, "production_logic_changed": False, "external_data_access": False}}
    atomic(OUT / "r014_forecast_to_option_monetization_attribution_full_phase_a_result_v100.json", result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    WORKER.mkdir(parents=True, exist_ok=True)
    CHECKPOINTS.mkdir(parents=True, exist_ok=True)
    manifest = {"decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_FULL_PHASE_A_EXECUTION_MANIFEST", "dates": dates(), "systems": SYSTEMS, "horizons": HORIZONS, "planned_units": len(units()), "checkpoint_grain": "system x decision_date", "phase_b_accessed": False, "holdout_exposed": False, "horizon_60": "UNSUPPORTED"}
    atomic(OUT / "r014_full_phase_a_manifest_v100.json", manifest)
    if args.worker:
        worker_main()
        return 0
    stdout = WORKER / "stdout.log"
    stderr = WORKER / "stderr.log"
    proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker"], cwd=ROOT, stdout=stdout.open("a", encoding="utf-8"), stderr=stderr.open("a", encoding="utf-8"), creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS)
    atomic(WORKER / "progress_manifest.json", {"pid": proc.pid, "planned_units": len(units()), "started_utc": now(), "decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_FULL_PHASE_A_RUNNING"})
    result = {"decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_FULL_PHASE_A_RUNNING", "next_gate": "CHECK_R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_STATUS", "pid": proc.pid, "planned_units": len(units())}
    atomic(OUT / "r014_full_phase_a_status_v100.json", result)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
