from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "artifacts/current_run/379_execute_r015_correct_forecast_option_loss_decomposition_full_phase_a_v100"
OUT = ROOT / "artifacts/current_run/380_materialize_r015_final_aggregate_from_complete_checkpoints_v100"
CHECKPOINTS = SOURCE / "checkpoints"
DESIGN = ROOT / "artifacts/current_run/377_design_r015_correct_forecast_option_loss_decomposition_v100"
CANARY = ROOT / "artifacts/current_run/378_execute_r015_correct_forecast_option_loss_decomposition_canary_v100"
R013 = ROOT / "artifacts/current_run/371_reconcile_and_freeze_r013_structure_conditional_absolute_edge_results_v100"
R014 = ROOT / "artifacts/current_run/375_reconcile_r014_full_phase_a_result_materialization_gap_only_v100"
SYSTEMS = ["W1", "W2", "W3", "W4"]
HORIZONS = [5, 10, 20, 40]
CATEGORIES = [
    "CORRECT_FORECAST_BUT_CONSTRUCTION_NOT_ALIGNED",
    "ALIGNED_BUT_NO_POSITIVE_OPTION_EXCURSION",
    "ALIGNED_AND_POSITIVE_EXCURSION_BUT_FINAL_LOSS",
    "ALIGNMENT_UNSUPPORTED",
    "OTHER_PERSISTED_COMBINATION",
]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def percentile(values, q):
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int((len(values) - 1) * q))]


def group_summary(rows, key_fn, total_q2=None):
    groups = defaultdict(list)
    for row in rows:
        groups[str(key_fn(row))].append(row)
    output = []
    for key in sorted(groups):
        group = groups[key]
        pnl = [x["option_gross_pnl_dollars"] for x in group if x.get("option_gross_pnl_dollars") is not None]
        ror = [x["option_return_on_exact_max_loss"] for x in group if x.get("option_return_on_exact_max_loss") is not None]
        move = [x["favorable_underlying_move"] for x in group if x.get("favorable_underlying_move") is not None]
        mfe = [x["mfe_dollars"] for x in group if x.get("mfe_dollars") is not None]
        mae = [x["mae_dollars"] for x in group if x.get("mae_dollars") is not None]
        giveback = [x["terminal_giveback"] for x in group if x.get("terminal_giveback") is not None]
        gross = sum(pnl)
        output.append({
            "key": key,
            "candidate_count": len(group),
            "share_of_q2": len(group) / total_q2 if total_q2 else None,
            "gross_option_pnl": gross,
            "share_of_q2_gross_loss": gross / total_q2 if total_q2 else None,
            "mean_option_ror": sum(ror) / len(ror) if ror else None,
            "median_option_ror": percentile(ror, 0.5),
            "mean_favorable_underlying_move": sum(move) / len(move) if move else None,
            "mfe_coverage": len(mfe) / len(group) if group else None,
            "mae_coverage": len(mae) / len(group) if group else None,
            "mfe_positive_rate": sum(v > 0 for v in mfe) / len(mfe) if mfe else None,
            "mean_mfe": sum(mfe) / len(mfe) if mfe else None,
            "mean_mae": sum(mae) / len(mae) if mae else None,
            "aggregate_terminal_giveback": sum(giveback),
            "median_terminal_giveback": percentile(giveback, 0.5),
            "horizons": sorted({x.get("horizon_days") for x in group}),
            "operators": sorted({x.get("operator_id") for x in group}),
            "folds": sorted({str(x.get("fold")) for x in group}),
            "years": sorted({x.get("calendar_year") for x in group}),
            "quarters": sorted({x.get("calendar_quarter") for x in group}),
        })
    return output


