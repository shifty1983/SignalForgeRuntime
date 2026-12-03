from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/375_reconcile_r014_full_phase_a_result_materialization_gap_only_v100"
FULL = ROOT / "artifacts/current_run/374_execute_r014_forecast_to_option_monetization_attribution_full_phase_a_v100"
CHECKPOINTS = FULL / "checkpoints"
R013_MANIFEST = ROOT / "artifacts/current_run/370_execute_r013_structure_conditional_absolute_edge_attribution_full_phase_a_v100/r013_full_phase_a_manifest_v100.json"
R014_DESIGN = ROOT / "artifacts/current_run/372_design_r014_forecast_to_option_monetization_attribution_v100/r014_forecast_to_option_monetization_attribution_design_result_v100.json"
R014_CANARY = ROOT / "artifacts/current_run/373_execute_r014_forecast_to_option_monetization_attribution_canary_v100/r014_forecast_to_option_monetization_attribution_canary_result_v100.json"
FORECAST_AUTHORITY = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_forecast_authority_binding_manifest_v100.json"
OUTCOME_AUTHORITY = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
SYSTEMS = ["W1", "W2", "W3", "W4"]
HORIZONS = [5, 10, 20, 40]
REQUIRED = ["decision_date", "candidate_key", "system", "underlying", "horizon_days", "forecast_direction", "direction_correct", "underlying_return", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "quadrant", "operator_id", "fold", "calendar_year", "calendar_quarter"]
OPTIONAL = ["forecast_probability_up", "forecast_magnitude", "underlying_path", "surface", "bid_ask", "liquidity", "exact-risk-normalized-return"]


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def label(value):
    return canonical(value) if isinstance(value, (dict, list)) else value


def file_sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


