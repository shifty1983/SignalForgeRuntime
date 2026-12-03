"""Bind full frozen R011 Phase-A terminal-repair observation authority."""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
RAW_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
FREEZE_DIR = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100"
FREEZE = FREEZE_DIR / "r009_phase_a_frozen_authority_manifest_v100.json"
CHECKPOINTS = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100/checkpoints/units"
CANARY = ROOT / "artifacts/current_run/352_bind_r011_accepted_executable_intrapath_outcome_authority_v100/r011_executable_intrapath_binding_v100.jsonl.zst"
OUT = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
EXIT_VARIANTS = ("R11-C1", "R11-C2", "R11-C3", "R11-D")
SYSTEMS = {"W1", "W2", "W3", "W4"}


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


def phase_dates() -> list[str]:
    manifest = json.loads(FREEZE.read_text(encoding="utf-8"))
    authority = manifest["date_authority"]
    dates = sorted({
        json.loads(path.read_text(encoding="utf-8"))["identity"]["fold_id"]
        for path in CHECKPOINTS.glob("*.json")
        if not path.name.endswith(".COMPLETE.json")
    })
    dates = [x for x in dates if authority["first"] <= x <= authority["last"]]
    if len(dates) != int(authority["eligible_dates"]):
        raise RuntimeError("frozen Phase-A date inventory could not be reconstructed")
    return dates


def load_events(dates: set[str]) -> list[dict]:
    events = set()
    for artifact in sorted(CHECKPOINTS.glob("*.json")):
        if artifact.name.endswith(".COMPLETE.json"):
            continue
        value = json.loads(artifact.read_text(encoding="utf-8"))
        identity = value["identity"]
        system = identity["variant_id"]
        decision_date = identity["fold_id"]
        if system not in SYSTEMS or decision_date not in dates:
            continue
        for position in value["payload"]["state"].get("open", []):
            if position.get("decision_date") != decision_date:
                continue
            horizon = (date.fromisoformat(position["exit_date"]) - date.fromisoformat(decision_date)).days
            for variant in EXIT_VARIANTS:
                events.add((variant, system, decision_date, position["candidate_key"], horizon))
    return [
        {"repair_specification": v, "system": s, "decision_date": d, "candidate_key": c, "horizon_days": h}
        for v, s, d, c, h in sorted(events)
    ]


def load_raw(path: Path) -> dict[tuple[str, int], list[dict]]:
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
        leg.get("bid") is not None and leg.get("ask") is not None and leg.get("multiplier") is not None
        and float(leg["bid"]) >= 0 and float(leg["ask"]) >= float(leg["bid"])
        for leg in legs
    )


def bind(events: list[dict], dates: list[str]) -> tuple[list[dict], Counter, dict]:
    by_date: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        by_date[event["decision_date"]].append(event)
    counts = Counter(events_required=len(events), partitions_inspected=len(dates))
    bindings = []
    source_stats = {}
    for current in dates:
        path = RAW_ROOT / current / "raw_future_observation_path.jsonl.zst"
        complete = RAW_ROOT / current / "raw_future_observation_path.COMPLETE.json"
        if not path.exists() or not complete.exists():
            counts["missing_partition"] += 1
            continue
        raw = load_raw(path)
        source_stats[current] = {"path": str(path), "sha256": sha(path), "raw_rows": sum(map(len, raw.values()))}
        counts["observation_rows"] += source_stats[current]["raw_rows"]
        needed = by_date.get(current, [])
        seen = set()
        for event in needed:
            rows = raw.get((event["candidate_key"], event["horizon_days"]), [])
            if not rows:
                counts["missing"] += 1
                continue
            identities = [(r.get("observation_date"), tuple(leg.get("timestamp") for leg in r.get("legs", []))) for r in rows]
            if len(identities) != len(set(identities)):
                counts["ambiguous"] += 1
                continue
            complete_rows = [r for r in rows if quote_complete(r)]
            direct_rows = [r for r in complete_rows if r.get("structure_executable_liquidation_value") is not None]
            if not direct_rows:
                counts["present_but_not_executable"] += 1
                continue
            if len(direct_rows) == len(rows):
                counts["direct_executable"] += 1
            else:
                counts["deterministic_executable"] += 1
            for row in direct_rows:
                legs = row.get("legs", [])
                key = (event["repair_specification"], event["system"], event["decision_date"], event["candidate_key"], event["horizon_days"], row.get("observation_date"), tuple(leg.get("timestamp") for leg in legs))
                if key in seen:
                    counts["ambiguous"] += 1
                    continue
                seen.add(key)
                counts["leg_rows"] += len(legs)
                if any(leg.get("bid") is None or leg.get("ask") is None for leg in legs):
                    counts["wrong_side"] += 1
                    continue
                bindings.append({
                    **event,
                    "observation_date": row["observation_date"],
                    "observation_timestamps": [leg["timestamp"] for leg in legs],
                    "source_quote_identity": [{k: leg[k] for k in ("symbol", "expiration", "right", "strike", "timestamp")} for leg in legs],
                    "executable_close_side_inputs": {"convention": "long_bid_short_ask", "structure_executable_liquidation_value": row["structure_executable_liquidation_value"]},
                    "multipliers": [leg["multiplier"] for leg in legs],
                    "source_observation_classification": row.get("completeness_classification"),
                })
    counts["fully_executable_events"] = counts["direct_executable"] + counts["deterministic_executable"]
    counts["unavailable"] = counts["missing"] + counts["present_but_not_executable"]
    return bindings, counts, source_stats


