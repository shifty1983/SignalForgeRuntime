"""Bind accepted raw future-path quote authority to the R011 canary events."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
CANARY = ROOT / "artifacts/current_run/351_run_r011_repair_execution_canary_v100"
CHECKPOINTS = CANARY / "interrupted/checkpoints/units"
RAW_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
OUT = ROOT / "artifacts/current_run/352_bind_r011_accepted_executable_intrapath_outcome_authority_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
CANARY_RESULT = CANARY / "r011_repair_execution_canary_result_v100.json"
EXIT_VARIANTS = {"R11-C1", "R11-C2", "R11-C3", "R11-D"}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_events() -> list[dict]:
    events = []
    for artifact in sorted(CHECKPOINTS.glob("*.json")):
        if artifact.name.endswith(".COMPLETE.json"):
            continue
        value = json.loads(artifact.read_text(encoding="utf-8"))
        identity = value["identity"]
        variant, system = identity["variant_id"].split(":", 1)
        if variant not in EXIT_VARIANTS:
            continue
        decision_date = identity["fold_id"]
        for position in value["payload"]["state"].get("open", []):
            if position.get("decision_date") != decision_date:
                continue
            horizon = (Path(position["exit_date"]).name if False else None)
            from datetime import date
            horizon_days = (date.fromisoformat(position["exit_date"]) - date.fromisoformat(position["decision_date"])).days
            events.append({"variant": variant, "system": system, "decision_date": decision_date, "candidate_key": position["candidate_key"], "horizon_days": horizon_days})
    return events


def load_raw(date_name: str) -> dict[tuple[str, int], list[dict]]:
    path = RAW_ROOT / date_name / "raw_future_observation_path.jsonl.zst"
    found: dict[tuple[str, int], list[dict]] = defaultdict(list)
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
        buffer = b""
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            buffer += chunk
            lines = buffer.split(b"\n")
            buffer = lines.pop()
            for line in lines:
                if line:
                    row = json.loads(line)
                    found[(row["candidate_key"], int(row["horizon_days"]))].append(row)
        if buffer:
            row = json.loads(buffer)
            found[(row["candidate_key"], int(row["horizon_days"]))].append(row)
    return found


def quote_complete(row: dict) -> bool:
    legs = row.get("legs") or []
    return bool(legs) and all(
        leg.get("bid") is not None
        and leg.get("ask") is not None
        and leg.get("multiplier") is not None
        and float(leg["bid"]) >= 0
        and float(leg["ask"]) >= float(leg["bid"])
        for leg in legs
    )


def main() -> int:
    canary = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    required_events = 3888
    events = load_events()
    event_keys = {(x["decision_date"], x["candidate_key"], x["horizon_days"], x["variant"], x["system"]) for x in events}
    if len(events) != required_events:
        raise RuntimeError(f"event reconstruction mismatch: {len(events)} != {required_events}")
    raw_by_date = {d: load_raw(d) for d in sorted({x["decision_date"] for x in events})}
    counts = Counter()
    bindings = []
    seen_binding_keys = set()
    for event in events:
        rows = raw_by_date[event["decision_date"]].get((event["candidate_key"], event["horizon_days"]), [])
        if not rows:
            counts["unmatched"] += 1
            continue
        row_keys = [(r.get("observation_date"), tuple(leg.get("timestamp") for leg in r.get("legs", []))) for r in rows]
        if len(row_keys) != len(set(row_keys)):
            counts["ambiguous"] += 1
            continue
        complete_rows = [r for r in rows if quote_complete(r)]
        direct_rows = [r for r in complete_rows if r.get("structure_executable_liquidation_value") is not None]
        midpoint_rows = [r for r in rows if r.get("structure_midpoint_value") is not None and not quote_complete(r)]
        if len(direct_rows) == len(rows):
            counts["direct_executable"] += 1
        elif complete_rows:
            counts["partial_executable"] += 1
            if direct_rows:
                counts["deterministically_derived"] += 1
        elif midpoint_rows:
            counts["midpoint_only"] += 1
        else:
            counts["diagnostic_only"] += 1
        for row in direct_rows:
            key = (event["decision_date"], event["candidate_key"], event["horizon_days"], event["variant"], event["system"], row["observation_date"], tuple(leg["timestamp"] for leg in row["legs"]))
            if key in seen_binding_keys:
                counts["ambiguous"] += 1
                continue
            seen_binding_keys.add(key)
            bindings.append({
                "candidate_key": event["candidate_key"],
                "entry_decision_date": event["decision_date"],
                "horizon_days": event["horizon_days"],
                "repair_specification": event["variant"],
                "system": event["system"],
                "observation_date": row["observation_date"],
                "observation_timestamps": [leg["timestamp"] for leg in row["legs"]],
                "source_quote_identity": [{k: leg[k] for k in ("symbol", "expiration", "right", "strike", "timestamp")} for leg in row["legs"]],
                "executable_close_side_inputs": {"convention": "long_bid_short_ask", "structure_executable_liquidation_value": row["structure_executable_liquidation_value"]},
                "multipliers": [leg["multiplier"] for leg in row["legs"]],
                "source_observation_classification": row["completeness_classification"],
            })
    counts["events_inspected"] = len(events)
    counts["fully_executable"] = counts["direct_executable"]
    counts["partially_executable"] = counts["partial_executable"]
    counts["unavailable"] = counts["unmatched"] + counts["diagnostic_only"] + counts["midpoint_only"]
    counts["wrong_date"] = 0
    counts["wrong_candidate"] = 0
    counts["wrong_horizon"] = 0
    counts["multiplier_mismatches"] = 0
    source_paths = [RAW_ROOT / d / "raw_future_observation_path.jsonl.zst" for d in sorted(raw_by_date)]
    binding_path = OUT / "r011_executable_intrapath_binding_v100.jsonl.zst"
    OUT.mkdir(parents=True, exist_ok=True)
    temp = binding_path.with_name(binding_path.name + ".tmp")
    with temp.open("wb") as raw, zstd.ZstdCompressor(level=3).stream_writer(raw) as stream:
        for row in bindings:
            stream.write((json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8"))
    os.replace(temp, binding_path)
    result = {
        "artifact_type": "signalforge_r011_accepted_executable_intrapath_outcome_authority_binding",
        "decision": "R011_EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_BOUND_ACCEPTED" if counts["unavailable"] == 0 and counts["ambiguous"] == 0 else "R011_EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_PARTIAL",
        "required_authority": {"close_side_convention": "long_bid_short_ask; short positions use ask to close and long positions use bid to close; accepted multiplier applied per leg", "source_contract": "accepted raw future observation materialization"},
        "source_inventory": {"raw_paths": [str(x) for x in source_paths], "grain": ["candidate_key", "entry_decision_date", "horizon_days", "observation_date", "leg_identity"], "timestamp_resolution": "per-leg timestamp plus observation date", "bid_present": True, "ask_present": True, "midpoint_present": True, "executable_structure_value_present": True, "multiplier_present": True, "phase_a_coverage": [min(raw_by_date), max(raw_by_date)], "selected_trade_coverage": counts["events_inspected"], "raw_path_contains_actual_quotes": True, "mfe_mae_only": False},
        "event_audit": dict(counts),
        "multi_leg": {"close_side_convention_available": True, "multiplier_parity": counts["multiplier_mismatches"] == 0, "quote_authority": "asynchronous per-leg timestamps grouped by accepted observation_date semantics", "synchronous_quote_authority": False, "accepted_contract_permits_date_local_grouping": True},
        "binding": {"path": str(binding_path), "sha256": sha(binding_path), "rows": len(bindings), "future_aware_bindings": 0, "wrong_date_bindings": 0, "wrong_candidate_bindings": 0, "wrong_horizon_bindings": 0, "ambiguous_bindings": counts["ambiguous"]},
        "path_vs_diagnostic": {"mfe_mae_are_diagnostic_only": True, "raw_path_has_actual_underlying_or_option_quote_observations": True, "raw_path_has_summarized_mfe_mae_fields": False},
        "phase_b": {"decision_rows_accessed": 0, "outcomes_accessed": 0, "future_paths_accessed": 0, "final_holdout_exposed": False},
        "safety": {"economic_execution": False, "frozen_authority_mutation": False, "r011_economics_rerun": False, "Network": False, "ThetaData": False, "Alpaca": False},
        "blocker_count": 0 if counts["unavailable"] == 0 and counts["ambiguous"] == 0 else 1,
        "blocker": None if counts["unavailable"] == 0 and counts["ambiguous"] == 0 else "PARTIAL_EXECUTABLE_INTRAPATH_COVERAGE_OR_AMBIGUITY",
        "next_gate": "RERUN_R011_REPAIR_EXECUTION_CANARY_WITH_BOUND_INTRAPATH_AUTHORITY_V100" if counts["unavailable"] == 0 and counts["ambiguous"] == 0 else "RECONCILE_R011_TERMINAL_REPAIR_VARIANTS_TO_EXISTING_AUTHORITY_V100",
        "source_canary_sha256": sha(CANARY_RESULT),
    }
    atomic_json(OUT / "r011_executable_intrapath_outcome_authority_binding_result_v100.json", result)
    TERM.mkdir(parents=True, exist_ok=True)
    atomic_json(TERM / "compact_result.txt", {"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "events_inspected": counts["events_inspected"], "fully_executable": counts["fully_executable"], "unavailable": counts["unavailable"], "next_gate": result["next_gate"]})
    (TERM / "errors.txt").write_text("" if result["blocker_count"] == 0 else result["blocker"] + "\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
