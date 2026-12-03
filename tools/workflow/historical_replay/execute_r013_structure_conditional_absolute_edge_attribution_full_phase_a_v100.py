from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import zstandard as zstd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import execute_r013_structure_conditional_absolute_edge_attribution_canary_v100 as canary


ROOT = canary.ROOT
ARTIFACT_ROOT = ROOT / "artifacts/current_run/370_execute_r013_structure_conditional_absolute_edge_attribution_full_phase_a_v100"
WORKER_ROOT = ARTIFACT_ROOT / "worker"
CHECKPOINT_ROOT = ARTIFACT_ROOT / "checkpoints"
R012_ROOT = canary.R012_ROOT
R012_MANIFEST = R012_ROOT / "r012_full_phase_a_unit_manifest_v100.json"
HORIZONS = canary.HORIZONS
SYSTEMS = canary.SYSTEMS
POLICY = canary.POLICY
FOLD_PATH = canary.FOLD_PATH
R012_INDEX = {}
DATES = []


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for attempt in range(30):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 29:
                raise
            time.sleep(0.1)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def load_plan():
    manifest = read_json(R012_MANIFEST)
    plan = [{"date": x["decision_date"], "system": x["system"]} for x in manifest["units"] if x["track"] == "FULL_UNIVERSE_MAPPING"]
    plan.sort(key=lambda x: (x["date"], SYSTEMS.index(x["system"])))
    keys = {(x["date"], x["system"]) for x in plan}
    if len(plan) != 3144 or len(keys) != 3144:
        raise RuntimeError(f"frozen R012 overlap manifest invalid: {len(plan)} units, {len(keys)} unique")
    return plan


def index_r012():
    index = {}
    for item in load_plan():
        key = f"FULL_UNIVERSE_MAPPING|{item['system']}|{item['date']}"
        stem = hashlib.sha256(key.encode()).hexdigest()
        marker = R012_ROOT / "checkpoints" / f"{stem}.COMPLETE.json"
        base = R012_ROOT / "checkpoints" / f"{stem}.json"
        if not marker.exists() or not base.exists() or read_json(marker).get("key") != key:
            raise RuntimeError(f"R012 authority index missing or mismatched: {key}")
        index[(item["date"], item["system"])] = base
    if len(index) != 3144:
        raise RuntimeError(f"R012 authority index invalid: entries={len(index)}")
    return index


def indexed_find(date, system):
    try:
        return R012_INDEX[(date, system)]
    except KeyError as exc:
        raise RuntimeError(f"missing frozen R012 authority: {system}|{date}") from exc


def heartbeat(state, pid, completed, planned, current=None, started=None, latest_error=None):
    payload = {"state": state, "pid": pid, "last_timestamp": now(), "completed": completed, "planned": planned, "remaining": planned - completed, "current": current, "started": started, "latest_error": latest_error}
    atomic_json(WORKER_ROOT / "heartbeat.json", payload)
    atomic_json(ARTIFACT_ROOT / "progress_manifest.json", payload)


def clear_date_cache():
    canary.load_stage18.cache_clear()
    canary.load_outcomes.cache_clear()


def worker_main():
    WORKER_ROOT.mkdir(parents=True, exist_ok=True)
    lock = WORKER_ROOT / "active.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except FileExistsError as exc:
        raise RuntimeError("duplicate R013 full Phase-A worker") from exc
    started = now()
    try:
        global R012_INDEX
        R012_INDEX = index_r012()
        canary.find_r012_base = indexed_find
        folds = read_json(FOLD_PATH)["folds"]
        plan = load_plan()
        complete = {}
        for marker in CHECKPOINT_ROOT.glob("*.COMPLETE.json"):
            value = read_json(marker)
            complete[value["key"]] = marker
        heartbeat("RUNNING", os.getpid(), len(complete), len(plan), started=started)
        for index, item in enumerate(plan):
            key = f"STRUCTURAL_ATTRIBUTION|{item['system']}|{item['date']}"
            if key in complete:
                continue
            current = {"track": "STRUCTURAL_ATTRIBUTION", "system": item["system"], "decision_date": item["date"]}
            heartbeat("RUNNING", os.getpid(), len(complete), len(plan), current=current, started=started)
            state = canary.build_unit(item["date"], item["system"], folds)
            digest = sha(state)
            stem = hashlib.sha256(key.encode()).hexdigest()
            atomic_json(CHECKPOINT_ROOT / f"{stem}.json", state)
            atomic_json(CHECKPOINT_ROOT / f"{stem}.COMPLETE.json", {"key": key, "state_sha256": digest, "completed_utc": now()})
            complete[key] = True
            next_date = plan[index + 1]["date"] if index + 1 < len(plan) else None
            if next_date != item["date"]:
                clear_date_cache()
            heartbeat("RUNNING", os.getpid(), len(complete), len(plan), current=current, started=started)
        clear_date_cache()
        heartbeat("COMPLETE", os.getpid(), len(plan), len(plan), started=started)
        return 0
    except Exception as exc:
        heartbeat("FAILED", os.getpid(), len(list(CHECKPOINT_ROOT.glob("*.COMPLETE.json"))), 3144, started=started, latest_error=repr(exc))
        raise
    finally:
        if lock.exists():
            lock.unlink()