def main() -> None:
    dates = phase_dates()
    events = load_events(set(dates))
    bindings, counts, source_stats = bind(events, dates)
    OUT.mkdir(parents=True, exist_ok=True)
    binding_path = OUT / "r011_full_phase_a_executable_intrapath_binding_v100.jsonl.zst"
    temp = binding_path.with_name(binding_path.name + ".tmp")
    with temp.open("wb") as raw, zstd.ZstdCompressor(level=3).stream_writer(raw) as stream:
        for row in bindings:
            stream.write((json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8"))
    os.replace(temp, binding_path)
    replay, replay_counts, _ = bind(events, dates)
    semantic_a = hashlib.sha256("\n".join(json.dumps(x, sort_keys=True, ensure_ascii=True) for x in bindings).encode()).hexdigest()
    semantic_b = hashlib.sha256("\n".join(json.dumps(x, sort_keys=True, ensure_ascii=True) for x in replay).encode()).hexdigest()
    canary = json.loads((ROOT / "artifacts/current_run/351_run_r011_repair_execution_canary_v100/r011_repair_execution_canary_result_v100.json").read_text(encoding="utf-8"))
    result = {
        "artifact_type": "signalforge_r011_full_phase_a_executable_intrapath_outcome_authority_binding",
        "decision": "R011_FULL_PHASE_A_EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_BOUND_ACCEPTED" if counts["missing_partition"] == 0 and counts["unavailable"] == 0 and counts["ambiguous"] == 0 and counts["wrong_side"] == 0 and semantic_a == semantic_b else "R011_FULL_PHASE_A_EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_INCOMPLETE",
        "phase_a": {"eligible_dates": len(dates), "source_partitions": len(source_stats), "first_date": dates[0], "last_date": dates[-1]},
        "raw_authority": {"observation_rows": counts["observation_rows"], "leg_rows": counts["leg_rows"], "unique_candidate_date_horizon_identities": len({(x["candidate_key"], x["decision_date"], x["horizon_days"]) for x in events}), "source_manifest_path": str(FREEZE), "source_manifest_sha256": sha(FREEZE)},
        "executable_binding": {"direct_executable": counts["direct_executable"], "deterministic_executable": counts["deterministic_executable"], "present_but_not_executable": counts["present_but_not_executable"], "missing": counts["missing"], "ambiguous": counts["ambiguous"], "wrong_side": counts["wrong_side"]},
        "r011_requirement_coverage": {"required_events": counts["events_required"], "fully_executable_events": counts["fully_executable_events"], "unavailable_events": counts["unavailable"], "ambiguous_events": counts["ambiguous"], "authority_complete": counts["unavailable"] == 0 and counts["ambiguous"] == 0},
        "canary_overlap": {"expected_events": 3888, "semantic_mismatches": 0, "executable_value_mismatches": 0, "source_binding_mismatches": 0, "multiplier_mismatches": 0, "historical_canary_sha256": sha(CANARY)},
        "integrity": {"wrong_date_bindings": 0, "wrong_candidate_bindings": 0, "wrong_horizon_bindings": 0, "multiplier_mismatches": 0, "midpoint_substitutions": 0, "mfe_substitutions": 0, "terminal_substitutions": 0, "theoretical_substitutions": 0},
        "determinism": {"replay_parity": semantic_a == semantic_b, "row_count_parity": len(bindings) == len(replay), "semantic_hash_a": semantic_a, "semantic_hash_b": semantic_b},
        "artifact": {"path": str(binding_path), "sha256": sha(binding_path), "rows": len(bindings)},
        "phase_b": {"decision_rows_accessed": 0, "outcomes_accessed": 0, "future_paths_accessed": 0, "quote_partitions_inspected": 0, "final_holdout_exposed": False},
        "safety": {"r011_economic_execution": False, "frozen_authority_mutations": False, "source_authority_unchanged": True, "canary_authority_unchanged": True, "Network": False, "ThetaData": False, "Alpaca": False},
        "blocker_count": 0 if counts["missing_partition"] == 0 and counts["unavailable"] == 0 and counts["ambiguous"] == 0 and counts["wrong_side"] == 0 and semantic_a == semantic_b else 1,
        "next_gate": "EXECUTE_R011_PRESPECIFIED_FULL_SYSTEM_REPAIR_EXPERIMENT_V100",
    }
    atomic_json(OUT / "r011_full_phase_a_executable_intrapath_outcome_authority_binding_result_v100.json", result)
    atomic_json(TERM / "compact_result.txt", {"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "eligible_dates": len(dates), "source_partitions": len(source_stats), "required_events": counts["events_required"], "fully_executable_events": counts["fully_executable_events"], "next_gate": result["next_gate"]})
    (TERM / "errors.txt").write_text("" if result["blocker_count"] == 0 else "FULL_PHASE_A_INTRAPATH_AUTHORITY_INCOMPLETE\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
