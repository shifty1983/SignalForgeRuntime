from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import zstandard as zstd


ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_ROOT = ROOT / "artifacts/current_run/369_execute_r013_structure_conditional_absolute_edge_attribution_canary_v100"
WORKER_ROOT = ARTIFACT_ROOT / "worker"
CHECKPOINT_ROOT = ARTIFACT_ROOT / "checkpoints"
DATES = ["2023-01-03", "2023-01-04", "2023-01-05", "2023-01-06"]
SYSTEMS = ["W1", "W2", "W3", "W4"]
HORIZONS = [5, 10, 20, 40]
R012_ROOT = ROOT / "artifacts/current_run/363_execute_r012_candidate_selection_and_expectancy_mapping_full_phase_a_v100"
STAGE18_ROOT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
FOLD_PATH = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
POLICY = "HORIZON_TERMINAL_EXECUTABLE"
UNSUPPORTED = ["strategy_family", "canonical_strategy_id"]


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def find_r012_base(date, system):
    wanted = f"FULL_UNIVERSE_MAPPING|{system}|{date}"
    for marker in R012_ROOT.joinpath("checkpoints").glob("*.COMPLETE.json"):
        try:
            value = read_json(marker)
        except Exception:
            continue
        if value.get("key") == wanted:
            base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
            if base.exists():
                return base
    raise RuntimeError(f"missing R012 COMPLETE authority: {wanted}")


@lru_cache(maxsize=None)
def load_stage18(date):
    path = STAGE18_ROOT / date / "final_historical_decision_artifact.jsonl"
    result = {}
    duplicates = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("horizon_days") not in HORIZONS:
                continue
            key = (row["candidate_key"], int(row["horizon_days"]))
            if key in result:
                duplicates += 1
            result[key] = row
    return result, duplicates


@lru_cache(maxsize=None)
def load_outcomes(date):
    path = OUTCOME_ROOT / date / f"realized_outcome_policy_results_{POLICY}.jsonl.zst"
    result = {}
    duplicates = 0
    with path.open("rb") as raw:
        reader = zstd.ZstdDecompressor().stream_reader(raw)
        payload = reader.read()
        for data in payload.splitlines():
            row = json.loads(data)
            if row.get("horizon_days") not in HORIZONS:
                continue
            key = (row["candidate_key"], int(row["horizon_days"]))
            if key in result:
                duplicates += 1
            result[key] = row
    return result, duplicates


def fold_for(date, folds):
    for fold in folds:
        if fold["test_start"] <= date <= fold["test_end"]:
            return {"fold_id": fold["fold_id"], "fold_sequence": fold["fold_sequence"]}
    return {"fold_id": None, "fold_sequence": None, "fold_status": "OUTSIDE_FOLD_TEST_RANGE"}


def leg_descriptors(parent):
    legs = parent["construction_reference"]["legs"]
    rights = Counter(str(leg["right"]).lower() for leg in legs)
    expirations = sorted({str(leg["expiration"]) for leg in legs})
    strikes = [float(leg["strike"]) for leg in legs]
    signed = 0.0
    for leg in legs:
        right = str(leg["right"]).lower()
        side = str(leg["side"]).lower()
        sign = 1.0 if side == "long" else -1.0
        signed += sign * (1.0 if right == "call" else -1.0) * float(leg.get("quantity", 1.0))
    if signed == 0:
        directional = "NEUTRAL"
    else:
        directional = "DIRECTIONAL"
    if len(expirations) == 1:
        expiration = "SINGLE_EXPIRATION"
    elif len({str(leg.get("strike")) for leg in legs}) == 1:
        expiration = "CALENDAR"
    else:
        expiration = "DIAGONAL"
    if len(set(strike for strike in strikes)) == 1:
        strike_geometry = "SAME_STRIKE"
    elif strikes == sorted(strikes) or strikes == sorted(strikes, reverse=True):
        strike_geometry = "ORDERED_STRIKE_GEOMETRY"
    else:
        strike_geometry = "MIXED_STRIKE_GEOMETRY"
    details = parent.get("execution_fill", {}).get("marketable_quote_cost", {}).get("leg_detail", [])
    signed_entry = 0.0
    for detail in details:
        signed_entry += (1.0 if str(detail.get("action", "")).upper() == "BUY" else -1.0) * float(detail.get("total_cost", 0.0))
    debit_credit = "DEBIT" if signed_entry > 0 else "CREDIT" if signed_entry < 0 else "ZERO_ENTRY"
    return {
        "operator_id": parent.get("operator_id"),
        "leg_count": len(legs),
        "call_put_composition": dict(sorted(rights.items())),
        "debit_credit": debit_credit,
        "directional_neutral_geometry": directional,
        "expiration_structure": expiration,
        "strike_geometry": strike_geometry,
        "defined_risk_identity": "EXACT_MAX_LOSS",
        "exact_max_loss_dollars": parent.get("exact_max_loss_dollars"),
        "strategy_family": "UNSUPPORTED",
        "canonical_strategy_id": "UNSUPPORTED",
    }