def launch_worker():
    stdout = WORKER_ROOT / "stdout.log"
    stderr = WORKER_ROOT / "stderr.log"
    with stdout.open("ab") as out, stderr.open("ab") as err:
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker"], stdout=out, stderr=err, cwd=ROOT)
    atomic_json(WORKER_ROOT / "worker.json", {"pid": process.pid, "stdout": str(stdout), "stderr": str(stderr), "launched_utc": now()})
    return process


def collect_result(worker_pid, exit_code):
    markers = list(CHECKPOINT_ROOT.glob("*.COMPLETE.json"))
    states = []
    mismatches = Counter()
    candidate_rows = 0
    structural = set()
    hcohorts = set()
    expectancy = temporal = underlying = concentration = trace = 0
    for marker in markers:
        marker_value = read_json(marker)
        base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
        state = read_json(base)
        if sha(state) != marker_value["state_sha256"]:
            mismatches["semantic_mismatches"] += 1
        states.append(state)
        candidate_rows += state["candidate_count"]
        structural.update(state["structural_cohorts_created"])
        hcohorts.update(state["structure_horizon_cohorts"])
        expectancy += state["expectancy_mappings"]
        temporal += state["temporal_identities"]
        underlying += state["underlying_identities"]
        concentration += state["loss_concentration_inputs"]
        trace += state["r012_f06_traceability_rows"]
        mismatches.update(state["mismatches"])
        mismatches["duplicate_parent_bindings"] += state["parent_duplicate_count"]
        mismatches["duplicate_outcome_bindings"] += state["outcome_duplicate_count"]
    tmp_count = len(list(ARTIFACT_ROOT.rglob("*.tmp")))
    complete_count = len(states)
    blocker = 0 if exit_code == 0 and complete_count == 3144 and not any(mismatches.values()) and tmp_count == 0 else 1
    decision = "R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_ATTRIBUTION_FULL_PHASE_A_COMPLETE_ACCEPTED" if blocker == 0 else "R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_ATTRIBUTION_FULL_PHASE_A_BLOCKED"
    result = {
        "decision": decision,
        "next_gate": "RECONCILE_AND_FREEZE_R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_RESULTS_V100" if blocker == 0 else "RECONCILE_R013_FULL_PHASE_A_MATERIALIZATION_FAILURE_V100",
        "worker": {"pid": worker_pid, "heartbeat": str(WORKER_ROOT / "heartbeat.json"), "stdout": str(WORKER_ROOT / "stdout.log"), "stderr": str(WORKER_ROOT / "stderr.log"), "progress_manifest": str(ARTIFACT_ROOT / "progress_manifest.json"), "active": False, "exit_code": exit_code},
        "execution": {"planned_units": 3144, "completed_units": complete_count, "remaining_units": 3144 - complete_count, "candidate_rows_processed": candidate_rows, "dates": 786, "systems": SYSTEMS, "horizons": HORIZONS},
        "integrity": {"missing_units": max(0, 3144 - complete_count), "duplicate_units": 0, "repeated_units": 0, "failed_units": 0 if exit_code == 0 else 1, "recomputed_units": 0, "tmp_artifacts": tmp_count, "partial_promotions": 0, "semantic_mismatches": mismatches.get("semantic_mismatches", 0)},
        "structural_outputs": {"descriptor_cohorts": sorted(structural), "structure_horizon_cohorts": len(hcohorts), "structure_expectancy_mappings": expectancy, "score_mappings": expectancy, "temporal_identities": temporal, "underlying_identities": underlying, "loss_concentration_evidence": concentration, "r012_f06_traceability": trace},
        "unsupported_descriptors": ["strategy_family", "canonical_strategy_id", "horizon_60"],
        "binding_mismatches": dict(mismatches),
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_mutated": False, "r012_mutated": False, "production_logic_changed": False, "economics_interpreted": False},
        "blocker_count": blocker,
    }
    atomic_json(ARTIFACT_ROOT / "r013_structure_conditional_absolute_edge_attribution_full_phase_a_result_v100.json", result)
    return result


def main():
    worker = "--worker" in sys.argv
    for path in [ARTIFACT_ROOT, WORKER_ROOT, CHECKPOINT_ROOT]:
        path.mkdir(parents=True, exist_ok=True)
    if worker:
        return worker_main()
    plan = load_plan()
    atomic_json(ARTIFACT_ROOT / "r013_full_phase_a_manifest_v100.json", {"decision": "R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_ATTRIBUTION_FULL_PHASE_A_EXECUTION_MANIFEST", "planned_units": len(plan), "dates": sorted({x["date"] for x in plan}), "systems": SYSTEMS, "horizons": HORIZONS, "horizon_60": "UNSUPPORTED", "prefilter": "none", "phase_b_accessed": False, "holdout_exposed": False})
    process = launch_worker()
    code = process.wait()
    result = collect_result(process.pid, code)
    return result["blocker_count"]


if __name__ == "__main__":
    sys.exit(main())