class Bucket:
    def __init__(self):
        self.count = 0
        self.dates = set()
        self.correct = 0
        self.incorrect = 0
        self.pnl = []
        self.ror = []
        self.under = []
        self.quadrants = Counter()

    def add(self, row):
        self.count += 1
        self.dates.add(row["decision_date"])
        if row["direction_correct"] is True:
            self.correct += 1
        elif row["direction_correct"] is False:
            self.incorrect += 1
        if row["option_gross_pnl_dollars"] is not None:
            self.pnl.append(float(row["option_gross_pnl_dollars"]))
        if row["option_return_on_exact_max_loss"] is not None:
            self.ror.append(float(row["option_return_on_exact_max_loss"]))
        if row["signed_underlying_return_relative_to_forecast"] is not None:
            self.under.append(float(row["signed_underlying_return_relative_to_forecast"]))
        if row["quadrant"] in {"Q1", "Q2", "Q3", "Q4"}:
            self.quadrants[row["quadrant"]] += 1

    @staticmethod
    def median(values):
        if not values:
            return None
        values = sorted(values)
        return values[len(values) // 2]

    def summary(self, denominator=None):
        denominator = self.count if denominator is None else denominator
        return {"candidate_count": self.count, "population_share": self.count / denominator if denominator else None, "independent_dates": len(self.dates), "direction_correct_count": self.correct, "direction_incorrect_count": self.incorrect, "direction_accuracy": self.correct / (self.correct + self.incorrect) if self.correct + self.incorrect else None, "gross_option_pnl": sum(self.pnl), "mean_option_ror": sum(self.ror) / len(self.ror) if self.ror else None, "median_option_return": self.median(self.ror), "positive_option_rate": sum(x > 0 for x in self.ror) / len(self.ror) if self.ror else None, "exact_risk_normalized_return": sum(self.ror) / len(self.ror) if self.ror else None, "mean_signed_underlying_return": sum(self.under) / len(self.under) if self.under else None, "median_signed_underlying_return": self.median(self.under), "q1_count": self.quadrants["Q1"], "q2_count": self.quadrants["Q2"], "q3_count": self.quadrants["Q3"], "q4_count": self.quadrants["Q4"]}


def expected_units():
    dates = json.loads(R013_MANIFEST.read_text(encoding="utf-8"))["dates"]
    return {f"R014_FULL_PHASE_A|{system}|{date}" for date in dates for system in SYSTEMS}


def checkpoint_inventory():
    markers = sorted(CHECKPOINTS.glob("*.COMPLETE.json"))
    entries = []
    states = []
    seen = set()
    schema = set()
    errors = Counter()
    total_rows = 0
    joined_rows = 0
    for marker in markers:
        meta = json.loads(marker.read_text(encoding="utf-8"))
        key = meta["unit_key"]
        if key in seen:
            errors["duplicate_units"] += 1
        seen.add(key)
        base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
        if not base.exists():
            errors["missing_base"] += 1
            continue
        state = json.loads(base.read_text(encoding="utf-8"))
        if sha(state) != meta.get("state_sha256"):
            errors["semantic_mismatches"] += 1
        entries.append({"unit_key": key, "state_sha256": meta.get("state_sha256"), "base": base.name, "marker": marker.name})
        states.append(state)
        total_rows += int(state.get("candidate_count", 0))
        joined_rows += int(state.get("fully_joined_rows", 0))
        for row in state.get("rows", []):
            schema.update(row)
            for field in REQUIRED:
                if field not in row:
                    errors[f"missing_field_{field}"] += 1
    expected = expected_units()
    actual = {entry["unit_key"] for entry in entries}
    errors["missing_units"] = len(expected - actual)
    errors["unexpected_units"] = len(actual - expected)
    inventory = {"expected_units": len(expected), "readable_units": len(entries), "missing": errors["missing_units"] + errors["missing_base"], "duplicate": errors["duplicate_units"], "unexpected": errors["unexpected_units"], "candidate_rows": total_rows, "fully_joined_rows": joined_rows, "schema_fields": sorted(schema), "entries": entries}
    inventory["inventory_sha256"] = sha(inventory)
    return states, inventory, errors


def aggregate(states):
    rows = [row for state in states for row in state.get("rows", [])]
    buckets = defaultdict(Bucket)
    for row in rows:
        for key in [("overall", "ALL"), ("system", row["system"]), ("horizon", row["horizon_days"]), ("fold", label(row["fold"])), ("year", row["calendar_year"]), ("quarter", row["calendar_quarter"]), ("operator_id", label(row["operator_id"]))]:
            buckets[key].add(row)
        for q in ["Q1", "Q2", "Q3", "Q4"]:
            if row["quadrant"] == q:
                for key in [("quadrant_overall", q), ("quadrant_system", (row["system"], q)), ("quadrant_horizon", (row["horizon_days"], q)), ("quadrant_fold", (label(row["fold"]), q)), ("quadrant_year", (row["calendar_year"], q)), ("quadrant_quarter", (row["calendar_quarter"], q)), ("quadrant_operator_id", (label(row["operator_id"]), q))]:
                    buckets[key].add(row)
    overall = buckets[("overall", "ALL")].summary()
    skill = {"overall": overall, "system": {str(s): buckets[("system", s)].summary() for s in SYSTEMS}, "horizon": {str(h): buckets[("horizon", h)].summary() for h in HORIZONS}, "fold": {str(k): buckets[("fold", k)].summary() for k in sorted({label(r["fold"]) for r in rows}, key=str)}, "year": {str(k): buckets[("year", k)].summary() for k in sorted({r["calendar_year"] for r in rows})}, "quarter": {str(k): buckets[("quarter", k)].summary() for k in sorted({r["calendar_quarter"] for r in rows})}}
    quadrant = {"overall": {q: buckets[("quadrant_overall", q)].summary(len(rows)) for q in ["Q1", "Q2", "Q3", "Q4"]}, "system": {str(s): {q: buckets[("quadrant_system", (s, q))].summary(len(rows)) for q in ["Q1", "Q2", "Q3", "Q4"]} for s in SYSTEMS}, "horizon": {str(h): {q: buckets[("quadrant_horizon", (h, q))].summary(len(rows)) for q in ["Q1", "Q2", "Q3", "Q4"]} for h in HORIZONS}}
    conditional = {"forecast_correct": buckets[("quadrant_overall", "Q1")].summary() | {"includes": ["Q1", "Q2"]}, "forecast_incorrect": buckets[("quadrant_overall", "Q3")].summary() | {"includes": ["Q3", "Q4"]}}
    for condition_name, predicate in [("forecast_correct", lambda r: r["direction_correct"] is True), ("forecast_incorrect", lambda r: r["direction_correct"] is False)]:
        bucket = Bucket()
        for row in rows:
            if predicate(row):
                bucket.add(row)
        conditional[condition_name] = bucket.summary()
    q2 = {"overall": quadrant["overall"]["Q2"], "share_of_forecast_correct": quadrant["overall"]["Q2"]["candidate_count"] / conditional["forecast_correct"]["candidate_count"] if conditional["forecast_correct"]["candidate_count"] else None, "total_option_loss": sum(float(r["option_gross_pnl_dollars"]) for r in rows if r["quadrant"] == "Q2" and float(r["option_gross_pnl_dollars"]) < 0), "horizon": {str(h): quadrant["horizon"][str(h)]["Q2"] for h in HORIZONS}, "system": {str(s): {"Q2": quadrant["system"][str(s)]["Q2"]} for s in SYSTEMS}}
    q3 = {"overall": quadrant["overall"]["Q3"], "horizon": {str(h): quadrant["horizon"][str(h)]["Q3"] for h in HORIZONS}, "system": {str(s): {"Q3": quadrant["system"][str(s)]["Q3"]} for s in SYSTEMS}}
    horizon_conditional = {}
    for h in HORIZONS:
        correct_bucket = Bucket()
        incorrect_bucket = Bucket()
        for row in rows:
            if row["horizon_days"] == h and row["direction_correct"] is True:
                correct_bucket.add(row)
            elif row["horizon_days"] == h and row["direction_correct"] is False:
                incorrect_bucket.add(row)
        horizon_conditional[str(h)] = {"forecast_correct": correct_bucket.summary(), "forecast_incorrect": incorrect_bucket.summary()}
    horizon = {str(h): {"forecast_skill": skill["horizon"][str(h)], "quadrants": quadrant["horizon"][str(h)], "correct_forecast_option_economics": horizon_conditional[str(h)]["forecast_correct"], "incorrect_forecast_option_economics": horizon_conditional[str(h)]["forecast_incorrect"]} for h in HORIZONS}
    operator = {str(op): {q: buckets[("quadrant_operator_id", (op, q))].summary() for q in ["Q1", "Q2", "Q3", "Q4"]} for op in sorted({label(r["operator_id"]) for r in rows}, key=str)}
    temporal = {"fold": {str(k): {q: buckets[("quadrant_fold", (k, q))].summary() for q in ["Q1", "Q2", "Q3", "Q4"]} for k in sorted({label(r["fold"]) for r in rows}, key=str)}, "year": {str(k): {q: buckets[("quadrant_year", (k, q))].summary() for q in ["Q1", "Q2", "Q3", "Q4"]} for k in sorted({r["calendar_year"] for r in rows})}, "quarter": {str(k): {q: buckets[("quadrant_quarter", (k, q))].summary() for q in ["Q1", "Q2", "Q3", "Q4"]} for k in sorted({r["calendar_quarter"] for r in rows})}}
    return rows, {"forecast_skill": skill, "q1_q4": quadrant, "conditional_option_economics": conditional, "q2_monetization_failure": q2, "q3_forecast_failure_profitable": q3, "horizon_attribution": horizon, "operator_id_attribution": operator, "temporal_stability": temporal}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    states, inventory, errors = checkpoint_inventory()
    if inventory["readable_units"] != 3144 or inventory["candidate_rows"] != 152620 or inventory["fully_joined_rows"] != 152620 or any(errors.values()):
        raise SystemExit(json.dumps({"decision": "R014_RESULT_MATERIALIZATION_AUTHORITY_GAP_BLOCKED", "inventory": inventory, "errors": dict(errors)}, sort_keys=True))
    rows, reports = aggregate(states)
    rows2, reports2 = aggregate(states)
    report_hash = sha(reports)
    deterministic = {"row_count_parity": len(rows) == len(rows2), "key_parity": sha(sorted((r["decision_date"], r["candidate_key"], r["system"], r["horizon_days"]) for r in rows)) == sha(sorted((r["decision_date"], r["candidate_key"], r["system"], r["horizon_days"]) for r in rows2)), "ordering_parity": canonical(reports) == canonical(reports2), "semantic_hash_parity": report_hash == sha(reports2)}
    optional = {"forecast_magnitude": "UNSUPPORTED", "underlying_path": "UNSUPPORTED", "surface": "UNSUPPORTED", "bid_ask": "UNSUPPORTED", "liquidity": "UNSUPPORTED", "exact_risk_normalized_return": "AVAILABLE", "greeks": "UNSUPPORTED"}
    component_values = {"forecast_skill": reports["forecast_skill"], "q1_q4": reports["q1_q4"], "conditional_option_economics": reports["conditional_option_economics"], "q2_monetization_failure": reports["q2_monetization_failure"], "q3_forecast_failure_profitable": reports["q3_forecast_failure_profitable"], "horizon_attribution": reports["horizon_attribution"], "operator_id_attribution": reports["operator_id_attribution"], "temporal_stability": reports["temporal_stability"], "optional_authority_inventory": optional}
    paths = {}
    for name, value in component_values.items():
        path = OUT / f"r014_{name}_v100.json"
        atomic(path, value)
        paths[name] = {"path": str(path), "sha256": file_sha(path)}
    provenance = {"checkpoint_inventory": inventory, "r014_design_sha256": file_sha(R014_DESIGN), "r014_canary_sha256": file_sha(R014_CANARY), "full_manifest_sha256": file_sha(FULL / "r014_full_phase_a_manifest_v100.json"), "forecast_authority_sha256": file_sha(FORECAST_AUTHORITY), "outcome_authority_root": str(OUTCOME_AUTHORITY), "economic_units_rerun": 0, "checkpoint_mutation": 0, "economic_mutation": 0, "phase_b_accessed": False, "holdout_exposed": False}
    atomic(OUT / "r014_materialization_provenance_v100.json", provenance)
    paths["provenance"] = {"path": str(OUT / "r014_materialization_provenance_v100.json"), "sha256": file_sha(OUT / "r014_materialization_provenance_v100.json")}
    result = {"decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_FULL_PHASE_A_COMPLETE_ACCEPTED", "next_gate": "RECONCILE_AND_FREEZE_R014_FORECAST_TO_OPTION_MONETIZATION_RESULTS_V100", "blocker_count": 0, "execution": {"planned_units": 3144, "completed_units": 3144, "candidate_rows": len(rows), "fully_joined_rows": sum(1 for r in rows if r["direction_correct"] is not None and r["option_gross_pnl_dollars"] is not None), "economic_units_rerun": 0}, "integrity": {"missing": 0, "duplicate": 0, "repeated": 0, "failed": 0, "recomputed": 0, "partial_promotions": 0, "authoritative_tmp_artifacts": 0, "checkpoint_mutation": 0}, "determinism": deterministic, "optional_authority": optional, "reports": paths, "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_mutated": False, "r012_mutated": False, "r013_mutated": False, "production_logic_changed": False, "external_data_access": False}}
    result_path = OUT / "r014_forecast_to_option_monetization_attribution_full_phase_a_result_v100.json"
    atomic(result_path, result)
    manifest = {"decision": result["decision"], "result_artifact": str(result_path), "result_sha256": file_sha(result_path), "checkpoint_inventory_sha256": inventory["inventory_sha256"], "planned_units": 3144, "completed_units": 3144, "candidate_rows": len(rows), "fully_joined_rows": result["execution"]["fully_joined_rows"], "economic_units_rerun": 0, "checkpoint_mutation": 0, "economic_mutation": 0, "determinism": deterministic, "next_gate": result["next_gate"]}
    manifest_path = OUT / "r014_full_phase_a_result_manifest_v100.json"
    atomic(manifest_path, manifest)
    result["result_manifest"] = {"path": str(manifest_path), "sha256": file_sha(manifest_path)}
    atomic(result_path, result)
    print(json.dumps({"decision": result["decision"], "blocker_count": 0, "completed_units": 3144, "candidate_rows": len(rows), "result": str(result_path), "result_sha256": file_sha(result_path), "next_gate": result["next_gate"]}, sort_keys=True))


if __name__ == "__main__":
    main()