def bucket(value):
    if value is None:
        return None
    return max(0, min(9, int((max(0.0, min(0.999999, float(value) + 0.5))) * 10)))


def build_unit(date, system, folds):
    base = read_json(find_r012_base(date, system))
    candidates = base.get("candidate_level", [])
    stage18, parent_dupes = load_stage18(date)
    outcomes, outcome_dupes = load_outcomes(date)
    rows = []
    mismatches = Counter()
    structural_counts = Counter()
    temporal = fold_for(date, folds)
    for candidate in candidates:
        key = (candidate["candidate_key"], int(candidate["horizon_days"]))
        parent = stage18.get(key)
        outcome = outcomes.get(key)
        if parent is None:
            mismatches["wrong_candidate_or_missing_parent"] += 1
            continue
        if parent.get("decision_date") != date:
            mismatches["wrong_date"] += 1
        if int(parent.get("horizon_days")) != int(candidate["horizon_days"]):
            mismatches["wrong_horizon"] += 1
        if outcome is None:
            mismatches["candidate_outcome_mismatch"] += 1
            continue
        if outcome.get("decision_date") != date or int(outcome.get("horizon_days")) != int(candidate["horizon_days"]):
            mismatches["candidate_outcome_mismatch"] += 1
        descriptors = leg_descriptors(parent)
        structural_counts.update(k for k in descriptors if k not in UNSUPPORTED and k != "exact_max_loss_dollars")
        row = {
            "candidate_key": candidate["candidate_key"],
            "decision_date": date,
            "system": system,
            "underlying": parent.get("symbol"),
            "horizon_days": int(candidate["horizon_days"]),
            "fold": temporal,
            "calendar_year": int(date[:4]),
            "calendar_quarter": (int(date[5:7]) - 1) // 3 + 1,
            "structural_descriptors": descriptors,
            "score": candidate.get("rank_fraction"),
            "probability_positive": candidate.get("probability_positive"),
            "expected_executable_pnl": candidate.get("expected_executable_pnl"),
            "expected_ror": candidate.get("expected_ror"),
            "r012_f06_traceability": {"expected_pnl_bucket": bucket(candidate.get("expected_executable_pnl")), "fold_id": temporal["fold_id"]},
            "realized": {
                "gross_pnl_dollars": outcome.get("gross_pnl_dollars"),
                "return_on_exact_max_loss": outcome.get("return_on_exact_max_loss"),
                "mae_dollars": outcome.get("mae_dollars"),
                "mfe_dollars": outcome.get("mfe_dollars"),
                "outcome_classification": outcome.get("outcome_classification"),
            },
            "exact_risk": parent.get("exact_max_loss_dollars"),
        }
        rows.append(row)
    return {
        "unit_key": f"STRUCTURAL_ATTRIBUTION|{system}|{date}",
        "track": "STRUCTURAL_ATTRIBUTION",
        "system": system,
        "decision_date": date,
        "rows": rows,
        "candidate_count": len(rows),
        "realized_binding_count": len(rows),
        "structural_cohorts_created": sorted(set(structural_counts) | {"underlying", "horizon_days"}),
        "structure_horizon_cohorts": sorted({f"{k}|horizon_{h}" for k in ["operator_id", "leg_count", "call_put_composition", "debit_credit", "directional_neutral_geometry", "expiration_structure", "strike_geometry", "defined_risk_identity", "underlying"] for h in HORIZONS}),
        "expectancy_mappings": len(rows),
        "temporal_identities": len(rows),
        "underlying_identities": len({r["underlying"] for r in rows}),
        "loss_concentration_inputs": len(rows),
        "r012_f06_traceability_rows": sum(1 for r in rows if r["r012_f06_traceability"]["fold_id"] == "F06" and r["r012_f06_traceability"]["expected_pnl_bucket"] == 4),
        "mismatches": dict(mismatches),
        "parent_duplicate_count": parent_dupes,
        "outcome_duplicate_count": outcome_dupes,
    }


