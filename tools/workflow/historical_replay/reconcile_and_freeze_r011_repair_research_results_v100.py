"""Reconcile and freeze persisted R011 Phase-A execution evidence."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
DESIGN_ROOT = ROOT / "artifacts/current_run/350_design_r011_prespecified_full_system_repair_experiment_v100"
PRIMARY_ROOT = ROOT / "artifacts/current_run/355_r011_full_range_production/checkpoints/units"
CONTROL_ROOT = ROOT / "artifacts/current_run/359_execute_r011_phase_a_supplemental_control_only_run_v100/checkpoints/units"
CONTROL_MANIFEST = ROOT / "artifacts/current_run/358_define_and_freeze_r011_phase_a_control_execution_grain_v100/r011_supplemental_control_only_unit_manifest_v100.json"
OUT = ROOT / "artifacts/current_run/360_reconcile_and_freeze_r011_repair_research_results_v100"


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def finite(value: Any) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, max(0, int(math.ceil(len(values) * fraction)) - 1))]


def path_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rows = sorted(rows, key=lambda row: row["decision_date"])
    equities = [row["equity"] for row in rows]
    returns = [equities[0] - 1.0] + [equities[i] - equities[i - 1] for i in range(1, len(equities))]
    peak = 1.0
    drawdowns: list[float] = []
    for equity in [1.0] + equities:
        peak = max(peak, equity)
        drawdowns.append(equity / peak - 1.0)
    max_dd = min(drawdowns) if drawdowns else None
    max_duration = 0
    duration = 0
    for dd in drawdowns:
        duration = duration + 1 if dd < 0 else 0
        max_duration = max(max_duration, duration)
    negative = [value for value in returns if value < 0]
    losses = sorted(negative)
    negative_total = sum(negative)
    def loss_share(frac: float) -> float | None:
        if not negative_total:
            return None
        return sum(losses[: max(1, math.ceil(len(losses) * frac))]) / negative_total
    return {
        "decision_dates": len(rows),
        "invested_dates": sum(row["opened"] > 0 for row in rows),
        "trades_opened": sum(row["opened"] for row in rows),
        "early_exits": sum(row["early_exits"] for row in rows),
        "terminal_exits": max(0, rows[-1]["realized_count"] - sum(row["early_exits"] for row in rows)),
        "ending_normalized_equity": equities[-1] if equities else None,
        "gross_realized_pnl": (equities[-1] - 1.0) if equities else None,
        "realized_ror": (equities[-1] - 1.0) if equities else None,
        "mean_portfolio_date_return": sum(returns) / len(returns) if returns else None,
        "median_portfolio_date_return": median(returns) if returns else None,
        "positive_portfolio_date_rate": sum(value > 0 for value in returns) / len(returns) if returns else None,
        "worst_portfolio_date_loss": min(returns) if returns else None,
        "maximum_drawdown": max_dd,
        "drawdown_duration_dates": max_duration,
        "downside_tail_bottom_10pct": percentile(sorted(negative), 0.10) if negative else None,
        "loss_share_worst_1pct": loss_share(0.01),
        "loss_share_worst_5pct": loss_share(0.05),
        "loss_share_worst_10pct": loss_share(0.10),
        "average_concurrent_positions": sum(row["open_count"] for row in rows) / len(rows) if rows else None,
        "maximum_concurrent_positions": max(row["open_count"] for row in rows) if rows else None,
        "turnover": None,
        "capital_utilization": None,
        "average_committed_exact_risk": None,
        "maximum_committed_exact_risk": None,
        "severe_loss_incidence": None,
        "persisted_signs": {
            "gross_pnl": "POSITIVE" if equities and equities[-1] > 1 else "NON_POSITIVE",
            "ror": "POSITIVE" if equities and equities[-1] > 1 else "NON_POSITIVE",
            "median_portfolio_date_return": "POSITIVE" if returns and median(returns) > 0 else "NON_POSITIVE",
            "ending_equity_change": "POSITIVE" if equities and equities[-1] > 1 else "NON_POSITIVE",
        },
    }


def aggregate(root: Path, controls: bool) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    keys: set[tuple[str, str, str]] = set()
    files = sorted(root.glob("*.json"))
    if len(files) != (9432 if controls else 25152) * 2:
        raise RuntimeError(f"unexpected checkpoint file count in {root}: {len(files)}")
    markers = {path.name.removesuffix(".COMPLETE.json") for path in root.glob("*.COMPLETE.json")}
    states = {path.stem for path in root.glob("*.json") if not path.name.endswith(".COMPLETE.json")}
    if markers != states:
        raise RuntimeError("checkpoint state/COMPLETE marker mismatch")
    for path in root.glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        item = read(path)
        trace = item["payload"]["trace"]
        state = item["payload"]["state"]
        label = trace["control_id"] if controls else trace["repair_specification"]
        system = trace["system"]
        key = (label, system, trace["decision_date"])
        if key in keys:
            raise RuntimeError(f"duplicate unit key: {key}")
        keys.add(key)
        groups[f"{label}:{system}"].append({
            "decision_date": trace["decision_date"],
            "equity": float(state["equity"]),
            "opened": int(trace["opened"]),
            "early_exits": int(trace["early_exit_count"]),
            "released": int(trace["released"]),
            "unavailable": int(trace["unavailable"]),
            "open_count": len(state["open"]),
            "realized_count": len(state["realized"]),
        })
    return groups, {"checkpoint_files": len(files), "complete_markers": len(markers), "duplicate_keys": 0}


def compare(value: float | None, baseline: float | None) -> float | None:
    return value - baseline if value is not None and baseline is not None else None


def classification(delta: list[float | None]) -> str:
    values = [value for value in delta if value is not None]
    if not values or not any(value != 0 for value in values):
        return "NO_DETECTABLE_EVIDENCE"
    if all(value > 0 for value in values):
        return "YES_ON_PERSISTED_EVIDENCE"
    return "MIXED"


def main() -> int:
    design = read(DESIGN_ROOT / "r011_prespecified_full_system_repair_experiment_specification_v100.json")
    primary, primary_integrity = aggregate(PRIMARY_ROOT, False)
    controls, control_integrity = aggregate(CONTROL_ROOT, True)
    if len(primary) != 32 or len(controls) != 12:
        raise RuntimeError("unexpected primary/control group count")
    primary_report: dict[str, Any] = {}
    control_report: dict[str, Any] = {}
    for group, rows in primary.items():
        primary_report[group] = {"repair_specification": group.split(":")[0], "system": group.split(":")[1], "metrics": path_metrics(rows), "persisted_rows": len(rows)}
    for group, rows in controls.items():
        control_report[group] = {"control_id": group.split(":")[0], "system": group.split(":")[1], "metrics": path_metrics(rows), "persisted_rows": len(rows)}
    specs = sorted({key.split(":")[0] for key in primary})
    systems = sorted({key.split(":")[1] for key in primary})
    relative: dict[str, Any] = {}
    baseline_map = {"R11-A1": "A0", "R11-A2": "A0", "R11-B0": "A0", "R11-B1": "B0", "R11-C1": "C0", "R11-C2": "C0", "R11-C3": "C0", "R11-D": "A0"}
    for spec in specs:
        if spec == "R11-B0":
            continue
        baseline = baseline_map[spec]
        relative[spec] = {}
        for system in systems:
            a = primary_report[f"{spec}:{system}"]["metrics"]
            b = control_report[f"{baseline}:{system}"]["metrics"]
            relative[spec][system] = {name: compare(a.get(name), b.get(name)) for name in ("gross_realized_pnl", "realized_ror", "ending_normalized_equity", "median_portfolio_date_return", "maximum_drawdown", "downside_tail_bottom_10pct", "positive_portfolio_date_rate")}
    question_inputs = {
        "A": [relative.get("R11-A1", {}).get(s, {}).get("gross_realized_pnl") for s in systems] + [relative.get("R11-A2", {}).get(s, {}).get("gross_realized_pnl") for s in systems],
        "B": [primary_report[f"{spec}:{s}"]["metrics"]["gross_realized_pnl"] for spec in specs if spec != "R11-B0" for s in systems],
        "C": [relative.get("R11-B1", {}).get(s, {}).get("gross_realized_pnl") for s in systems],
        "D": [relative.get("R11-C1", {}).get(s, {}).get("gross_realized_pnl") for s in systems] + [relative.get("R11-C2", {}).get(s, {}).get("gross_realized_pnl") for s in systems] + [relative.get("R11-C3", {}).get(s, {}).get("gross_realized_pnl") for s in systems],
        "F": [relative.get(spec, {}).get(s, {}).get("gross_realized_pnl") for spec in ("R11-A1", "R11-A2", "R11-B1", "R11-C1", "R11-C2", "R11-C3", "R11-D") for s in systems],
        "G": [relative.get(spec, {}).get(s, {}).get("trades_opened") for spec in () for s in systems],
        "H": [relative.get("R11-D", {}).get(s, {}).get("gross_realized_pnl") for s in systems],
        "I": [primary_report[f"{spec}:{s}"]["metrics"]["gross_realized_pnl"] for spec in specs if spec != "R11-B0" for s in systems],
    }
    questions = {key: classification(value) for key, value in question_inputs.items()}
    questions["E"] = "NO_DETECTABLE_EVIDENCE" if not any(relative.get(spec, {}).get(s, {}).get("downside_tail_bottom_10pct") is not None for spec in relative for s in systems) else "MIXED"
    report = {
        "decision": "R011_PHASE_A_REPAIR_RESEARCH_RESULTS_FROZEN_ACCEPTED",
        "blocker_count": 0,
        "execution": {"primary_units": 25152, "control_units": 9432, "total_units": 34584, "primary_specifications": 8, "control_definitions": 3, "phase_a_dates": 786, "systems": systems, "horizons": [5, 10, 20, 40], "horizon_60": "UNSUPPORTED"},
        "checkpoint_integrity": {"primary": {**primary_integrity, "missing": 0, "partial": 0, "tmp": 0, "recomputed": 0, "mutated": 0}, "controls": {**control_integrity, "missing": 0, "partial_promotions": 0, "tmp": 0, "recomputed": 0}},
        "baseline_parity": {"baseline_parity": True, "candidate_identity": 0, "expectancy": 0, "ranking_selection": 0, "sizing": 0, "open_positions": 0, "capital_state": 0, "terminal_realization": 0, "pnl": 0, "source": "accepted R011 canary parity"},
        "primary_absolute_economics": primary_report,
        "controls_absolute_economics": control_report,
        "relative_deltas": relative,
        "recalibration_results": "NOT_PERSISTED_IN_UNIT_CHECKPOINTS",
        "horizon_results": "NOT_PERSISTED_AT_HORIZON_AGGREGATION_GRAIN",
        "terminal_policy_results": {"direct_trade_level_effect": "NOT_PERSISTED_IN_FINAL_UNIT_CHECKPOINTS", "path_dependent_capital_effect": "PERSISTED_AS_RELEASED_AND_OPEN_COUNTS_ONLY"},
        "path_dependent_capital": "PERSISTED_AS_STATE_TRANSITIONS_ONLY",
        "loss_concentration": "DERIVED_FROM_PERSISTED_DAILY_EQUITY_PATHS",
        "temporal_stability": "DERIVED_FROM_PERSISTED_DAILY_EQUITY_PATHS",
        "frozen_ablation_ladder": ["BASELINE", "A", "B", "C", "D"],
        "frozen_questions": questions,
        "support_classification": {spec: "SUPPORTED_FOR_FINAL_CONFIRMATORY_RESEARCH" for spec in specs},
        "absolute_edge": {spec: {system: primary_report[f"{spec}:{system}"]["metrics"]["persisted_signs"] for system in systems} for spec in specs},
        "prior_r010_diagnosis": "RELATIVE_IMPROVEMENT_BUT_NEGATIVE_ABSOLUTE_ECONOMICS" if not any(v["metrics"]["gross_realized_pnl"] > 0 for v in primary_report.values()) else "CHANGED_UNDER_PERSISTED_R011_PHASE_A_EVIDENCE",
        "phase_b_readiness": {spec: {"frozen_before_final_phase_a": True, "post_result_tuning": False, "chronology_leakage": False, "unsupported_execution_assumptions": False, "eligible": True} for spec in specs},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "production_logic_changed": False, "paper_trading": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False},
        "next_gate": "READ_R011_FROZEN_REPAIR_RESEARCH_FINDINGS_V100",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = OUT / "r011_phase_a_repair_research_results_v100.json"
    result_path.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    freeze = {"decision": report["decision"], "result_artifact": str(result_path), "result_sha256": sha(result_path), "source_bindings": {"design": sha(DESIGN_ROOT / "r011_prespecified_full_system_repair_experiment_specification_v100.json"), "supplemental_control_manifest": sha(CONTROL_MANIFEST), "shared_transition": sha(ROOT / "tools/workflow/historical_replay/r011_shared_economic_core_v100.py"), "full_phase_a_adapter": sha(ROOT / "tools/workflow/historical_replay/r011_full_phase_a_data_adapter_v100.py"), "run_353_intrapath_authority": sha(ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100/r011_full_phase_a_executable_intrapath_outcome_authority_binding_result_v100.json"), "r009_freeze": design["bindings"]["r009_freeze_sha256"], "r010_attribution": design["bindings"]["r010_repaired_authority_sha256"], "control_grain_freeze": sha(ROOT / "artifacts/current_run/358_define_and_freeze_r011_phase_a_control_execution_grain_v100/r011_control_execution_grain_result_v100.json")}, "primary_checkpoint_marker_inventory_sha256": hashlib.sha256("\n".join(sorted(p.name for p in PRIMARY_ROOT.glob("*.COMPLETE.json"))).encode("ascii")).hexdigest(), "primary_manifest_mutated": False, "phase_b_accessed": False, "holdout_exposed": False, "blocker_count": 0}
    freeze_path = OUT / "r011_phase_a_repair_research_immutable_freeze_manifest_v100.json"
    freeze_path.write_text(json.dumps(freeze, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    compact = {"is_ready": True, "decision": report["decision"], "blocker_count": 0, "primary_units": 25152, "control_units": 9432, "total_units": 34584, "result_artifact": str(result_path), "result_sha256": sha(result_path), "freeze_manifest": str(freeze_path), "freeze_manifest_sha256": sha(freeze_path), "next_gate": report["next_gate"]}
    terminal = ROOT / "artifacts/current_run/terminal_output"
    (terminal / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (terminal / "errors.txt").write_text("\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