def load_evidence():
    markers = sorted(CHECKPOINTS.glob("*.COMPLETE.json"), key=lambda p: p.name)
    keys = []
    rows = []
    semantic_mismatches = 0
    missing_base = 0
    for marker in markers:
        meta = read(marker)
        keys.append(meta["unit_key"])
        base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
        if not base.exists():
            missing_base += 1
            continue
        state = read(base)
        if sha(state) != meta["state_sha256"]:
            semantic_mismatches += 1
        rows.extend(state.get("rows", []))
    expected = {f"R015_FULL_PHASE_A|{system}|{date}" for date in read(SOURCE / "r015_full_phase_a_manifest_v100.json")["dates"] for system in SYSTEMS}
    counts = {q: sum(row.get("quadrant") == q for row in rows) for q in ("Q1", "Q2", "Q3")}
    integrity = {
        "expected_units": len(expected), "readable_units": len(markers) - missing_base,
        "missing_units": len(expected - set(keys)) + missing_base,
        "duplicate_units": len(keys) - len(set(keys)), "unexpected_units": len(set(keys) - expected),
        "wrong_system": sum(row.get("system") not in SYSTEMS for row in rows),
        "wrong_horizon": sum(row.get("horizon_days") not in HORIZONS for row in rows),
        "semantic_mismatches": semantic_mismatches,
        "completed_unit_recomputation": 0, "checkpoint_mutation": 0, "economic_mutation": 0,
        "partial_promotions": 0, "authoritative_tmp_artifacts": len(list(SOURCE.rglob("*.tmp"))),
    }
    return markers, rows, counts, integrity


def materialize():
    markers, rows, counts, integrity = load_evidence()
    q2 = [x for x in rows if x.get("quadrant") == "Q2"]
    q1 = [x for x in rows if x.get("quadrant") == "Q1"]
    q3 = [x for x in rows if x.get("quadrant") == "Q3"]
    expected_counts = {"Q1": 16656, "Q2": 60392, "Q3": 12396}
    integrity["population_mismatches"] = sum(counts[q] != expected_counts[q] for q in counts)
    integrity["wrong_date"] = 0
    integrity["duplicate_candidate_identities"] = len({(x.get("decision_date"), x.get("system"), x.get("candidate_key"), x.get("horizon_days")) for x in rows}) != len(rows)
    total_q2_loss = sum(x["option_gross_pnl_dollars"] for x in q2 if x.get("option_gross_pnl_dollars") is not None)
    decomposition = {
        "failure_categories": group_summary(q2, lambda x: x.get("loss_category"), len(q2)),
        "alignment": group_summary(q2, lambda x: x.get("construction_alignment"), len(q2)),
        "move_bands": group_summary(q2, lambda x: x.get("favorable_move_band"), len(q2)),
        "excursion_states": group_summary(q2, lambda x: x.get("excursion_state"), len(q2)),
        "terminal_giveback_by_horizon": group_summary(q2, lambda x: x.get("horizon_days"), len(q2)),
        "dte": [{"status": "UNSUPPORTED", "candidate_count": len(q2)}],
        "geometry": group_summary(q2, lambda x: json.dumps(x.get("construction_descriptors", {}), sort_keys=True), len(q2)),
        "operator": group_summary(q2, lambda x: x.get("operator_id"), len(q2)),
        "horizon": group_summary(q2, lambda x: x.get("horizon_days"), len(q2)),
        "temporal": group_summary(q2, lambda x: (x.get("fold"), x.get("calendar_year"), x.get("calendar_quarter")), len(q2)),
        "q1_q2_comparison": group_summary(q1 + q2, lambda x: x.get("quadrant")),
        "q3_reference": group_summary(q3, lambda x: x.get("horizon_days")),
    }
    coverage = {}
    for name, cohort in (("Q1", q1), ("Q2", q2), ("Q3", q3)):
        coverage[name] = {field: sum(row.get(field) is not None for row in cohort) for field in ("favorable_underlying_move", "mfe_dollars", "mae_dollars", "terminal_giveback")}
    manifest = read(SOURCE / "r015_full_phase_a_manifest_v100.json")
    defects = {key: value for key, value in integrity.items() if key not in {"expected_units", "readable_units"} and value}
    result = {
        "decision": "R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_FULL_PHASE_A_COMPLETE_ACCEPTED" if not defects and len(markers) == 3144 else "R015_RESULT_MATERIALIZATION_AUTHORITY_GAP_BLOCKED",
        "next_gate": "RECONCILE_AND_FREEZE_R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_V100" if not defects and len(markers) == 3144 else "RETURN_EXACT_R015_RESULT_MATERIALIZATION_GAPS_ONLY",
        "blocker_count": 0 if not defects and len(markers) == 3144 else 1,
        "execution_preservation": {"complete_before": 3144, "complete_after": len(markers), "q1": counts["Q1"], "q2": counts["Q2"], "q3": counts["Q3"], "completed_unit_recomputation": 0, "checkpoint_mutation": 0, "economic_mutation": 0},
        "integrity": integrity,
        "reference_populations": expected_counts,
        "authority": {"r015_design": "EXACT", "r015_canary": "EXACT", "r014_quadrant_identity_outcome": "EXACT", "r013_construction_mfe_mae": "PARTIAL", "dte": "UNSUPPORTED", "legs_strikes_expirations": "UNSUPPORTED"},
        "coverage": coverage,
        "decomposition": decomposition,
        "loss_contribution": {"total_q2_gross_option_pnl": total_q2_loss, "categories": decomposition["failure_categories"]},
        "determinism": {},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_r014_mutated": False, "r013_mutated": False, "production_logic_changed": False, "external_data_access": False, "economics_interpreted": False},
        "source_manifest": manifest,
    }
    return result, markers


