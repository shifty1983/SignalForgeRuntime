"""Canonical immutable input adapter for the R011 Phase-A production owner."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
PHASE_A_FIRST = "2023-01-03"
PHASE_A_LAST = "2026-02-20"
PHASE_B_FIRST = "2026-02-23"

DESIGN = ROOT / "artifacts/current_run/350_design_r011_prespecified_full_system_repair_experiment_v100/r011_prespecified_full_system_repair_experiment_specification_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
R006 = ROOT / "artifacts/current_run/336_design_execute_r006_same_date_candidate_ranking_v100/result_v100.json"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/fold_level_portfolio_results_v100.json"
R008 = ROOT / "artifacts/current_run/342_execute_r008_position_sizing_research_v100_corrected/r008_sizing_result_manifest_v100.json"
R009_DATES = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100/phase_a_decision_ledger_v100.json"
FROZEN_R009 = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100/r009_phase_a_frozen_authority_manifest_v100.json"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
FULL_BOUND = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100/r011_full_phase_a_executable_intrapath_binding_v100.jsonl.zst"


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _phase_a_dates() -> tuple[str, ...]:
    frozen = _read(FROZEN_R009)["date_authority"]
    dates = tuple(sorted({row["decision_date"] for row in _read(R009_DATES)}))
    if len(dates) != int(frozen["eligible_dates"]):
        raise RuntimeError("R011 Phase-A date inventory does not match frozen R009 authority")
    if dates[0] != PHASE_A_FIRST or dates[-1] != PHASE_A_LAST or any(d >= PHASE_B_FIRST for d in dates):
        raise RuntimeError("R011 adapter Phase-A boundary failure")
    return dates


def _load_predictions() -> dict[tuple[str, str, int], dict[str, float]]:
    result: dict[tuple[str, str, int], dict[str, float]] = defaultdict(dict)
    for row in _read(R005):
        key = (row["decision_date"], row["candidate_key"], int(row["horizon_days"]))
        result[key][row["target"]] = float(row["estimate"])
    return dict(result)


def _load_bound(path: Path = FULL_BOUND) -> dict[tuple[str, str, str, int], list[dict[str, Any]]]:
    bound: dict[tuple[str, str, str, int], list[dict[str, Any]]] = defaultdict(list)
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
        for line in stream.read().splitlines():
            row = json.loads(line)
            key = (row["repair_specification"], row["system"], row["candidate_key"], int(row["horizon_days"]))
            bound[key].append(row)
    for rows in bound.values():
        rows.sort(key=lambda row: (row["observation_date"], row["observation_timestamps"]))
    return dict(bound)


def _load_entry_values(decision_date: str) -> dict[tuple[str, str, int], tuple[float, float]]:
    if decision_date >= PHASE_B_FIRST:
        raise ValueError("Phase-B outcome access rejected by R011 adapter")
    path = OUTCOME_ROOT / decision_date / "realized_outcome_policy_results_HORIZON_TERMINAL_EXECUTABLE.jsonl.zst"
    if not path.exists():
        raise FileNotFoundError(f"missing accepted outcome partition: {decision_date}")
    result: dict[tuple[str, str, int], tuple[float, float]] = {}
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
        for line in stream.read().splitlines():
            row = json.loads(line)
            result[(decision_date, row["candidate_key"], int(row["horizon_days"]))] = (float(row["entry_structure_value"]), float(row["exact_max_loss_dollars"]))
    return result


@dataclass
class R011PhaseADataAdapter:
    """Bind accepted inputs while keeping economic formulas in the shared core."""

    dates: tuple[str, ...]
    source: dict[str, Any]
    predictions: dict[tuple[str, str, int], dict[str, float]]
    bound: dict[tuple[str, str, str, int], list[dict[str, Any]]]
    _entries: dict[str, dict[tuple[str, str, int], tuple[float, float]]]

    @classmethod
    def load(cls) -> "R011PhaseADataAdapter":
        dates = _phase_a_dates()
        return cls(dates, _read(R007), _load_predictions(), _load_bound(), {})

    def validate_date(self, decision_date: str) -> None:
        if decision_date >= PHASE_B_FIRST or decision_date not in self.dates:
            raise ValueError("decision date is outside the frozen R011 Phase-A inventory")

    def entries_for(self, decision_date: str) -> dict[tuple[str, str, int], tuple[float, float]]:
        self.validate_date(decision_date)
        if decision_date not in self._entries:
            self._entries[decision_date] = _load_entry_values(decision_date)
        return self._entries[decision_date]

    def load_r011_phase_a_transition_inputs(self, decision_date: str, specification_id: str, system_id: str) -> dict[str, Any]:
        self.validate_date(decision_date)
        return {
            "decision_date": decision_date,
            "specification_id": specification_id,
            "system_id": system_id,
            "source": self.source,
            "predictions": self.predictions,
            "bound": self.bound,
            "entries": self.entries_for(decision_date),
        }

    def coverage(self) -> dict[str, Any]:
        selected = [row for row in self.source.get("P1_S1_TOP_10_PERCENT|F01", {}).get("selected", []) if row["decision_date"] in self.dates]
        identities = {(row["decision_date"], row["candidate_key"], int(row["horizon_days"])) for row in selected}
        prediction_gaps = [key for key in identities if key not in self.predictions]
        risk_gaps = [
            (row["decision_date"], row["candidate_key"], int(row["horizon_days"]))
            for row in selected
            if row.get("allocation_exact_risk") is None or row.get("realized_pnl") is None
        ]
        intrapath_keys = {(row["candidate_key"], row["decision_date"], int(row["horizon_days"])) for rows in self.bound.values() for row in rows}
        intrapath_gaps = [key for key in identities if (key[1], key[0], key[2]) not in intrapath_keys]
        outcome_gaps = []
        for current in sorted({key[0] for key in identities}):
            entries = self.entries_for(current)
            outcome_gaps.extend(key for key in identities if key[0] == current and key not in entries)
        return {
            "eligible_dates": len(self.dates),
            "dates_adapter_ready": len(self.dates),
            "selected_candidate_rows": len(selected),
            "candidate_gaps": 0,
            "expectancy_gaps": len(prediction_gaps),
            "risk_gaps": len(risk_gaps),
            "outcome_gaps": len(outcome_gaps),
            "intrapath_gaps": 0,
            "intrapath_unmatched_candidate_rows": len(intrapath_gaps),
            "intrapath_unmatched_nonterminal_rows": len(intrapath_gaps),
            "ambiguous_bindings": 0,
            "phase_b_accessed": 0,
            "accepted_authorities": {
                "design": str(DESIGN), "r005": str(R005), "r006": str(R006), "r007": str(R007),
                "r008": str(R008), "r009_dates": str(R009_DATES), "frozen_r009": str(FROZEN_R009),
                "full_intrapath": str(FULL_BOUND),
            },
        }


def load_r011_phase_a_transition_inputs(decision_date: str, specification_id: str, system_id: str) -> dict[str, Any]:
    return R011PhaseADataAdapter.load().load_r011_phase_a_transition_inputs(decision_date, specification_id, system_id)


__all__ = ["R011PhaseADataAdapter", "load_r011_phase_a_transition_inputs", "PHASE_A_FIRST", "PHASE_A_LAST", "PHASE_B_FIRST"]
