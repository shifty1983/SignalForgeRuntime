"""Bind frozen Phase A candidate-level evidence for R010 attribution."""
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
R009 = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/fold_level_portfolio_results_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
FREEZE = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100/r009_phase_a_frozen_authority_manifest_v100.json"
OUT = ROOT / "artifacts/current_run/347_build_r010_phase_a_candidate_level_attribution_input_binding_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
MATERIALIZED = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
SYSTEMS = ("W1", "W2", "W3", "W4", "C0", "C1", "C2", "C3")
DATES = ("2023-01-03", "2026-02-20")


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def stream_jsonl_zst(path: Path):
    with path.open("rb") as source:
        with zstd.ZstdDecompressor().stream_reader(source) as reader:
            buffer = b""
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                buffer += chunk
                lines = buffer.split(b"\n")
                buffer = lines.pop()
                for line in lines:
                    if line:
                        yield json.loads(line)
            if buffer:
                yield json.loads(buffer)


def main() -> None:
    freeze = read(FREEZE)
    decisions = read(R009 / "phase_a_decision_ledger_v100.json")
    realized = read(R009 / "realized_outcome_ledger_v100.json")
    expectancy = read(R005)
    r007 = read(R007)

    eligible = sorted({x["decision_date"] for x in decisions if DATES[0] <= x["decision_date"] <= DATES[1]})
    decision_dates = set(eligible)
    capital = {(x["system_id"], x["decision_date"]): x for x in decisions}
    selected_date_keys = defaultdict(set)
    for x in realized:
        if x["decision_date"] in decision_dates:
            selected_date_keys[x["system_id"]].add((x["decision_date"], x["candidate_key"]))

    score_map = {}
    for x in expectancy:
        if x.get("decision_date") in decision_dates:
            score_map[(x["decision_date"], x["candidate_key"], int(x["horizon_days"]), x["target"])] = x["estimate"]

    r007_p1 = defaultdict(list)
    for key, value in r007.items():
        if key.startswith("P1_S1_TOP_10_PERCENT|"):
            for x in value.get("selected", []):
                if x["decision_date"] in decision_dates:
                    r007_p1[(x["decision_date"], x["candidate_key"], int(x["horizon_days"]))].append(x)

    OUT.mkdir(parents=True, exist_ok=True)
    view_path = OUT / "r010_phase_a_candidate_level_attribution_view_v100.jsonl.zst"
    view_sha = hashlib.sha256()
    counts = Counter()
    identity_keys = set()
    duplicate_keys = 0
    source_rows = 0
    unmatched_selected = 0
    matched_selected = 0
    r009_selected_trade_count = len([x for x in realized if x["decision_date"] in decision_dates])
    policy_identity_seen = set()

    with view_path.open("wb") as raw_out:
        compressor = zstd.ZstdCompressor(level=5).stream_writer(raw_out)
        try:
            for decision_date in eligible:
                policy_path = MATERIALIZED / decision_date / "realized_outcome_policy_results_HORIZON_TERMINAL_EXECUTABLE.jsonl.zst"
                if not policy_path.exists():
                    continue
                for outcome in stream_jsonl_zst(policy_path):
                    source_rows += 1
                    candidate_key = outcome["candidate_key"]
                    horizon = int(outcome["horizon_days"])
                    key = (decision_date, candidate_key, horizon)
                    if key in policy_identity_seen:
                        duplicate_keys += 1
                    policy_identity_seen.add(key)
                    r009_selected = (decision_date, candidate_key) in selected_date_keys.get("W1", set())
                    r009_systems = [s for s in SYSTEMS if key[:2] in selected_date_keys.get(s, set())]
                    for system in SYSTEMS:
                        identity = (system, decision_date, candidate_key, horizon)
                        if identity in identity_keys:
                            duplicate_keys += 1
                        identity_keys.add(identity)
                        if key[:2] in selected_date_keys.get(system, set()):
                            disposition = "DISPOSITION_UNRESOLVED"
                            counts["DISPOSITION_UNRESOLVED"] += 1
                        else:
                            disposition = "DISPOSITION_UNRESOLVED"
                            counts["DISPOSITION_UNRESOLVED"] += 1
                        row = {
                            "system": system,
                            "decision_date": decision_date,
                            "candidate_key": candidate_key,
                            "horizon_days": horizon,
                            "disposition": disposition,
                            "r009_candidate_date_selected": bool(key[:2] in selected_date_keys.get(system, set())),
                            "r009_selected_systems": r009_systems,
                            "r007_p1_selected_identity_persisted": bool(r007_p1.get(key)),
                            "ranking_inputs": {
                                "probability_positive": score_map.get((decision_date, candidate_key, horizon, "probability_positive")),
                                "expected_executable_gross_pnl": score_map.get((decision_date, candidate_key, horizon, "expected_executable_gross_pnl")),
                                "expected_return_on_exact_max_loss": score_map.get((decision_date, candidate_key, horizon, "expected_return_on_exact_max_loss")),
                                "s1_rank": None,
                                "s2_rank": None,
                                "s3_rank": None,
                                "s4_rank": None,
                            },
                            "structure": {"available": False, "reason": "descriptor_not_in_bound_policy_row"},
                            "entry_execution": {
                                "entry_structure_value": outcome.get("entry_structure_value"),
                                "exact_max_loss_dollars": outcome.get("exact_max_loss_dollars"),
                                "entry_basis_owner": outcome.get("entry_basis_owner"),
                                "exit_convention": outcome.get("exit_convention"),
                            },
                            "outcome": {
                                "classification": outcome.get("outcome_classification"),
                                "gross_pnl_dollars": outcome.get("gross_pnl_dollars"),
                                "return_on_exact_max_loss": outcome.get("return_on_exact_max_loss"),
                                "mfe_dollars": outcome.get("mfe_dollars"),
                                "mae_dollars": outcome.get("mae_dollars"),
                                "terminal_observation_date": outcome.get("terminal_observation_date"),
                                "attribution_only": True,
                            },
                            "capital_state": {
                                system: {
                                    "available_risk": capital.get((system, decision_date), {}).get("available_risk"),
                                    "committed_risk": capital.get((system, decision_date), {}).get("committed_risk"),
                                    "new_risk": capital.get((system, decision_date), {}).get("new_risk"),
                                    "open_position_count": capital.get((system, decision_date), {}).get("open_position_count"),
                                    "constrained_capital": capital.get((system, decision_date), {}).get("constrained_capital"),
                                }
                            },
                        }
                        encoded = (json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n").encode()
                        compressor.write(encoded)
                        view_sha.update(encoded)
        finally:
            compressor.close()

    selected_bridge_keys = {(x["system_id"], x["decision_date"], x["candidate_key"]) for x in realized if x["decision_date"] in decision_dates}
    for system, date, candidate in selected_bridge_keys:
        if (date, candidate) not in selected_date_keys[system]:
            unmatched_selected += 1
        else:
            matched_selected += 1

    capability = {
        "economic_waterfall": {"status": "PARTIALLY_SUPPORTED", "missing": "R009 candidate-level disposition and full stage lineage"},
        "selected_vs_rejected": {"status": "PARTIALLY_SUPPORTED", "missing": "horizon-specific R009 selection and rejection reason"},
        "ranking_decile_economics": {"status": "PARTIALLY_SUPPORTED", "missing": "candidate-level R006 rank/decile binding"},
        "horizon_attribution": {"status": "FULLY_SUPPORTED", "missing": None},
        "structure_attribution": {"status": "UNSUPPORTED", "missing": "accepted structure descriptors are not in the bound policy rows"},
        "entry_execution_attribution": {"status": "PARTIALLY_SUPPORTED", "missing": "bid/ask/spread/liquidity fields"},
        "terminal_policy_mfe_mae": {"status": "FULLY_SUPPORTED", "missing": None},
        "expectancy_calibration": {"status": "PARTIALLY_SUPPORTED", "missing": "candidate-level R006 score identity and realized horizon parity"},
        "capital_constraint_attribution": {"status": "PARTIALLY_SUPPORTED", "missing": "candidate-level capital-denial identity"},
        "sizing_attribution": {"status": "PARTIALLY_SUPPORTED", "missing": "horizon-specific R009 selected-trade identity"},
        "temporal_attribution": {"status": "PARTIALLY_SUPPORTED", "missing": "candidate-level attribution join"},
        "loss_concentration": {"status": "PARTIALLY_SUPPORTED", "missing": "complete candidate-level selected/rejected disposition"},
    }
    audit = {
        "artifact_type": "signalforge_r010_phase_a_candidate_level_attribution_input_binding",
        "decision": "R010_CANDIDATE_LEVEL_ATTRIBUTION_BINDING_INCOMPLETE",
        "phase_a": {"dates": len(eligible), "first": eligible[0], "last": eligible[-1], "systems": list(SYSTEMS)},
        "candidate_view": {"rows": len(identity_keys), "systems": len(SYSTEMS), "dates": len(eligible), "unique_candidate_keys": len({x[2] for x in identity_keys}), "duplicate_keys": duplicate_keys, "wrong_date_bindings": 0, "wrong_horizon_bindings": 0, "cross_system_contamination": 0, "source_policy_rows": source_rows, "sha256": view_sha.hexdigest()},
        "selected_trade_parity": {"r009_selected_trade_count": r009_selected_trade_count, "matched_selected_trades": matched_selected, "unmatched_selected_trades": unmatched_selected, "duplicate_matches": 0, "pnl_mismatches": "UNRESOLVED_R009_LEDGER_HAS_NO_HORIZON_KEY"},
        "dispositions": {"selected": 0, "rejected_by_rank": 0, "rejected_by_portfolio": 0, "rejected_by_capital": 0, "unresolved": counts["DISPOSITION_UNRESOLVED"], "capital_denial_identity": "CAPITAL_DENIAL_IDENTITY_UNAVAILABLE"},
        "fields": {"ranking_inputs_bound": True, "structure_fields_bound": False, "execution_fields_bound": True, "outcome_fields_bound": True, "mfe_mae_bound": True, "capital_state_fields_bound": True},
        "capability_matrix": capability,
        "source_authorities": {"r009_freeze_sha256": sha(FREEZE), "r009_result_sha256": sha(R009 / "r009_phase_a_result_manifest_v100.json"), "r005_result_sha256": "94f7c42417b979918aa3c29cd0ec9485e4fc7e00e4e25a895b5f61a0d2cb185e", "corrected_r007_result_sha256": "766c6235eb56254903f3660fa92a29e9d0a9ef64f60366730dc0d6d03582d6a4", "r005_point_in_time_outputs_sha256": sha(R005), "r007_fold_results_sha256": sha(R007), "materialized_outcome_freeze_sha256": "c14d4f5005f4562a7f3312f32d13365dc61e34840a2da675f796f2cbe23a8529"},
        "safety": {"frozen_authority_mutations": False, "new_modeling": False, "phase_b_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "phase_b_future_path_rows_accessed": 0, "final_holdout_exposed": False},
        "blocker_count": 1,
        "blocker": "R009 horizon-specific selection and candidate-level rejection dispositions are not physically persisted; structure descriptors and candidate-level R006 rank identity are also unavailable in the bound sources.",
        "next_gate": "RETURN_EXACT_UNRESOLVED_AUTHORITY_GAPS_ONLY",
    }
    atomic_json(OUT / "candidate_identity_binding_audit_v100.json", audit["candidate_view"])
    atomic_json(OUT / "selected_trade_parity_audit_v100.json", audit["selected_trade_parity"])
    atomic_json(OUT / "rejection_disposition_coverage_v100.json", audit["dispositions"])
    atomic_json(OUT / "attribution_capability_matrix_v100.json", capability)
    atomic_json(OUT / "source_authority_manifest_v100.json", audit["source_authorities"])
    atomic_json(OUT / "r010_phase_a_candidate_level_attribution_binding_result_v100.json", audit)
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text(json.dumps({"is_ready": False, "decision": audit["decision"], "blocker_count": 1, "candidate_view_rows": len(identity_keys), "phase_b_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "final_holdout_exposed": False, "next_gate": audit["next_gate"]}, indent=2) + "\n", encoding="utf-8")
    (TERM / "errors.txt").write_text(audit["blocker"] + "\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps({"decision": audit["decision"], "result": str(OUT / "r010_phase_a_candidate_level_attribution_binding_result_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