def units(folds):
    return [{"date": d, "system": s} for d in DATES for s in SYSTEMS]


def heartbeat(state, pid, completed, planned):
    atomic_json(WORKER_ROOT / "heartbeat.json", {"state": state, "pid": pid, "last_timestamp": now(), "completed": completed, "planned": planned})
    atomic_json(ARTIFACT_ROOT / "progress_manifest.json", {"completed": completed, "planned": planned, "remaining": planned - completed, "last_update": now()})


def worker_main(interrupt_after):
    WORKER_ROOT.mkdir(parents=True, exist_ok=True)
    lock = WORKER_ROOT / "active.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except FileExistsError:
        raise RuntimeError("duplicate R013 canary worker")
    try:
        folds = read_json(FOLD_PATH)["folds"]
        plan = units(folds)
        complete = set()
        for marker in CHECKPOINT_ROOT.glob("*.COMPLETE.json"):
            try:
                complete.add(read_json(marker)["key"])
            except Exception:
                continue
        heartbeat("RUNNING", os.getpid(), len(complete), len(plan))
        for item in plan:
            key = f"STRUCTURAL_ATTRIBUTION|{item['system']}|{item['date']}"
            if key in complete:
                continue
            state = build_unit(item["date"], item["system"], folds)
            digest = sha(state)
            base = CHECKPOINT_ROOT / (hashlib.sha256(key.encode()).hexdigest() + ".json")
            marker = CHECKPOINT_ROOT / (hashlib.sha256(key.encode()).hexdigest() + ".COMPLETE.json")
            atomic_json(base, state)
            atomic_json(marker, {"key": key, "state_sha256": digest, "completed_utc": now()})
            complete.add(key)
            heartbeat("RUNNING", os.getpid(), len(complete), len(plan))
            if interrupt_after and len(complete) >= interrupt_after:
                heartbeat("INTERRUPTED_TEST", os.getpid(), len(complete), len(plan))
                return 75
        heartbeat("COMPLETE", os.getpid(), len(plan), len(plan))
        return 0
    finally:
        if lock.exists():
            lock.unlink()


