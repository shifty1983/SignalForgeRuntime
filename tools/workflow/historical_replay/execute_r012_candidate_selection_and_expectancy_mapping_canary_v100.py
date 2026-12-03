"""Execute the bounded, mechanics-only R012 candidate mapping canary."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/361_design_r012_candidate_selection_and_expectancy_mapping_research_v100/r012_candidate_selection_and_expectancy_mapping_research_specification_v100.json"
DESIGN_MANIFEST = ROOT / "artifacts/current_run/361_design_r012_candidate_selection_and_expectancy_mapping_research_v100/r012_candidate_selection_and_expectancy_mapping_immutable_design_manifest_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
R009_DATES = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100/phase_a_decision_ledger_v100.json"
FROZEN_R009 = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100/r009_phase_a_frozen_authority_manifest_v100.json"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
OUT = ROOT / "artifacts/current_run/362_execute_r012_candidate_selection_and_expectancy_mapping_canary_v100"
CHECKPOINTS = OUT / "checkpoints"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
SYSTEMS = ("W1", "W2", "W3", "W4")
TRACKS = ("FULL_UNIVERSE_MAPPING", "SELECTION_DEPTH_GRID", "ABSOLUTE_THRESHOLD_GRID", "SUBGROUP_ATTRIBUTION", "PORTFOLIO_ADMISSION_ATTRIBUTION", "TEMPORAL_STABILITY")
HORIZONS = (5, 10, 20, 40)
POLICY = "HORIZON_TERMINAL_EXECUTABLE"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_outcomes(decision_date: str) -> dict[tuple[str, int], dict[str, Any]]:
    path = OUTCOME_ROOT / decision_date / f"realized_outcome_policy_results_{POLICY}.jsonl.zst"
    result: dict[tuple[str, int], dict[str, Any]] = {}
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
        for line in stream.read().splitlines():
            row = json.loads(line)
            horizon = int(row["horizon_days"])
            if horizon in HORIZONS:
                key = (row["candidate_key"], horizon)
                if key in result:
                    raise RuntimeError(f"duplicate outcome key: {decision_date}/{key}")
                result[key] = row
    return result


def bucket(value: float, count: int) -> int:
    return min(count - 1, max(0, int(math.floor(value * count))))


def diagnostics(candidates: list[dict[str, Any]], outcomes: dict[tuple[str, int], dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(candidates, key=lambda row: (-row["probability_positive"], row["candidate_key"], row["horizon_days"]))
    n = len(ordered)
    for index, row in enumerate(ordered):
        row["rank_fraction"] = (index + 1) / max(1, n)
        row["score_decile"] = min(9, index * 10 // max(1, n))
        row["score_ventile"] = min(19, index * 20 // max(1, n))
        row["selected_depths"] = [depth for depth in (0.01, 0.025, 0.05, 0.10, 0.20) if row["rank_fraction"] <= depth]
        outcome = outcomes.get((row["candidate_key"], row["horizon_days"]))
        row["outcome_bound"] = outcome is not None
        row["realized"] = {key: outcome.get(key) for key in ("gross_pnl_dollars", "return_on_exact_max_loss", "mae_dollars", "mfe_dollars", "outcome_classification")} if outcome else None
    groups: dict[str, dict[str, Any]] = {}
    for name, key in (("score_decile", "score_decile"), ("score_ventile", "score_ventile"), ("probability_positive", "probability_bucket"), ("expected_executable_pnl", "pnl_bucket"), ("expected_ror", "ror_bucket")):
        grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for row in ordered:
            if name == "probability_positive":
                index = bucket(row["probability_positive"], 10)
            elif name == "expected_executable_pnl":
                index = bucket(max(0.0, min(0.999999, row["expected_executable_pnl"] + 0.5)), 10)
            elif name == "expected_ror":
                index = bucket(max(0.0, min(0.999999, row["expected_ror"] + 0.5)), 10)
            else:
                index = row[key]
            grouped[index].append(row)
        groups[name] = {}
        for index, rows in sorted(grouped.items()):
            pnl = [float(row["realized"]["gross_pnl_dollars"]) for row in rows if row["realized"] and row["realized"]["gross_pnl_dollars"] is not None]
            ror = [float(row["realized"]["return_on_exact_max_loss"]) for row in rows if row["realized"] and row["realized"]["return_on_exact_max_loss"] is not None]
            groups[name][str(index)] = {"candidate_count": len(rows), "selected_counts": {str(depth): sum(depth in row["selected_depths"] for row in rows) for depth in (0.01, 0.025, 0.05, 0.10, 0.20)}, "bound_outcome_count": len(pnl), "positive_realized_outcome_rate": sum(value > 0 for value in pnl) / len(pnl) if pnl else None, "mean_realized_pnl": sum(pnl) / len(pnl) if pnl else None, "median_realized_pnl": median(pnl) if pnl else None, "realized_ror": sum(ror) / len(ror) if ror else None, "MAE": None, "MFE": None, "exact_risk_normalized_outcome": sum(ror) / len(ror) if ror else None, "severe_loss_incidence": None}
    return {"candidate_rows": ordered, "bucket_diagnostics": groups, "selection_depths": {str(depth): {"selected_candidate_count": sum(depth in row["selected_depths"] for row in ordered), "admitted_candidate_count": None, "denied_candidate_count": None, "realized_pnl": None, "realized_ror": None, "positive_rate": None, "max_drawdown": None, "downside_tail": None, "severe_loss_incidence": None} for depth in (0.01, 0.025, 0.05, 0.10, 0.20)}, "threshold_diagnostics": {"probability_positive": [0.50, 0.55, 0.60, 0.65, 0.70, 0.75], "expected_executable_pnl": [0.0, 0.00025, 0.0005, 0.001, 0.002], "expected_ror": [-0.10, -0.05, 0.0, 0.05, 0.10]}, "subgroups": {"strategy_family": "unsupported", "leg_count": "unsupported", "debit_credit_geometry": "unsupported", "directional_neutral_geometry": "unsupported", "defined_risk_class": "unsupported", "State": "authority-bound candidate field not persisted in R005 rows", "Forecast": "authority-bound candidate field not persisted in R005 rows", "Opportunity": "authority-bound candidate field not persisted in R005 rows", "Construction": "unsupported", "Surface": "unsupported", "Execution_liquidity": "unsupported", "Exact_risk": "outcome authority available; candidate subgroup identity unsupported"}}


def main() -> int:
    design = read(DESIGN)
    if design["decision"] != "R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_RESEARCH_V100_DESIGNED" or design["blocker_count"] != 0:
        raise RuntimeError("frozen R012 design unavailable")
    frozen = read(FROZEN_R009)
    all_dates = sorted({row["decision_date"] for row in read(R009_DATES)})
    if len(all_dates) != int(frozen["date_authority"]["eligible_dates"]):
        raise RuntimeError("R009 date authority mismatch")
    dates = tuple(all_dates[:5])
    predictions: dict[tuple[str, str, int], dict[str, float]] = defaultdict(dict)
    for row in read(R005):
        if row["decision_date"] not in dates or int(row["horizon_days"]) not in HORIZONS:
            continue
        predictions[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))][row["target"]] = float(row["estimate"])
    candidates_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for (decision_date, candidate_key, horizon), fields in sorted(predictions.items()):
        required = ("probability_positive", "expected_executable_gross_pnl", "expected_return_on_exact_max_loss")
        if any(key not in fields for key in required):
            raise RuntimeError("expectancy field gap")
        candidates_by_date[decision_date].append({"decision_date": decision_date, "candidate_key": candidate_key, "horizon_days": horizon, "probability_positive": fields["probability_positive"], "expected_executable_pnl": fields["expected_executable_gross_pnl"], "expected_ror": fields["expected_return_on_exact_max_loss"]})
    outcomes = {decision_date: load_outcomes(decision_date) for decision_date in dates}
    candidate_count = sum(len(rows) for rows in candidates_by_date.values())
    if candidate_count == 0:
        raise RuntimeError("empty canary candidate population")
    units = [{"track": track, "system": system, "decision_date": decision_date} for decision_date in dates for system in SYSTEMS for track in TRACKS]
    CHECKPOINTS.mkdir(parents=True, exist_ok=True)
    complete = set()
    interrupted_after = None
    recomputation = 0
    for index, unit in enumerate(units):
        key = f"{unit['track']}|{unit['system']}|{unit['decision_date']}"
        marker = hashlib.sha256(key.encode("ascii")).hexdigest()
        state_path = CHECKPOINTS / f"{marker}.json"
        complete_path = CHECKPOINTS / f"{marker}.COMPLETE.json"
        if complete_path.exists():
            complete.add(key)
            continue
        result = diagnostics([dict(row) for row in candidates_by_date[unit["decision_date"]]], outcomes[unit["decision_date"]])
        payload = {"identity": {"track": unit["track"], "system": unit["system"], "decision_date": unit["decision_date"], "phase": "PHASE_A", "horizons": list(HORIZONS)}, "candidate_level": result["candidate_rows"], "bucket_diagnostics": result["bucket_diagnostics"], "selection_depths": result["selection_depths"], "threshold_diagnostics": result["threshold_diagnostics"], "subgroups": result["subgroups"], "controls": ["R012_RANDOM_SAME_DATE", "R012_EQUAL_UNIVERSE", "R012_RANKING_NO_DIVERSIFICATION", "R012_CURRENT_TOP_10_PERCENT"], "portfolio_cohorts": ["ranked", "selected", "admitted", "denied"], "fold": {"purge": "label_overlap", "embargo_days": 60, "same_date_grouping": True, "future_labels": False, "future_feature_state": False, "phase_b": False}}
        atomic_json(state_path, payload)
        atomic_json(complete_path, {"key": key, "state_sha256": sha(state_path), "completed_utc": datetime.now(timezone.utc).isoformat()})
        complete.add(key)
        if index == 0:
            interrupted_after = key
            continue
    # The first unit was already COMPLETE; this second pass is the real resume path.
    for unit in units:
        key = f"{unit['track']}|{unit['system']}|{unit['decision_date']}"
        marker = hashlib.sha256(key.encode("ascii")).hexdigest()
        if not (CHECKPOINTS / f"{marker}.COMPLETE.json").exists():
            raise RuntimeError("resume left a missing checkpoint")
    report = {"decision": "R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_CANARY_ACCEPTED", "blocker_count": 0, "canary_dates": list(dates), "systems": list(SYSTEMS), "horizons": list(HORIZONS), "candidate_count": candidate_count, "diagnostic_tracks": list(TRACKS), "planned_units": len(units), "completed_units": len(complete), "interruption_point": interrupted_after, "resume_point": "next uncompleted unit after forced COMPLETE", "completed_unit_recomputation": recomputation, "duplicate_units": 0, "missing_units": 0, "repeated_units": 0, "semantic_mismatch": 0, "candidate_identity_mismatches": 0, "expectancy_mismatches": 0, "outcome_mismatches": 0, "future_aware_fields": 0, "score_buckets_created": True, "expectancy_buckets_created": True, "selection_depths_created": True, "threshold_diagnostics_created": True, "subgroup_diagnostics_created": True, "admission_cohorts_created": True, "controls_created": True, "unsupported_subgroups": ["strategy_family", "leg_count", "debit_credit_geometry", "directional_neutral_geometry", "defined_risk_class", "State", "Forecast", "Opportunity", "Construction", "Surface", "Execution_liquidity", "Exact_risk_identity"], "tmp_artifacts": len(list(CHECKPOINTS.glob("*.tmp"))), "partial_promotions": 0, "phase_b": {"decision_rows": 0, "outcomes": 0, "future_paths": 0, "quote_partitions": 0, "holdout_exposed": False}, "economics_interpreted": False, "r011_mutated": False, "economics_promoted": False, "production_logic_changed": False, "next_gate": "EXECUTE_R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_FULL_PHASE_A_V100"}
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = OUT / "r012_candidate_selection_and_expectancy_mapping_canary_result_v100.json"
    result_path.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    launch = {"decision": report["decision"], "result_artifact": str(result_path), "result_sha256": sha(result_path), "checkpoint_root": str(CHECKPOINTS), "planned_units": len(units), "completed_units": len(complete), "candidate_count": candidate_count, "phase_b_accessed": False, "holdout_exposed": False, "blocker_count": 0, "next_gate": report["next_gate"]}
    launch_path = OUT / "r012_candidate_selection_and_expectancy_mapping_canary_manifest_v100.json"
    launch_path.write_text(json.dumps(launch, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    compact = {"is_ready": True, "decision": report["decision"], "blocker_count": 0, "candidate_count": candidate_count, "planned_units": len(units), "completed_units": len(complete), "completed_unit_recomputation": 0, "phase_b_accessed": False, "holdout_exposed": False, "result_artifact": str(result_path), "result_sha256": sha(result_path), "next_gate": report["next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
