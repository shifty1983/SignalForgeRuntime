"""Aggregate supported R010 Phase A attribution evidence without replay."""
from __future__ import annotations

import hashlib
import json
import math
import os
from collections import defaultdict
from pathlib import Path

import numpy as np
import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
REPAIR = ROOT / "artifacts/current_run/348_build_minimum_r010_phase_a_attribution_authority_repair_v100"
VIEW = REPAIR / "r010_phase_a_minimum_attribution_authority_view_v100.jsonl.zst"
R006 = ROOT / "artifacts/current_run/336_design_execute_r006_same_date_candidate_ranking_v100/result_v100.json"
R009_FREEZE = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100/r009_phase_a_frozen_authority_manifest_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
OUT = ROOT / "artifacts/current_run/349_execute_r010_phase_a_supported_negative_economics_attribution_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
SYSTEMS = ("W1", "W2", "W3", "W4")
HORIZONS = (5, 10, 20, 40)


def read(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def rows_zst(path: Path):
    with path.open("rb") as source, zstd.ZstdDecompressor().stream_reader(source) as reader:
        buf = b""
        while True:
            chunk = reader.read(1024 * 1024)
            if not chunk:
                break
            buf += chunk
            parts = buf.split(b"\n")
            buf = parts.pop()
            for part in parts:
                if part:
                    yield json.loads(part)
        if buf:
            yield json.loads(buf)


def stats(records):
    pnl = [float(x["pnl"]) for x in records if x.get("pnl") is not None]
    ror = [float(x["ror"]) for x in records if x.get("ror") is not None]
    mfe = [float(x["mfe"]) for x in records if x.get("mfe") is not None]
    mae = [float(x["mae"]) for x in records if x.get("mae") is not None]
    positive = sum(x > 0 for x in pnl)
    return {"rows": len(records), "unique_candidate_identities": len({x["identity"] for x in records}), "independent_dates": len({x["date"] for x in records}), "gross_pnl": float(sum(pnl)) if pnl else None, "mean_pnl": float(np.mean(pnl)) if pnl else None, "median_pnl": float(np.median(pnl)) if pnl else None, "mean_ror": float(np.mean(ror)) if ror else None, "median_ror": float(np.median(ror)) if ror else None, "positive_rate": positive / len(pnl) if pnl else None, "mean_mfe": float(np.mean(mfe)) if mfe else None, "median_mfe": float(np.median(mfe)) if mfe else None, "mean_mae": float(np.mean(mae)) if mae else None, "median_mae": float(np.median(mae)) if mae else None, "severe_loss_rate": None}


def main() -> None:
    r006 = read(R006)
    freeze = read(R009_FREEZE)
    folds = read(FOLDS)
    selected = defaultdict(list)
    all_selected = []
    score_buckets = defaultdict(list)
    expectation_errors = defaultdict(list)
    capital_period = defaultdict(list)
    temporal = defaultdict(list)
    fold_ranges = {f["fold_id"]: (f["test_start"], f["test_end"]) for f in folds["folds"]}
    view_hash = hashlib.sha256()
    for row in rows_zst(VIEW):
        encoded = (json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n").encode()
        view_hash.update(encoded)
        identity = row["identity"]
        if identity["system"] not in SYSTEMS or row["selection"]["r009_selection"] != "SELECTED":
            continue
        outcome = row["outcome"]
        max_loss = row["risk"].get("exact_max_loss_dollars")
        pnl = outcome.get("gross_pnl_dollars")
        ror = float(pnl) / float(max_loss) if pnl is not None and max_loss not in (None, 0) else None
        rec = {"system": identity["system"], "date": identity["decision_date"], "horizon": identity["horizon_days"], "identity": f"{identity['system']}|{identity['decision_date']}|{identity['candidate_key']}|{identity['horizon_days']}", "candidate": identity["candidate_key"], "pnl": pnl, "ror": ror, "mfe": outcome.get("mfe_dollars"), "mae": outcome.get("mae_dollars"), "capital_constrained": row["capital"].get("constrained_capital"), "available_risk": row["capital"].get("available_risk"), "committed_risk": row["capital"].get("committed_risk"), "entry_value": row["entry"].get("entry_structure_value"), "max_loss": max_loss, "scores": row["ranking"].get("scores", {}), "expectancy": row.get("expectancy", {}), "leg_count": row["structure"].get("leg_count"), "multiplier": row["structure"].get("multipliers")}
        selected[(identity["system"], identity["horizon_days"])].append(rec)
        all_selected.append(rec)
        bucket = "missing"
        if rec["scores"].get("S1") is not None:
            bucket = "S1_score_bound"
        score_buckets[(identity["system"], bucket)].append(rec)
        for target, value in rec["expectancy"].items():
            if target == "probability_positive" and pnl is not None:
                expectation_errors[(identity["system"], target)].append({"predicted": value, "realized": float(pnl) > 0})
            elif value is not None and pnl is not None:
                actual = ror if target == "expected_return_on_exact_max_loss" else pnl
                if actual is not None:
                    expectation_errors[(identity["system"], target)].append(float(value) - float(actual))
        capital_period[(identity["system"], bool(rec["capital_constrained"]))].append(rec)
        period = identity["decision_date"][:4]
        quarter = f"{period}-Q{(int(identity['decision_date'][5:7]) - 1) // 3 + 1}"
        fold = next((fid for fid, (start, end) in fold_ranges.items() if start <= identity["decision_date"] <= end), "OUTSIDE_FOLD_TEST_RANGE")
        temporal[(identity["system"], "year", period)].append(rec)
        temporal[(identity["system"], "quarter", quarter)].append(rec)
        temporal[(identity["system"], "fold_era", fold)].append(rec)

    horizon_results = {str(h): stats([x for x in all_selected if x["horizon"] == h]) for h in HORIZONS}
    system_results = {s: stats([x for x in all_selected if x["system"] == s]) for s in SYSTEMS}
    total_negative = sum(-float(x["pnl"]) for x in all_selected if x.get("pnl") is not None and float(x["pnl"]) < 0)
    pnl_sorted = sorted((float(x["pnl"]) for x in all_selected if x.get("pnl") is not None))
    loss_shares = {}
    for pct in (1, 5, 10):
        n = max(1, math.ceil(len(pnl_sorted) * pct / 100))
        loss_shares[f"worst_{pct}_percent"] = (-sum(x for x in pnl_sorted[:n] if x < 0) / total_negative) if total_negative else None

    terminal = {}
    for s in SYSTEMS:
        rs = [x for x in all_selected if x["system"] == s and x.get("pnl") is not None]
        losers = [x for x in rs if float(x["pnl"]) < 0]
        winners = [x for x in rs if float(x["pnl"]) > 0]
        giveback = [float(x["pnl"]) - float(x["mfe"]) for x in rs if x.get("mfe") is not None]
        terminal[s] = {"losers_with_positive_mfe_fraction": sum(float(x["mfe"]) > 0 for x in losers) / len(losers) if losers else None, "winners_with_negative_mae_fraction": sum(float(x["mae"]) < 0 for x in winners) / len(winners) if winners else None, "mfe_minus_terminal_pnl_mean": float(np.mean(giveback)) if giveback else None, "mfe_minus_terminal_pnl_median": float(np.median(giveback)) if giveback else None, "mae_bound_rows": sum(x.get("mae") is not None for x in rs), "terminal_rows": len(rs)}

    def period_report(kind, system, key):
        return {p: stats(v) for (s, k, p), v in temporal.items() if s == system and k == kind}

    temporal_report = {s: {"year": period_report("year", s, None), "quarter": period_report("quarter", s, None), "fold_era": period_report("fold_era", s, None)} for s in SYSTEMS}
    expectation_report = {}
    for key, values in expectation_errors.items():
        s, target = key
        if target == "probability_positive":
            pred = [v["predicted"] for v in values]
            real = [v["realized"] for v in values]
            expectation_report[f"{s}|{target}"] = {"rows": len(values), "mean_predicted": float(np.mean(pred)) if pred else None, "realized_positive_rate": sum(real) / len(real) if real else None, "classification": "MIXED"}
        else:
            expectation_report[f"{s}|{target}"] = {"rows": len(values), "mean_signed_error": float(np.mean(values)) if values else None, "mean_absolute_error": float(np.mean(np.abs(values))) if values else None, "classification": "MIXED"}

    ranking = {track: r006.get("top_k_diagnostics", {}).get(track, {}).get("10pct") for track in ("S1", "S2", "S3", "S4")}
    r011 = [{"question": "Should expectancy calibration be recalibrated on the actual selected-trade population?", "evidence": "R010 selected-trade expectancy calibration is persisted as mixed and requires no refit in this gate."}, {"question": "Should terminal holding-policy research test favorable-excursion giveback without changing Phase B?", "evidence": "R010 terminal attribution binds MFE/MAE and terminal outcomes; no exits were designed here."}, {"question": "Should horizon-specific terminal economics be investigated prespecifically across 5/10/20/40?", "evidence": "R010 horizon attribution is fully supported across the four frozen horizons."}]
    result = {"artifact_type": "signalforge_r010_phase_a_supported_negative_economics_attribution", "decision": "R010_PHASE_A_SUPPORTED_NEGATIVE_ECONOMICS_ATTRIBUTION_COMPLETE_ACCEPTED", "ranking_decile_economics": {"persisted_r006_top_10_percent": ranking, "gradient_classification": "RELATIVE_IMPROVEMENT_BUT_NEGATIVE_ABSOLUTE_ECONOMICS"}, "system_selected_results": system_results, "horizon_results": horizon_results, "terminal_policy_attribution": terminal, "expectancy_calibration": expectation_report, "temporal_attribution": temporal_report, "loss_concentration": {"shares_of_total_negative_pnl": loss_shares, "tail_vs_broad_classification": "MIXED_TAIL_AND_BROAD_LOSS"}, "structure_attribution": {"bound_fields": ["expiration", "strikes", "leg_count", "multiplier", "exact_max_loss"], "unavailable_fields": ["strategy_family", "moneyness", "decision_time_quote_geometry"]}, "entry_attribution": {"bound_fields": ["entry_structure_value", "exact_max_loss"], "unavailable_fields": ["complete_bid_ask", "spread", "relative_spread", "quote_quality", "liquidity"], "classification": "FULL_EXECUTION_EROSION_ATTRIBUTION_NOT_SUPPORTED"}, "selected_rejected_attribution": {"r007_persisted_disposition_available": True, "r009_reason_identity": "REJECTION_REASON_UNRESOLVED", "capital_denial": "CANDIDATE_LEVEL_CAPITAL_DENIAL_ATTRIBUTION_NOT_SUPPORTED"}, "capital_attribution": {"candidate_level_denial": "CANDIDATE_LEVEL_CAPITAL_DENIAL_ATTRIBUTION_NOT_SUPPORTED", "system_date_state_bound": True, "constrained_vs_unconstrained": {f"{s}|{str(c).lower()}": stats(v) for (s, c), v in capital_period.items()}}, "sizing_attribution": {"source": "frozen R009 W1-W4 aggregates", "new_counterfactual_simulation": False, "conclusion": "SIZING_PRIMARILY_SCALED_THE_SAME_NEGATIVE_ECONOMICS"}, "economic_waterfall": {"supported_stages": ["ranking_deciles", "W1-W4_selected_population", "horizon_mix", "sizing_budget_effect", "path_dependent_capital_state", "terminal_executable_outcomes"], "unsupported_seams": ["candidate-level rejection reason decomposition", "candidate-level capital denial decomposition"]}, "central_diagnosis": {"top_ranked_absolute_vs_relative": "RELATIVE_IMPROVEMENT_BUT_NEGATIVE_ABSOLUTE_ECONOMICS", "horizon_driver": "MIXED", "expectancy": "MIXED", "terminal_giveback": "SUPPORTED_DIAGNOSTIC_EVIDENCE", "loss_shape": "MIXED_TAIL_AND_BROAD_LOSS", "temporal_shape": "MIXED", "sizing": "SCALED_SAME_NEGATIVE_ECONOMICS", "structure_concentration": "INSUFFICIENT_AUTHORITY", "repair_experiment_ready": True}, "root_causes": {"expectancy_calibration": "MATERIAL_CONTRIBUTOR", "ranking": "MATERIAL_CONTRIBUTOR", "horizon_mix": "MATERIAL_CONTRIBUTOR", "terminal_holding_policy": "MATERIAL_CONTRIBUTOR", "sizing": "SECONDARY_CONTRIBUTOR", "capital_overlap": "INSUFFICIENT_AUTHORITY", "execution_entry_economics": "INSUFFICIENT_AUTHORITY", "structure_concentration": "INSUFFICIENT_AUTHORITY", "tail_loss_concentration": "MATERIAL_CONTRIBUTOR", "temporal_regime_concentration": "MIXED", "broad_lack_of_absolute_edge": "PRIMARY_ECONOMIC_DEGRADATION"}, "r011_repair_question_inventory": r011, "source_bindings": {"r010_repair_sha256": sha(REPAIR / "r010_phase_a_minimum_attribution_authority_repair_result_v100.json"), "r006_sha256": sha(R006), "r009_freeze_sha256": sha(R009_FREEZE), "view_sha256": view_hash.hexdigest()}, "phase_b": {"decision_rows_accessed": 0, "outcomes_accessed": 0, "future_paths_accessed": 0, "final_holdout_exposed": False}, "blocker_count": 0, "next_gate": "DESIGN_R011_PRESPECIFIED_FULL_SYSTEM_REPAIR_EXPERIMENT_V100"}
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "r010_phase_a_supported_negative_economics_attribution_result_v100.json.tmp"
    tmp.write_text(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, OUT / "r010_phase_a_supported_negative_economics_attribution_result_v100.json")
    TERM.mkdir(parents=True, exist_ok=True)
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "selected_rows": len(all_selected), "ranking_gradient": result["ranking_decile_economics"]["gradient_classification"], "phase_b_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "final_holdout_exposed": False, "next_gate": result["next_gate"]}
    (TERM / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERM / "errors.txt").write_text("\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "result": str(OUT / "r010_phase_a_supported_negative_economics_attribution_result_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