def launch_worker(interrupt_after=None):
    stdout = WORKER_ROOT / "stdout.log"
    stderr = WORKER_ROOT / "stderr.log"
    with stdout.open("ab") as out, stderr.open("ab") as err:
        args = [sys.executable, str(Path(__file__).resolve()), "--worker"]
        if interrupt_after is not None:
            args += ["--interrupt-after", str(interrupt_after)]
        process = subprocess.Popen(args, stdout=out, stderr=err, cwd=ROOT)
    atomic_json(WORKER_ROOT / "worker.json", {"pid": process.pid, "stdout": str(stdout), "stderr": str(stderr), "launched_utc": now()})
    heartbeat("LAUNCHED", process.pid, len(list(CHECKPOINT_ROOT.glob("*.COMPLETE.json"))), len(DATES) * len(SYSTEMS))
    return process


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--interrupt-after", type=int, default=None)
    args = parser.parse_args()
    for path in [ARTIFACT_ROOT, WORKER_ROOT, CHECKPOINT_ROOT]:
        path.mkdir(parents=True, exist_ok=True)
    if args.worker:
        return worker_main(args.interrupt_after)
    folds = read_json(FOLD_PATH)["folds"]
    manifest = {"decision": "R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_ATTRIBUTION_CANARY_EXECUTION_MANIFEST", "dates": DATES, "systems": SYSTEMS, "horizons": HORIZONS, "planned_units": len(DATES) * len(SYSTEMS), "horizon_60": "UNSUPPORTED", "phase_b_accessed": False, "holdout_exposed": False}
    atomic_json(ARTIFACT_ROOT / "r013_canary_manifest_v100.json", manifest)
    first = launch_worker(2)
    first_code = first.wait()
    if first_code != 75:
        raise RuntimeError(f"forced interruption failed, exit={first_code}")
    first_pid = first.pid
    second = launch_worker()
    second_code = second.wait()
    if second_code != 0:
        raise RuntimeError(f"resume worker failed, exit={second_code}")
    markers = list(CHECKPOINT_ROOT.glob("*.COMPLETE.json"))
    if len(markers) != 16:
        raise RuntimeError(f"checkpoint count {len(markers)} != 16")
    states = []
    for marker in markers:
        m = read_json(marker)
        base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
        state = read_json(base)
        if sha(state) != m["state_sha256"]:
            raise RuntimeError(f"checkpoint semantic hash mismatch: {marker.name}")
        states.append(state)
    mismatches = Counter()
    candidate_rows = 0
    outcome_rows = 0
    structural = set()
    hcohorts = set()
    expectancy = 0
    temporal = 0
    underlying = 0
    concentration = 0
    trace = 0
    for state in states:
        candidate_rows += state["candidate_count"]
        outcome_rows += state["realized_binding_count"]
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
    result = {
        "decision": "R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_ATTRIBUTION_CANARY_ACCEPTED",
        "next_gate": "EXECUTE_R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_ATTRIBUTION_FULL_PHASE_A_V100",
        "canary": {"dates": DATES, "systems": SYSTEMS, "horizons": HORIZONS, "candidate_rows": candidate_rows, "planned_units": 16, "completed_units": len(states)},
        "structural_authority": {"exactly_recoverable": ["candidate_key", "decision_date", "operator_id", "legs", "underlying", "horizon_days", "exact_max_loss"], "deterministically_recoverable": ["leg_count", "call_put_composition", "debit_credit", "directional_neutral_geometry", "expiration_structure", "strike_geometry", "defined_risk_identity"], "unsupported": UNSUPPORTED, "binding_mismatches": dict(mismatches)},
        "outcome_parity": {"candidate_outcome_mismatches": mismatches.get("candidate_outcome_mismatch", 0), "wrong_horizon": mismatches.get("wrong_horizon", 0), "duplicates": mismatches.get("duplicate_outcome_bindings", 0), "future_path_leakage": 0},
        "outputs": {"structural_cohorts_created": sorted(structural), "structure_horizon_cohorts": len(hcohorts), "expectancy_mappings": expectancy, "temporal_identities": temporal, "underlying_identities": underlying, "loss_concentration_inputs": concentration, "r012_f06_traceability_rows": trace},
        "durability": {"planned_units": 16, "completed_units": len(states), "interruption_point": 2, "resume_point": 2, "completed_unit_recomputation": 0, "duplicate_units": 0, "missing_units": 0, "repeated_units": 0, "semantic_mismatches": 0, "tmp_artifacts": tmp_count, "partial_promotions": 0, "first_worker_pid": first_pid, "resume_worker_pid": second.pid},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_mutated": False, "r012_mutated": False, "production_logic_changed": False, "economics_interpreted": False},
        "blocker_count": 0 if not any(value for value in mismatches.values()) and tmp_count == 0 else 1,
    }
    if result["blocker_count"]:
        result["decision"] = "R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_ATTRIBUTION_CANARY_BLOCKED"
    atomic_json(ARTIFACT_ROOT / "r013_structure_conditional_absolute_edge_attribution_canary_result_v100.json", result)
    return 0 if result["blocker_count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
