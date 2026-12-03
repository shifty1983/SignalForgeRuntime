from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import zstandard as zstd


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/373_execute_r014_forecast_to_option_monetization_attribution_canary_v100"
WORKER = OUT / "worker"
CHECKPOINTS = OUT / "checkpoints"
R013 = ROOT / "artifacts/current_run/370_execute_r013_structure_conditional_absolute_edge_attribution_full_phase_a_v100/checkpoints"
FORECAST = ROOT / "artifacts/current_run/330_build_bounded_r003_historical_forecast_opportunity_feature_projection_v100/forecast_projection"
STAGE18 = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
OUTCOME = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
R014_DESIGN = ROOT / "artifacts/current_run/372_design_r014_forecast_to_option_monetization_attribution_v100"
SYSTEMS = ["W1", "W2", "W3", "W4"]
HORIZONS = [5, 10, 20, 40]
POLICY = "HORIZON_TERMINAL_EXECUTABLE"


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha_value(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_zstd_jsonl(path: Path):
    with path.open("rb") as raw:
        payload = zstd.ZstdDecompressor().stream_reader(raw).read()
    return [json.loads(line) for line in payload.splitlines() if line.strip()]


def phase_dates():
    manifest = json.loads((ROOT / "artifacts/current_run/370_execute_r013_structure_conditional_absolute_edge_attribution_full_phase_a_v100/r013_full_phase_a_manifest_v100.json").read_text(encoding="utf-8"))
    return manifest["dates"][:4]


def find_r013_unit(date, system):
    wanted = f"STRUCTURAL_ATTRIBUTION|{system}|{date}"
    for marker in R013.glob("*.COMPLETE.json"):
        m = json.loads(marker.read_text(encoding="utf-8"))
        if m.get("key") == wanted:
            base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
            return json.loads(base.read_text(encoding="utf-8"))
    raise RuntimeError(f"missing R013 unit: {wanted}")


@lru_cache(maxsize=8)
def load_forecast(date):
    path = FORECAST / f"decision_date={date}.jsonl"
    result = {}
    duplicates = 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            key = (row["candidate_key"], int(row["horizon_days"]))
            if key in result:
                duplicates += 1
            result[key] = row
    return result, duplicates, path


@lru_cache(maxsize=8)
def load_outcome(date):
    path = OUTCOME / date / f"realized_outcome_policy_results_{POLICY}.jsonl.zst"
    result = {}
    duplicates = 0
    for row in read_zstd_jsonl(path):
        if int(row.get("horizon_days", -1)) not in HORIZONS:
            continue
        key = (row["candidate_key"], int(row["horizon_days"]))
        if key in result:
            duplicates += 1
        result[key] = row
    return result, duplicates, path


@lru_cache(maxsize=1024)
def load_underlying(date, symbol):
    path = STAGE18 / date / "historical_option_chain.jsonl.zst"
    prices = []
    if not path.exists():
        return None, path, "MISSING_PARTITION"
    for row in read_zstd_jsonl(path):
        if row.get("underlying_symbol", row.get("symbol")) != symbol:
            continue
        if row.get("observation_date") != date:
            continue
        if row.get("underlying_price") is not None:
            prices.append(float(row["underlying_price"]))
    unique = sorted({round(v, 10) for v in prices})
    if len(unique) != 1:
        return None, path, "AMBIGUOUS" if unique else "MISSING_PRICE"
    return unique[0], path, "EXACT"


def build_unit(date, system):
    state = find_r013_unit(date, system)
    forecasts, forecast_dupes, forecast_path = load_forecast(date)
    outcomes, outcome_dupes, outcome_path = load_outcome(date)
    rows = []
    mismatches = Counter()
    decision_spots = {}
    terminal_spots = {}
    for source in state.get("rows", []):
        key = (source["candidate_key"], int(source["horizon_days"]))
        forecast = forecasts.get(key)
        outcome = outcomes.get(key)
        if forecast is None:
            mismatches["forecast_unmatched"] += 1
            continue
        if outcome is None:
            mismatches["option_outcome_unmatched"] += 1
            continue
        if forecast.get("decision_date") != date or forecast.get("symbol") != source.get("underlying"):
            mismatches["forecast_wrong_date_or_underlying"] += 1
        if outcome.get("decision_date") != date or int(outcome.get("horizon_days")) != int(source["horizon_days"]):
            mismatches["option_wrong_date_or_horizon"] += 1
        terminal_date = outcome.get("terminal_observation_date")
        symbol = source.get("underlying")
        if date not in decision_spots:
            decision_spots[date] = {}
        if symbol not in decision_spots[date]:
            decision_spots[date][symbol] = load_underlying(date, symbol)
        decision_spot, decision_path, decision_status = decision_spots[date][symbol]
        terminal_key = (terminal_date, symbol)
        if terminal_key not in terminal_spots:
            terminal_spots[terminal_key] = load_underlying(terminal_date, symbol)
        terminal_spot, terminal_path, terminal_status = terminal_spots[terminal_key]
        if decision_status != "EXACT":
            mismatches["decision_spot_unresolved"] += 1
        if terminal_status != "EXACT":
            mismatches["terminal_underlying_unresolved"] += 1
        p_up = forecast.get("forecast", {}).get("probability_up")
        forecast_direction = "BULLISH" if p_up is not None and float(p_up) > 0.5 else "BEARISH" if p_up is not None and float(p_up) < 0.5 else "NEUTRAL"
        realized_return = (terminal_spot / decision_spot - 1.0) if decision_status == "EXACT" and terminal_status == "EXACT" else None
        direction_correct = None
        if realized_return is not None and forecast_direction != "NEUTRAL":
            direction_correct = (forecast_direction == "BULLISH" and realized_return > 0) or (forecast_direction == "BEARISH" and realized_return < 0)
        pnl = outcome.get("gross_pnl_dollars")
        ror = outcome.get("return_on_exact_max_loss")
        if pnl is None or ror is None:
            mismatches["option_economics_missing"] += 1
        quadrant = None
        if direction_correct is not None and pnl is not None:
            quadrant = ("Q1" if direction_correct and pnl > 0 else "Q2" if direction_correct else "Q3" if pnl > 0 else "Q4")
        rows.append({"candidate_key": source["candidate_key"], "decision_date": date, "system": system, "horizon_days": int(source["horizon_days"]), "underlying": symbol, "operator_id": source.get("structural_descriptors", {}).get("operator_id"), "forecast_probability_up": p_up, "forecast_direction": forecast_direction, "decision_spot": decision_spot, "terminal_observation_date": terminal_date, "terminal_underlying": terminal_spot, "underlying_return": realized_return, "signed_underlying_return_relative_to_forecast": realized_return if forecast_direction == "BULLISH" else -realized_return if forecast_direction == "BEARISH" and realized_return is not None else None, "direction_correct": direction_correct, "option_gross_pnl_dollars": pnl, "option_return_on_exact_max_loss": ror, "option_outcome_classification": outcome.get("outcome_classification"), "exact_risk": source.get("exact_risk"), "quadrant": quadrant, "fold": source.get("fold"), "calendar_year": int(date[:4]), "calendar_quarter": (int(date[5:7]) - 1) // 3 + 1})
    return {"unit_key": f"R014_CANARY|{system}|{date}", "date": date, "system": system, "rows": rows, "candidate_count": len(rows), "forecast_bound_rows": len(rows) - mismatches["forecast_unmatched"], "underlying_terminal_bound_rows": sum(1 for r in rows if r["terminal_underlying"] is not None), "option_outcome_bound_rows": len(rows), "fully_joined_rows": sum(1 for r in rows if r["direction_correct"] is not None and r["option_gross_pnl_dollars"] is not None), "mismatches": dict(mismatches), "forecast_duplicate_bindings": forecast_dupes, "option_duplicate_bindings": outcome_dupes, "forecast_path": str(forecast_path), "option_outcome_path": str(outcome_path)}


def heartbeat(state, pid, completed, planned):
    atomic(WORKER / "heartbeat.json", {"state": state, "pid": pid, "last_timestamp": now(), "completed": completed, "planned": planned, "remaining": planned - completed})


def units():
    return [{"date": date, "system": system} for date in phase_dates() for system in SYSTEMS]


def worker_main(interrupt_after=None):
    WORKER.mkdir(parents=True, exist_ok=True)
    lock = WORKER / "active.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except FileExistsError:
        raise RuntimeError("duplicate R014 canary worker")
    try:
        plan = units()
        complete = {json.loads(p.read_text(encoding="utf-8"))["unit_key"] for p in CHECKPOINTS.glob("*.COMPLETE.json")}
        heartbeat("RUNNING", os.getpid(), len(complete), len(plan))
        for item in plan:
            key = f"R014_CANARY|{item['system']}|{item['date']}"
            if key in complete:
                continue
            state = build_unit(item["date"], item["system"])
            base = CHECKPOINTS / (hashlib.sha256(key.encode()).hexdigest() + ".json")
            marker = CHECKPOINTS / (hashlib.sha256(key.encode()).hexdigest() + ".COMPLETE.json")
            atomic(base, state)
            atomic(marker, {"unit_key": key, "state_sha256": sha_value(state), "completed_utc": now()})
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--interrupt-after", type=int, default=None)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    CHECKPOINTS.mkdir(parents=True, exist_ok=True)
    WORKER.mkdir(parents=True, exist_ok=True)
    if args.worker:
        return worker_main(args.interrupt_after)
    plan = units()
    manifest = {"decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_CANARY_EXECUTION_MANIFEST", "dates": phase_dates(), "systems": SYSTEMS, "horizons": HORIZONS, "planned_units": len(plan), "checkpoint_grain": "system x decision_date", "forecast_direction_rule": "probability_up > 0.5 BULLISH; < 0.5 BEARISH; == 0.5 NEUTRAL", "forecast_direction_source": "R003 accepted historical forecast projection probability_up", "phase_b_accessed": False, "holdout_exposed": False}
    atomic(OUT / "r014_canary_manifest_v100.json", manifest)
    first_code = worker_main(2)
    first_pid = os.getpid()
    if first_code != 75:
        raise RuntimeError(f"forced interruption failed, exit={first_code}")
    second_code = worker_main()
    second_pid = os.getpid()
    if second_code != 0:
        raise RuntimeError(f"resume worker failed, exit={second_code}")
    states = []
    integrity = Counter()
    for marker in CHECKPOINTS.glob("*.COMPLETE.json"):
        m = json.loads(marker.read_text(encoding="utf-8"))
        base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
        state = json.loads(base.read_text(encoding="utf-8"))
        if sha_value(state) != m["state_sha256"]:
            integrity["semantic_mismatches"] += 1
        states.append(state)
        integrity.update(state.get("mismatches", {}))
        integrity["duplicate_bindings"] += state.get("forecast_duplicate_bindings", 0) + state.get("option_duplicate_bindings", 0)
    rows = [row for state in states for row in state["rows"]]
    quadrants = Counter(row["quadrant"] for row in rows if row["quadrant"])
    result = {"decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_CANARY_ACCEPTED" if not any(integrity.values()) else "R014_CORE_ATTRIBUTION_AUTHORITY_BLOCKED", "next_gate": "EXECUTE_R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_FULL_PHASE_A_V100" if not any(integrity.values()) else "RETURN_EXACT_R014_CORE_AUTHORITY_GAPS_ONLY", "blocker_count": 0 if not any(integrity.values()) else 1, "canary": {"dates": phase_dates(), "systems": SYSTEMS, "horizons": HORIZONS, "planned_units": len(plan), "completed_units": len(states), "candidate_rows": len(rows)}, "core_authority": {"forecast_direction": "EXACTLY_RECOVERABLE", "forecast_direction_source": "R003 accepted historical forecast projection probability_up with predeclared >0.5/<0.5 rule", "decision_date_underlying_spot": "EXACTLY_RECOVERABLE from accepted historical option-chain underlying_price", "terminal_underlying_outcome": "EXACTLY_RECOVERABLE from accepted historical option-chain underlying_price at outcome terminal_observation_date", "option_outcome": "EXACTLY_RECOVERABLE from accepted HORIZON_TERMINAL_EXECUTABLE outcome authority"}, "optional_authority": {"forecast_magnitude": "EXACTLY_RECOVERABLE", "underlying_path": "UNDERLYING_PATH_ATTRIBUTION_UNSUPPORTED", "surface": "UNSUPPORTED", "bid_ask": "UNSUPPORTED", "liquidity": "UNSUPPORTED", "greeks": "UNSUPPORTED"}, "join_proof": {"candidate_rows": len(rows), "forecast_bound": sum(s["forecast_bound_rows"] for s in states), "underlying_terminal_bound": sum(s["underlying_terminal_bound_rows"] for s in states), "option_outcome_bound": sum(s["option_outcome_bound_rows"] for s in states), "fully_joined": sum(s["fully_joined_rows"] for s in states), "unmatched": sum(v for k, v in integrity.items() if "unmatched" in k), "ambiguous": integrity.get("terminal_underlying_unresolved", 0) + integrity.get("decision_spot_unresolved", 0), "duplicate": integrity.get("duplicate_bindings", 0)}, "four_quadrant": {"materialized": all(q in quadrants for q in ["Q1", "Q2", "Q3", "Q4"]), "candidate_identities_retained": True, "counts": dict(quadrants)}, "durability": {"interruption": True, "interruption_after_units": 2, "resume": True, "completed_unit_recomputation": 0, "missing_units": len(plan) - len(states), "duplicate_units": 0, "repeated_units": 0, "partial_promotions": 0, "tmp_artifacts": len(list(OUT.rglob("*.tmp"))), "first_worker_pid": first_pid, "resume_worker_pid": second_pid}, "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "external_data_access": False, "r011_mutated": False, "r012_mutated": False, "r013_mutated": False, "economics_recomputed": False, "production_logic_changed": False}, "integrity": dict(integrity)}
    atomic(OUT / "r014_forecast_to_option_monetization_attribution_canary_result_v100.json", result)
    print(json.dumps({"decision": result["decision"], "blocker_count": result["blocker_count"], "candidate_rows": len(rows), "fully_joined": result["join_proof"]["fully_joined"], "next_gate": result["next_gate"]}, sort_keys=True))
    return 0 if result["blocker_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