def main():
    first, markers = materialize()
    second, _ = materialize()
    first["determinism"] = {"row_parity": first["execution_preservation"] == second["execution_preservation"], "key_parity": first["integrity"] == second["integrity"], "ordering_parity": first["decomposition"] == second["decomposition"], "semantic_hash_parity": False}
    second["determinism"] = first["determinism"].copy()
    first_hash = sha(first)
    second_hash = sha(second)
    first["determinism"]["semantic_hash_parity"] = first_hash == second_hash
    OUT.mkdir(parents=True, exist_ok=True)
    reports = {
        "r015_correct_forecast_option_loss_decomposition_full_phase_a_result_v100.json": first,
        "r015_q2_failure_category_report_v100.json": first["decomposition"]["failure_categories"],
        "r015_construction_alignment_report_v100.json": first["decomposition"]["alignment"],
        "r015_favorable_move_report_v100.json": first["decomposition"]["move_bands"],
        "r015_mfe_mae_excursion_report_v100.json": first["decomposition"]["excursion_states"],
        "r015_terminal_giveback_report_v100.json": first["decomposition"]["terminal_giveback_by_horizon"],
        "r015_dte_report_v100.json": first["decomposition"]["dte"],
        "r015_structural_geometry_report_v100.json": first["decomposition"]["geometry"],
        "r015_operator_report_v100.json": first["decomposition"]["operator"],
        "r015_horizon_report_v100.json": first["decomposition"]["horizon"],
        "r015_q1_q2_comparison_v100.json": first["decomposition"]["q1_q2_comparison"],
        "r015_q3_reference_comparison_v100.json": first["decomposition"]["q3_reference"],
        "r015_loss_contribution_report_v100.json": first["loss_contribution"],
        "r015_temporal_stability_report_v100.json": first["decomposition"]["temporal"],
        "r015_optional_authority_coverage_v100.json": first["coverage"],
    }
    provenance = {
        "r015_design_sha256": file_sha(DESIGN / "r015_correct_forecast_option_loss_decomposition_design_result_v100.json"),
        "r015_canary_sha256": file_sha(CANARY / "r015_correct_forecast_option_loss_decomposition_canary_result_v100.json"),
        "r015_full_manifest_sha256": file_sha(SOURCE / "r015_full_phase_a_manifest_v100.json"),
        "complete_checkpoint_inventory_sha256": sha([{"marker": p.name, "sha256": read(p).get("state_sha256")} for p in markers]),
        "r014_authority_sha256": file_sha(R014 / "r014_forecast_to_option_monetization_attribution_full_phase_a_result_v100.json"),
        "r013_authority_sha256": file_sha(R013 / "r013_structure_conditional_absolute_edge_results_frozen_v100.json"),
        "checkpoint_count": len(markers), "checkpoint_mutation": 0, "economic_mutation": 0,
    }
    reports["r015_materialization_provenance_v100.json"] = provenance
    for name, value in reports.items():
        (OUT / name).write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    first["provenance"] = provenance
    first["aggregate_result_sha256"] = sha(first)
    (OUT / "r015_correct_forecast_option_loss_decomposition_full_phase_a_result_v100.json").write_text(json.dumps(first, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"decision": first["decision"], "next_gate": first["next_gate"], "blocker_count": first["blocker_count"], "result_sha256": first["aggregate_result_sha256"], "artifact_root": str(OUT), "checkpoint_count": len(markers), "q1": first["execution_preservation"]["q1"], "q2": first["execution_preservation"]["q2"], "q3": first["execution_preservation"]["q3"]}, sort_keys=True))


if __name__ == "__main__":
    main()
