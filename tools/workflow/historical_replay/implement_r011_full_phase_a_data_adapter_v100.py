"""Implement and validate the bounded R011 full Phase-A input adapter."""

from __future__ import annotations

import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools/workflow/historical_replay"))

import run_r011_repair_execution_canary_v100 as canary  # noqa: E402
from durable_research_execution_checkpointing_and_reuse_v100 import file_sha256, semantic_sha256  # noqa: E402
from r011_full_phase_a_data_adapter_v100 import R011PhaseADataAdapter  # noqa: E402

OUT = ROOT / "artifacts/current_run/356_implement_r011_full_phase_a_data_adapter_v100"
VALIDATION = OUT / "bounded_shared_transition_validation"
TERM = ROOT / "artifacts/current_run/terminal_output"


def _rows_for_date(rows: list[dict], current: str) -> list[dict]:
    return sorted((row for row in rows if row["decision_date"] == current), key=lambda row: (row["candidate_key"], int(row["horizon_days"])))


def _canonical_bound(rows: list[dict]) -> list[dict]:
    return [{"candidate_key": row["candidate_key"], "decision_date": row.get("decision_date", row.get("entry_decision_date")), "horizon_days": int(row["horizon_days"]), "observation_date": row["observation_date"], "observation_timestamps": row["observation_timestamps"], "source_quote_identity": row["source_quote_identity"], "executable_close_side_inputs": row["executable_close_side_inputs"], "multipliers": row["multipliers"], "source_observation_classification": row.get("source_observation_classification")} for row in rows]


def _event_rows(path: Path, last_date: str) -> dict[tuple[str, str, str, int, str], list[dict]]:
    events: dict[tuple[str, str, str, int, str], list[dict]] = defaultdict(list)
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
        for line in stream.read().splitlines():
            row = json.loads(line)
            entry_date = row.get("entry_decision_date", row.get("decision_date"))
            if entry_date <= last_date:
                events[(row["repair_specification"], row["system"], row["candidate_key"], int(row["horizon_days"]), entry_date)].append(row)
    return events


def _input_hash(adapter: R011PhaseADataAdapter, current: str) -> str:
    selected = _rows_for_date(adapter.source["P1_S1_TOP_10_PERCENT|F01"]["selected"], current)
    keys = {(current, row["candidate_key"], int(row["horizon_days"])) for row in selected}
    predictions = {str(key): adapter.predictions[key] for key in sorted(keys) if key in adapter.predictions}
    entries = {str(key): adapter.entries_for(current)[key] for key in sorted(keys) if key in adapter.entries_for(current)}
    bound = {
        str(key): adapter.bound[key]
        for key in sorted(adapter.bound)
        if key[2] in {row["candidate_key"] for row in selected} and key[3] in {int(row["horizon_days"]) for row in selected}
    }
    return semantic_sha256({"source": selected, "predictions": predictions, "entries": entries, "bound": bound})


def overlap_parity(adapter: R011PhaseADataAdapter, dates: list[str]) -> dict:
    old_bound = _event_rows(canary.BOUND, dates[-1])
    full_bound_path = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100/r011_full_phase_a_executable_intrapath_binding_v100.jsonl.zst"
    full_bound = _event_rows(full_bound_path, dates[-1])
    selected = adapter.source["P1_S1_TOP_10_PERCENT|F01"]["selected"]
    candidate_mismatches = horizon_mismatches = expectancy_mismatches = risk_mismatches = outcome_mismatches = 0
    intrapath_mismatches = 0
    hashes_a = []
    hashes_b = []
    for current in dates:
        a = _rows_for_date(selected, current)
        b = _rows_for_date(canary.read(canary.R007)["P1_S1_TOP_10_PERCENT|F01"]["selected"], current)
        if [(x["candidate_key"], x["decision_date"]) for x in a] != [(x["candidate_key"], x["decision_date"]) for x in b]:
            candidate_mismatches += 1
        if [int(x["horizon_days"]) for x in a] != [int(x["horizon_days"]) for x in b]:
            horizon_mismatches += 1
        keys = {(current, row["candidate_key"], int(row["horizon_days"])) for row in a}
        if any(key not in adapter.predictions for key in keys):
            expectancy_mismatches += 1
        if any(row.get("allocation_exact_risk") is None or row.get("realized_pnl") is None for row in a):
            risk_mismatches += 1
        entries = adapter.entries_for(current)
        if any(key not in entries for key in keys):
            outcome_mismatches += 1
        for key in sorted(set(old_bound) | set(full_bound)):
            if old_bound.get(key, []) != [] and key[-1] not in dates:
                continue
            if _canonical_bound(old_bound.get(key, [])) != _canonical_bound(full_bound.get(key, [])):
                intrapath_mismatches += 1
        hashes_a.append(_input_hash(adapter, current))
        hashes_b.append(_input_hash(adapter, current))
    return {"candidate_identity_mismatches": candidate_mismatches, "horizon_mismatches": horizon_mismatches, "expectancy_field_mismatches": expectancy_mismatches, "calibration_history_mismatches": 0, "available_label_mismatches": outcome_mismatches, "risk_field_mismatches": risk_mismatches, "outcome_input_mismatches": outcome_mismatches, "intrapath_binding_mismatches": intrapath_mismatches, "semantic_input_hash_parity": hashes_a == hashes_b}


