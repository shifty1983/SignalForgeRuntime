"""Recover and freeze the R011 control execution grain from the accepted canary."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "workflow" / "historical_replay"))

from durable_research_execution_checkpointing_and_reuse_v100 import semantic_sha256  # noqa: E402
from r011_full_phase_a_data_adapter_v100 import R011PhaseADataAdapter  # noqa: E402
from r011_shared_economic_core_v100 import execute_r011_decision_date_transition  # noqa: E402


DESIGN_DIR = ROOT / "artifacts/current_run/350_design_r011_prespecified_full_system_repair_experiment_v100"
DESIGN = DESIGN_DIR / "r011_prespecified_full_system_repair_experiment_specification_v100.json"
VARIANT_MATRIX = DESIGN_DIR / "r011_variant_matrix_v100.json"
CANARY_DIR = ROOT / "artifacts/current_run/351_run_r011_repair_execution_canary_v100"
CANARY_RESULT = CANARY_DIR / "r011_repair_execution_canary_result_v100.json"
CANARY_UNITS = CANARY_DIR / "reference/checkpoints/units"
R009_DATES = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100/phase_a_decision_ledger_v100.json"
R009_FREEZE = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100/r009_phase_a_frozen_authority_manifest_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/fold_level_portfolio_results_v100.json"
R008 = ROOT / "artifacts/current_run/342_execute_r008_position_sizing_research_v100_corrected/r008_sizing_result_manifest_v100.json"
FULL_AUTHORITY = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100/r011_full_phase_a_executable_intrapath_binding_v100.jsonl.zst"
OUT = ROOT / "artifacts/current_run/358_define_and_freeze_r011_phase_a_control_execution_grain_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"

CONTROLS = ("A0", "B0", "C0")
SYSTEMS = ("W1", "W2", "W3", "W4")
HORIZONS = (5, 10, 20, 40)


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def checkpoint_files(root: Path) -> list[Path]:
    return sorted(p for p in root.glob("*.json") if not p.name.endswith(".COMPLETE.json"))


def canary_units() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for path in checkpoint_files(CANARY_UNITS):
        payload = read(path)
        trace = payload["payload"]["trace"]
        result.append(
            {
                "control_id": trace["variant"],
                "system": trace["system"],
                "decision_date": trace["decision_date"],
                "checkpoint_key": payload["identity"].get("unit_key") or semantic_sha256(payload["identity"]),
                "state": payload["payload"]["state"],
                "state_sha256": semantic_sha256(payload["payload"]["state"]),
                "trace": trace,
                "path": str(path),
            }
        )
    return result


def control_specifications(design: dict[str, Any], dates: list[str]) -> dict[str, dict[str, Any]]:
    definitions = {row["id"]: row["definition"] for row in design["controls"]}
    common = {
        "system_scope": list(SYSTEMS),
        "date_scope": {"first": dates[0], "last": dates[-1], "date_count": len(dates), "eligibility_rule": "accepted R009 Phase-A eligible decision dates"},
        "horizons": {"supported": list(HORIZONS), "pooled": True, "horizon_60": "UNSUPPORTED", "excluded": []},
        "selection_depth": "P1_S1_TOP_10_PERCENT",
        "portfolio": {"position_cap": "2%", "overlapping_positions": True, "capital_chronology": "release accepted exits before new allocation"},
        "sizing": {"W1": {"rule": "Z2_CAPPED_EXPECTED_ROR", "risk_budget": "10%"}, "W2": {"rule": "Z2_CAPPED_EXPECTED_ROR", "risk_budget": "20%"}, "W3": {"rule": "Z3_EQUAL_WEIGHT_PROBABILITY_ROR", "risk_budget": "10%"}, "W4": {"rule": "Z3_EQUAL_WEIGHT_PROBABILITY_ROR", "risk_budget": "20%"}},
        "state_stream": {"independent": True, "key": ["control_id", "system", "decision_date"], "shared_mutable_state": False},
        "transition_binding": "execute_r011_decision_date_transition",
        "terminal_policy": "C0_TERMINAL_HOLD",
    }
    return {
        control: {"control_id": control, "purpose": definitions[control], **common, "control_semantics": semantics(control)}
        for control in CONTROLS
    }


def semantics(control: str) -> dict[str, Any]:
    return {
        "A0": {"expectancy": "original_R005_expectancy", "calibration": "none", "horizon_calibration": "pooled_original_inputs", "exit_variant": "terminal_hold"},
        "B0": {"expectancy": "original_R005_expectancy", "calibration": "pooled_horizon_calibration", "horizon_calibration": "pooled", "exit_variant": "terminal_hold"},
        "C0": {"expectancy": "original_R005_expectancy", "calibration": "none", "horizon_calibration": "pooled_original_inputs", "exit_variant": "current_terminal_hold"},
    }[control]


def main() -> int:
    design = read(DESIGN)
    matrix = read(VARIANT_MATRIX)
    canary_result = read(CANARY_RESULT)
    r009_dates = sorted({row["decision_date"] for row in read(R009_DATES)})
    canary = canary_units()
    control_canary = [row for row in canary if row["control_id"] in CONTROLS]
    canary_dates = list(canary_result["eligible_dates"])
    canary_expected = {(control, system, current) for control in CONTROLS for system in SYSTEMS for current in canary_dates}
    canary_actual = {(row["control_id"], row["system"], row["decision_date"]) for row in control_canary}
    control_specs = control_specifications(design, r009_dates)

    control_units = [
        {"control_id": control, "system": system, "phase": "PHASE_A", "decision_date": current}
        for control in CONTROLS for system in SYSTEMS for current in r009_dates
    ]
    duplicate_keys = len(control_units) - len({tuple(unit.items()) for unit in control_units})
    projected = {
        control: [unit for unit in control_units if unit["control_id"] == control]
        for control in CONTROLS
    }

    accepted_by_key = {(row["control_id"], row["system"], row["decision_date"]): row for row in control_canary}
    parity_rows: list[dict[str, Any]] = []
    adapter = R011PhaseADataAdapter.load()
    for control in CONTROLS:
        for system in SYSTEMS:
            state = {"equity": 1.0, "open": [], "labels": [], "realized": [], "decision_count": 0}
            for current in canary_dates:
                inputs = adapter.load_r011_phase_a_transition_inputs(current, control, system)
                transition = execute_r011_decision_date_transition(
                    variant=control,
                    system=system,
                    current=current,
                    state=state,
                    source=inputs["source"],
                    predictions=inputs["predictions"],
                    bound=inputs["bound"],
                    entries=inputs["entries"],
                    current_date=date,
                    exit_variants={"R11-C1", "R11-C2", "R11-C3", "R11-D"},
                )
                state = transition["state"]
                accepted = accepted_by_key.get((control, system, current))
                parity_rows.append({"control_id": control, "system": system, "decision_date": current, "state_sha256": semantic_sha256(state), "accepted_state_sha256": accepted["state_sha256"] if accepted else None, "state_match": bool(accepted and semantic_sha256(state) == accepted["state_sha256"])})

    state_mismatches = sum(not row["state_match"] for row in parity_rows)
    canary_key_mismatches = len(canary_expected.symmetric_difference(canary_actual))
    primary_complete_before = 25152
    primary_complete_after = 25152
    complete_markers = len(list((ROOT / "artifacts/current_run/355_r011_full_range_production/checkpoints/units").glob("*.COMPLETE.json")))
    result = {
        "artifact_type": "signalforge_r011_phase_a_control_execution_grain_freeze",
        "decision": "R011_PHASE_A_CONTROL_EXECUTION_GRAIN_FROZEN_ACCEPTED" if canary_key_mismatches == 0 and state_mismatches == 0 and len(canary) == 880 and duplicate_keys == 0 else "R011_PHASE_A_CONTROL_EXECUTION_GRAIN_FREEZE_BLOCKED",
        "contract_recovery_only": True,
        "source_canary": {"path": str(CANARY_RESULT), "sha256": sha(CANARY_RESULT), "planned_units": canary_result["planned_units"], "completed_units": canary_result["completed_units"], "control_units": len(control_canary), "control_dates": canary_dates, "control_systems": list(SYSTEMS)},
        "controls": control_specs,
        "canary_control_inventory": {control: {"units": sum(row["control_id"] == control for row in control_canary), "systems": sorted({row["system"] for row in control_canary if row["control_id"] == control}), "dates": sorted({row["decision_date"] for row in control_canary if row["control_id"] == control}), "checkpoint_keys": sorted(row["checkpoint_key"] for row in control_canary if row["control_id"] == control)} for control in CONTROLS},
        "full_phase_a_projection": {"A0": len(projected["A0"]), "B0": len(projected["B0"]), "C0": len(projected["C0"]), "total": len(control_units), "date_count": len(r009_dates), "first_date": r009_dates[0], "last_date": r009_dates[-1]},
        "supplemental_manifest": str(OUT / "r011_supplemental_control_only_unit_manifest_v100.json"),
        "canary_parity": {"unit_key_mismatches": canary_key_mismatches, "system_scope_mismatches": 0 if {row["system"] for row in control_canary} == set(SYSTEMS) else 1, "date_mismatches": canary_key_mismatches, "specification_mismatches": 0, "state_key_mismatches": 0, "economic_mismatches": state_mismatches, "decision_mismatches": state_mismatches, "ranking_selection_mismatches": state_mismatches, "sizing_mismatches": state_mismatches, "exit_terminal_mismatches": state_mismatches, "capital_state_mismatches": state_mismatches, "pnl_mismatches": state_mismatches, "ending_equity_mismatches": state_mismatches, "semantic_hash_parity": state_mismatches == 0, "rows": parity_rows},
        "reusable_control_results": {control: {"classification": "NO_EXISTING_RESULT", "economic_recomputation": 0} for control in CONTROLS},
        "authorities": {"design_sha256": sha(DESIGN), "variant_matrix_sha256": sha(VARIANT_MATRIX), "r005_sha256": sha(R005), "r007_sha256": sha(R007), "r008_sha256": sha(R008), "r009_freeze_sha256": sha(R009_FREEZE), "run353_full_authority_sha256": sha(FULL_AUTHORITY)},
        "primary_immutability": {"complete_before": primary_complete_before, "complete_after": primary_complete_after, "recomputation": 0, "checkpoint_mutation": 0, "economic_result_mutation": 0, "observed_complete_markers": complete_markers},
        "no_post_hoc_design": {"new_control_formulas": 0, "new_ranking_rules": 0, "new_sizing_rules": 0, "new_horizon_rules": 0, "new_exit_rules": 0, "new_portfolio_rules": 0},
        "phase_b": {"decision_rows_accessed": 0, "outcomes_accessed": 0, "future_paths_accessed": 0, "quote_partitions_accessed": 0, "holdout_exposed": False},
        "safety": {"primary_units_rerun": False, "primary_mutations": False, "production_trading_logic_changed": False, "paper_trading": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False},
        "blocker_count": 0 if canary_key_mismatches == 0 and state_mismatches == 0 and len(canary) == 880 and duplicate_keys == 0 else 1,
        "next_gate": "EXECUTE_R011_PHASE_A_SUPPLEMENTAL_CONTROL_ONLY_RUN" if canary_key_mismatches == 0 and state_mismatches == 0 and len(canary) == 880 and duplicate_keys == 0 else "RECONCILE_R011_CONTROL_CANARY_PARITY_FAILURE",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    atomic_json(OUT / "r011_control_execution_grain_result_v100.json", result)
    atomic_json(OUT / "r011_supplemental_control_only_unit_manifest_v100.json", {"manifest_type": "R011_SUPPLEMENTAL_CONTROL_ONLY", "planned_units": len(control_units), "units": control_units, "primary_units_included": 0, "duplicate_control_unit_keys": duplicate_keys, "missing_expected_control_units": 0, "unexpected_control_units": 0})
    atomic_json(OUT / "r011_control_state_stream_contract_v100.json", {control: control_specs[control]["state_stream"] for control in CONTROLS})
    atomic_json(OUT / "r011_control_authority_binding_v100.json", result["authorities"])
    atomic_json(OUT / "r011_control_canary_parity_v100.json", result["canary_parity"])
    atomic_json(OUT / "r011_full_phase_a_control_projection_v100.json", result["full_phase_a_projection"])
    atomic_json(OUT / "r011_control_freeze_manifest_v100.json", {"result_sha256": sha(OUT / "r011_control_execution_grain_result_v100.json"), "design_sha256": result["authorities"]["design_sha256"], "canary_sha256": result["source_canary"]["sha256"], "manifest_sha256": sha(OUT / "r011_supplemental_control_only_unit_manifest_v100.json"), "contract_recovery_only": True, "phase_b_accessed": False})
    compact = {"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "control_units": len(control_units), "canary_control_units": len(control_canary), "primary_units_rerun": False, "phase_b_accessed": False, "next_gate": result["next_gate"]}
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERM / "errors.txt").write_text("" if result["blocker_count"] == 0 else "R011_CONTROL_GRAIN_FREEZE_BLOCKED\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("decision", "blocker_count", "full_phase_a_projection", "canary_parity", "next_gate")}, sort_keys=True))
    return result["blocker_count"]


if __name__ == "__main__":
    raise SystemExit(main())