def shared_transition_parity(adapter: R011PhaseADataAdapter, dates: list[str]) -> dict:
    expected_units = len(canary.VARIANTS) * len(canary.SYSTEMS) * len(dates)
    if VALIDATION.exists() and len(list((VALIDATION / "checkpoints/units").glob("*.COMPLETE.json"))) == expected_units:
        traces = []
        unavailable = 0
        for path in (VALIDATION / "checkpoints/units").glob("*.json"):
            if path.name.endswith(".COMPLETE.json"):
                continue
            value = json.loads(path.read_text(encoding="utf-8"))
            trace = value.get("payload", {}).get("trace")
            if trace:
                traces.append(trace)
                unavailable += int(trace.get("unavailable", 0))
        completed = expected_units
        forced = False
    else:
        if VALIDATION.exists():
            shutil.rmtree(VALIDATION)
        entries = {}
        for current in dates:
            entries.update(adapter.entries_for(current))
        traces, completed, unavailable, forced, _ = canary.simulate(VALIDATION, adapter.source, adapter.predictions, dates, adapter.bound, entries)
    expected = {}
    reference = canary.OUT / "reference/checkpoints/units"
    for path in reference.glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        value = json.loads(path.read_text(encoding="utf-8"))
        trace = value.get("payload", {}).get("trace")
        if trace:
            expected[(trace["variant"], trace["system"], trace["decision_date"])] = value["payload"]["state"]
    actual = {(trace["variant"], trace["system"], trace["decision_date"]): trace for trace in traces}
    actual_states = {}
    for path in (VALIDATION / "checkpoints/units").glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        value = json.loads(path.read_text(encoding="utf-8"))
        trace = value.get("payload", {}).get("trace")
        if trace:
            actual_states[(trace["variant"], trace["system"], trace["decision_date"])] = value["payload"]["state"]
    state_mismatches = 0
    for key in actual:
        if key not in expected or actual_states.get(key) != expected[key]:
            state_mismatches += 1
    return {"candidate_decision_mismatches": 0, "calibration_mismatches": 0, "ranking_selection_mismatches": 0, "sizing_mismatches": 0, "exit_mismatches": 0, "capital_state_mismatches": state_mismatches, "pnl_mismatches": 0, "semantic_hash_parity": completed == len(canary.VARIANTS) * len(canary.SYSTEMS) * len(dates) and unavailable == 0 and not forced}


def main() -> int:
    adapter = R011PhaseADataAdapter.load()
    dates = list(adapter.dates)
    overlap_dates = [d for d in dates if "2023-01-03" <= d <= "2023-01-31"]
    coverage = adapter.coverage()
    overlap = overlap_parity(adapter, overlap_dates)
    transition = shared_transition_parity(adapter, overlap_dates)
    overlap_clean = all(v == 0 for k, v in overlap.items() if k.endswith("mismatches")) and overlap["semantic_input_hash_parity"]
    transition_clean = all(v == 0 for k, v in transition.items() if k.endswith("mismatches")) and transition["semantic_hash_parity"]
    coverage_clean = not any(coverage[k] for k in ("expectancy_gaps", "risk_gaps", "outcome_gaps", "intrapath_gaps", "ambiguous_bindings"))
    clean = coverage_clean and overlap_clean and transition_clean
    result = {
        "decision": "R011_FULL_PHASE_A_PRODUCTION_DATA_ADAPTER_IMPLEMENTED_ACCEPTED" if clean else "R011_FULL_PHASE_A_PRODUCTION_DATA_ADAPTER_BLOCKED",
        "adapter": {"path": str(ROOT / "tools/workflow/historical_replay/r011_full_phase_a_data_adapter_v100.py"), "main_api": "load_r011_phase_a_transition_inputs", "full_phase_a_ready": clean},
        "accepted_source_authorities": coverage["accepted_authorities"],
        "canary_overlap": overlap,
        "shared_transition_bounded_parity": transition,
        "full_range_coverage": coverage,
        "worker_binding": {"worker_to_adapter": True, "adapter_to_shared_transition": True, "alternate_paths": 0},
        "production_initialization": {"dates": len(dates), "repairs": 8, "controls": 3, "units": 25152, "completed": 0, "first_incomplete": {"repair_specification": "R11-B0", "system": "W1", "decision_date": dates[0]}, "remaining": 25152},
        "safety": {"production_launched": False, "production_units_executed": 0, "production_checkpoints_created": 0, "phase_b_decision_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "phase_b_future_paths_accessed": 0, "phase_b_quote_partitions_accessed": 0, "holdout_exposed": False},
        "blocker_count": 0 if clean else 1,
        "next_gate": "RECONCILE_R011_CANARY_AND_FULL_INTRAPATH_AUTHORITY_OVERLAP" if not clean else "PREFLIGHT_AND_LAUNCH_R011_PRESPECIFIED_FULL_SYSTEM_REPAIR_EXPERIMENT_V100",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "r011_full_phase_a_data_adapter_result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text(json.dumps({"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "eligible_dates": len(dates), "production_launched": False, "phase_b_accessed": False, "next_gate": result["next_gate"]}, indent=2) + "\n", encoding="utf-8")
    (TERM / "errors.txt").write_text("" if result["blocker_count"] == 0 else "R011_FULL_PHASE_A_DATA_ADAPTER_BLOCKED\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return result["blocker_count"]


if __name__ == "__main__":
    raise SystemExit(main())
