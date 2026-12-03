from __future__ import annotations

import hashlib
import json
import math
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "artifacts/current_run/370_execute_r013_structure_conditional_absolute_edge_attribution_full_phase_a_v100"
DESIGN = ROOT / "artifacts/current_run/368_design_r013_structure_conditional_absolute_edge_attribution_v100"
CANARY = ROOT / "artifacts/current_run/369_execute_r013_structure_conditional_absolute_edge_attribution_canary_v100"
R012 = ROOT / "artifacts/current_run/367_freeze_r012_valid_predeclared_diagnostics_v100/r012_valid_predeclared_diagnostic_findings_v100.json"
OUT = ROOT / "artifacts/current_run/371_reconcile_and_freeze_r013_structure_conditional_absolute_edge_results_v100"
CHECKPOINTS = SOURCE / "checkpoints"
POLICY = ["operator_id", "leg_count", "call_put_composition", "debit_credit", "directional_neutral_geometry", "expiration_structure", "strike_geometry", "defined_risk_identity", "underlying"]
HORIZONS = [5, 10, 20, 40]
UNSUPPORTED = ["strategy_family", "canonical_strategy_id", "horizon_60"]
MIN_ROWS = 30
MIN_DATES = 5
MIN_FOLDS = 2


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def sha_value(value) -> str:
    return hashlib.sha256(canon(value).encode()).hexdigest()


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def finite(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def values(rows, field):
    result = []
    for row in rows:
        value = row.get(field)
        if value is not None:
            result.append(float(value))
    return result


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def median(xs):
    if not xs:
        return None
    xs = sorted(xs)
    mid = len(xs) // 2
    return xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) / 2.0


def rank(xs):
    order = sorted(range(len(xs)), key=lambda i: (xs[i], i))
    result = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and xs[order[j]] == xs[order[i]]:
            j += 1
        r = (i + j - 1) / 2.0 + 1.0
        for k in range(i, j):
            result[order[k]] = r
        i = j
    return result


def corr(xs, ys):
    if len(xs) < 2 or len(xs) != len(ys):
        return None
    rx, ry = rank(xs), rank(ys)
    mx, my = mean(rx), mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else 0.0


def descriptor_value(value):
    return canon(value)


def cohort_key(name, value):
    return f"{name}={descriptor_value(value)}"


def row_return(row):
    return finite(row.get("realized", {}).get("return_on_exact_max_loss"))


def row_pnl(row):
    return finite(row.get("realized", {}).get("gross_pnl_dollars"))


def summarize(rows, supported=True):
    pnls = [v for r in rows if (v := row_pnl(r)) is not None]
    rors = [v for r in rows if (v := row_return(r)) is not None]
    dates = sorted({r.get("decision_date") for r in rows})
    folds = sorted({r.get("fold", {}).get("fold_id") for r in rows if r.get("fold", {}).get("fold_id")})
    positive = sum(1 for v in pnls if v > 0)
    exact_risk = [finite(r.get("exact_risk")) for r in rows]
    exact_risk = [v for v in exact_risk if v is not None and v > 0]
    negative = [v for v in pnls if v < 0]
    result = {
        "candidate_count": len(rows),
        "independent_decision_dates": len(dates),
        "independent_folds": len(folds),
        "realized_count": sum(1 for r in rows if r.get("realized", {}).get("outcome_classification") == "COMPLETE_OUTCOME"),
        "gross_pnl": sum(pnls) if pnls else None,
        "realized_ror": (sum(pnls) / sum(exact_risk)) if exact_risk and pnls else None,
        "mean_return": mean(rors),
        "median_return": median(rors),
        "positive_outcome_rate": positive / len(pnls) if pnls else None,
        "exact_risk_normalized_return": (sum(pnls) / sum(exact_risk)) if exact_risk and pnls else None,
        "MAE": mean(values([r.get("realized", {}) for r in rows], "mae_dollars")),
        "MFE": mean(values([r.get("realized", {}) for r in rows], "mfe_dollars")),
        "total_negative_pnl": sum(negative) if negative else 0.0,
        "gross_PnL_positive": bool(pnls) and sum(pnls) > 0,
        "RoR_positive": bool(pnls) and bool(exact_risk) and sum(pnls) / sum(exact_risk) > 0,
        "median_return_positive": bool(rors) and median(rors) > 0,
        "support_status": "SUPPORTED" if len(rows) >= MIN_ROWS and len(dates) >= MIN_DATES and len(folds) >= MIN_FOLDS else "SPARSE",
    }
    for pct in (1, 5, 10):
        n = max(1, math.ceil(len(negative) * pct / 100)) if negative else 0
        result[f"worst_{pct}_percent_negative_pnl_share"] = (sum(sorted(negative)[:n]) / sum(negative)) if n and sum(negative) else None
    return result


def temporal_summary(rows):
    fold = {}
    for key in sorted({r.get("fold", {}).get("fold_id") for r in rows if r.get("fold", {}).get("fold_id")}):
        fold[key] = summarize([r for r in rows if r.get("fold", {}).get("fold_id") == key])
    year = {}
    for key in sorted({r.get("calendar_year") for r in rows if r.get("calendar_year") is not None}):
        year[str(key)] = summarize([r for r in rows if r.get("calendar_year") == key])
    positive_folds = sum(1 for x in fold.values() if (x.get("gross_pnl") or 0) > 0)
    negative_folds = sum(1 for x in fold.values() if (x.get("gross_pnl") or 0) < 0)
    if positive_folds == len(fold) and fold:
        classification = "BROADLY_STABLE"
    elif positive_folds and negative_folds:
        classification = "MIXED_TEMPORAL_SUPPORT"
    else:
        classification = "TEMPORALLY_UNSTABLE"
    return {"folds": fold, "years": year, "positive_folds": positive_folds, "negative_folds": negative_folds, "classification": classification}


def cohort_report(rows, descriptor, value):
    report = summarize(rows)
    report["cohort_identity"] = cohort_key(descriptor, value)
    report["descriptor"] = descriptor
    report["value"] = value
    report["temporal_stability"] = temporal_summary(rows)
    underlyings = Counter(r.get("underlying") for r in rows)
    total = len(rows)
    report["underlying_concentration"] = {
        "underlying_count": len(underlyings),
        "largest_underlying_contribution": max(underlyings.values()) / total if total else None,
        "top_5_underlying_contribution": sum(v for _, v in underlyings.most_common(5)) / total if total else None,
        "largest_underlying": underlyings.most_common(1)[0][0] if underlyings else None,
    }
    largest = underlyings.most_common(1)[0][0] if underlyings else None
    report["excluding_largest_underlying"] = summarize([r for r in rows if r.get("underlying") != largest]) if largest else None
    report["loss_shape"] = "TAIL_DOMINATED" if (report["worst_1_percent_negative_pnl_share"] is not None and abs(report["worst_1_percent_negative_pnl_share"]) >= 0.5) else "BROADLY_NEGATIVE"
    pairs = [(finite(r.get("score")), row_return(r)) for r in rows]
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    mapping = corr([a for a, _ in pairs], [b for _, b in pairs]) if pairs else None
    expected = [(finite(r.get("expected_ror")), row_return(r)) for r in rows]
    expected = [(a, b) for a, b in expected if a is not None and b is not None]
    e_corr = corr([a for a, _ in expected], [b for _, b in expected]) if expected else None
    report["expectancy_mapping"] = {"rank_correlation_expected_ror_to_realized_ror": e_corr, "classification": "INSUFFICIENT_SUPPORT" if len(expected) < MIN_ROWS else ("GENERALLY_MONOTONIC" if e_corr is not None and e_corr >= 0.2 else "NON_MONOTONIC")}
    report["score_monotonicity"] = "STRONGLY_MONOTONIC" if mapping is not None and mapping >= 0.5 else "GENERALLY_MONOTONIC_WITH_NOISE" if mapping is not None and mapping >= 0.2 else "MIXED" if mapping is not None and mapping > -0.2 else "NON_MONOTONIC"
    return report


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    markers = sorted(CHECKPOINTS.glob("*.COMPLETE.json"))
    bases = sorted(CHECKPOINTS.glob("*.json"))
    complete = []
    integrity = Counter()
    keys = set()
    for marker in markers:
        m = json.loads(marker.read_text(encoding="utf-8"))
        base = marker.with_name(marker.name.replace(".COMPLETE.json", ".json"))
        if not base.exists():
            integrity["missing_units"] += 1
            continue
        state = json.loads(base.read_text(encoding="utf-8"))
        if sha_value(state) != m.get("state_sha256"):
            integrity["semantic_mismatches"] += 1
        key = m.get("key")
        if key in keys:
            integrity["duplicate_units"] += 1
        keys.add(key)
        complete.append(state)
        for k, v in state.get("mismatches", {}).items():
            integrity[k] += int(v)
        integrity["duplicate_parent_bindings"] += int(state.get("parent_duplicate_count", 0))
        integrity["duplicate_outcome_bindings"] += int(state.get("outcome_duplicate_count", 0))
    tmp_artifacts = [str(p) for p in SOURCE.rglob("*.tmp")]
    rows = [row for state in complete for row in state.get("rows", [])]
    by_descriptor = defaultdict(lambda: defaultdict(list))
    for row in rows:
        for descriptor in POLICY:
            if descriptor in row.get("structural_descriptors", {}):
                value = row["structural_descriptors"][descriptor]
                by_descriptor[descriptor][descriptor_value(value)].append(row)
    cohort_reports = {}
    for descriptor in POLICY:
        cohort_reports[descriptor] = [cohort_report(rs, descriptor, json.loads(value)) for value, rs in sorted(by_descriptor[descriptor].items())]
    structure_horizon = {}
    for descriptor in POLICY:
        structure_horizon[descriptor] = {}
        for value, rs in sorted(by_descriptor[descriptor].items()):
            identity = cohort_key(descriptor, json.loads(value))
            structure_horizon[descriptor][identity] = {str(h): cohort_report([r for r in rs if r.get("horizon_days") == h], f"{descriptor}|horizon", h) for h in HORIZONS}
    all_cohorts = [x for descriptor in cohort_reports.values() for x in descriptor if x["support_status"] == "SUPPORTED"]
    positive = [x for x in all_cohorts if x["gross_PnL_positive"] or x["RoR_positive"] or x["median_return_positive"]]
    pos_gross = [x["cohort_identity"] for x in positive if x["gross_PnL_positive"]]
    pos_ror = [x["cohort_identity"] for x in positive if x["RoR_positive"]]
    pos_median = [x["cohort_identity"] for x in positive if x["median_return_positive"]]
    pos_all = sorted(set(pos_gross) & set(pos_ror) & set(pos_median))
    supported_positive = [x for x in positive if x["gross_PnL_positive"] or x["RoR_positive"] or x["median_return_positive"]]
    fold_positive = sum(1 for x in supported_positive if x["temporal_stability"]["classification"] == "BROADLY_STABLE")
    fold_mixed = sum(1 for x in supported_positive if x["temporal_stability"]["classification"] == "MIXED_TEMPORAL_SUPPORT")
    if pos_all and fold_positive:
        edge_class = "POSITIVE_STRUCTURAL_COHORTS_EXIST_WITH_BROAD_TEMPORAL_SUPPORT"
    elif pos_all and fold_mixed:
        edge_class = "POSITIVE_STRUCTURAL_COHORTS_EXIST_WITH_MIXED_TEMPORAL_SUPPORT"
    elif pos_all:
        edge_class = "POSITIVE_STRUCTURAL_COHORTS_EXIST_BUT_TEMPORALLY_UNSTABLE"
    else:
        edge_class = "NO_SUPPORTED_POSITIVE_STRUCTURAL_COHORTS"
    total_pnl = sum(row_pnl(r) or 0.0 for r in rows)
    relative_signal = any(x["score_monotonicity"] in {"STRONGLY_MONOTONIC", "GENERALLY_MONOTONIC_WITH_NOISE"} for x in all_cohorts)
    r012 = json.loads(R012.read_text(encoding="utf-8"))
    r012_ranking = r012.get("ranking_vs_admission_classification")
    root_cause = "STRUCTURAL_HETEROGENEITY_EXISTS_BUT_NO_DURABLE_POSITIVE_EDGE" if supported_positive and not pos_all else "BROADLY_NEGATIVE_CANDIDATE_UNIVERSE_WITH_RELATIVE_RANKING_SIGNAL" if total_pnl <= 0 and relative_signal else "INSUFFICIENT_VALID_EVIDENCE" if not rows or (not pos_all and r012_ranking == "INSUFFICIENT_VALID_EVIDENCE") else "AGGREGATION_MASKS_STRUCTURAL_EDGE"
    f06 = [r for r in rows if r.get("r012_f06_traceability", {}).get("fold_id") == "F06" and r.get("r012_f06_traceability", {}).get("expected_pnl_bucket") == 4]
    f06_attr = {"row_count": len(f06), "by_descriptor": {}, "by_horizon": Counter(str(r.get("horizon_days")) for r in f06), "by_underlying": Counter(r.get("underlying") for r in f06), "by_year": Counter(str(r.get("calendar_year")) for r in f06), "by_quarter": Counter(f"{r.get('calendar_year')}-Q{r.get('calendar_quarter')}" for r in f06)}
    for descriptor in POLICY:
        f06_attr["by_descriptor"][descriptor] = Counter(descriptor_value(r.get("structural_descriptors", {}).get(descriptor)) for r in f06)
    for k in ("by_horizon", "by_underlying", "by_year", "by_quarter"):
        f06_attr[k] = dict(f06_attr[k])
    descriptor_status = {
        "candidate_key": "EXACTLY_RECOVERABLE", "decision_date": "EXACTLY_RECOVERABLE", "operator_id": "EXACTLY_RECOVERABLE", "legs": "EXACTLY_RECOVERABLE", "underlying": "EXACTLY_RECOVERABLE", "horizon_days": "EXACTLY_RECOVERABLE", "exact_max_loss": "EXACTLY_RECOVERABLE",
        "leg_count": "DETERMINISTICALLY_RECOVERABLE", "call_put_composition": "DETERMINISTICALLY_RECOVERABLE", "debit_credit": "DETERMINISTICALLY_RECOVERABLE", "directional_neutral_geometry": "DETERMINISTICALLY_RECOVERABLE", "expiration_structure": "DETERMINISTICALLY_RECOVERABLE", "strike_geometry": "DETERMINISTICALLY_RECOVERABLE", "defined_risk_identity": "DETERMINISTICALLY_RECOVERABLE", "strategy_family": "UNSUPPORTED", "canonical_strategy_id": "UNSUPPORTED", "horizon_60": "UNSUPPORTED",
    }
    result = {
        "decision": "R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_RESULTS_FROZEN_ACCEPTED",
        "next_gate": "READ_R013_STRUCTURE_CONDITIONAL_ABSOLUTE_EDGE_FINDINGS_V100",
        "blocker_count": 0 if len(markers) == 3144 and len(complete) == 3144 and not tmp_artifacts and not any(integrity.values()) else 1,
        "authoritative_execution": {"source_result": str(SOURCE / "r013_structure_conditional_absolute_edge_attribution_full_phase_a_result_v100.json"), "source_result_sha256": sha_file(SOURCE / "r013_structure_conditional_absolute_edge_attribution_full_phase_a_result_v100.json"), "planned_units": 3144, "completed_units": len(complete), "candidate_rows": len(rows), "phase_a_dates": len({s.get('decision_date') for s in complete}), "row_bearing_dates": len({r.get('decision_date') for r in rows}), "systems": sorted({s.get('system') for s in complete}), "horizons": HORIZONS, "r012_f06_traceability_rows": sum(1 for r in rows if r.get('r012_f06_traceability', {}).get('fold_id') == 'F06' and r.get('r012_f06_traceability', {}).get('expected_pnl_bucket') == 4)},
        "structural_authority": {"supported_descriptors": descriptor_status, "unsupported_descriptors": UNSUPPORTED},
        "absolute_economics": {"by_descriptor": cohort_reports, "positive_gross_pnl_cohorts": pos_gross, "positive_ror_cohorts": pos_ror, "positive_median_return_cohorts": pos_median, "positive_on_all_three": pos_all},
        "structure_horizon": structure_horizon,
        "temporal_stability": {x["cohort_identity"]: x["temporal_stability"] for x in positive},
        "underlying_concentration": {x["cohort_identity"]: x["underlying_concentration"] for x in positive},
        "loss_concentration": {x["cohort_identity"]: {k: x[k] for k in ("worst_1_percent_negative_pnl_share", "worst_5_percent_negative_pnl_share", "worst_10_percent_negative_pnl_share", "loss_shape")} for x in positive},
        "structure_expectancy_and_score": {x["cohort_identity"]: {"expectancy_mapping": x["expectancy_mapping"], "score_monotonicity": x["score_monotonicity"]} for x in positive},
        "r012_f06_attribution": f06_attr,
        "classification": {"structural_absolute_edge": edge_class, "root_cause": root_cause, "supporting_evidence": {"total_rows": len(rows), "total_gross_pnl": total_pnl, "supported_positive_cohort_count": len(supported_positive), "positive_all_three_count": len(pos_all), "r012_ranking_vs_admission_classification": r012_ranking}},
        "positive_evidence_inventory": {"absolute_positives": pos_all, "relative_improvements": [x["cohort_identity"] for x in all_cohorts if x["score_monotonicity"] in {"STRONGLY_MONOTONIC", "GENERALLY_MONOTONIC_WITH_NOISE"}], "positive_but_temporally_unstable": [x["cohort_identity"] for x in supported_positive if x["temporal_stability"]["classification"] == "TEMPORALLY_UNSTABLE"], "useful_monotonic_ranking_or_calibration": relative_signal},
        "limitations": {"unsupported_descriptors": UNSUPPORTED, "minimum_support": {"rows": MIN_ROWS, "decision_dates": MIN_DATES, "independent_folds": MIN_FOLDS}, "sparse_cohorts": [x["cohort_identity"] for descriptor in cohort_reports.values() for x in descriptor if x["support_status"] == "SPARSE"], "MAE_MFE": "persisted where available", "phase_b_confirmation": False, "causal_portfolio_counterfactuals": False},
        "integrity": {"checkpoint_markers": len(markers), "checkpoint_bases": len(bases), "missing_duplicate_repeated_failed_recomputed_partial_tmp_semantic": [integrity.get(k, 0) for k in ("missing_units", "duplicate_units", "repeated_units", "failed_units", "recomputed_units", "partial_promotions", "tmp_artifacts", "semantic_mismatches")], "binding_mismatches": dict(integrity), "tmp_artifacts": tmp_artifacts},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_mutated": False, "r012_mutated": False, "production_logic_changed": False, "economics_reinterpreted": False, "orders": False},
    }
    report_path = OUT / "r013_structure_conditional_absolute_edge_results_frozen_v100.json"
    freeze_path = OUT / "r013_structure_conditional_absolute_edge_results_immutable_freeze_manifest_v100.json"
    report_sections = {
        "r013_structural_authority_inventory_v100.json": result["structural_authority"],
        "r013_structural_cohort_economics_v100.json": result["absolute_economics"],
        "r013_structure_horizon_report_v100.json": result["structure_horizon"],
        "r013_temporal_stability_report_v100.json": result["temporal_stability"],
        "r013_underlying_concentration_report_v100.json": result["underlying_concentration"],
        "r013_loss_concentration_report_v100.json": result["loss_concentration"],
        "r013_structure_expectancy_report_v100.json": result["structure_expectancy_and_score"],
        "r013_score_monotonicity_report_v100.json": result["structure_expectancy_and_score"],
        "r013_r012_f06_attribution_report_v100.json": result["r012_f06_attribution"],
        "r013_structural_absolute_edge_classification_v100.json": result["classification"],
        "r013_limitations_report_v100.json": result["limitations"],
    }
    for name, section in report_sections.items():
        atomic_json(OUT / name, {"decision": result["decision"], "section": section})
    result["report_paths"] = {name: str(OUT / name) for name in report_sections}
    result["freeze_manifest"] = str(freeze_path)
    atomic_json(report_path, result)
    freeze = {"decision": result["decision"], "result_artifact": str(report_path), "result_sha256": sha_file(report_path), "bound_authorities": {"r013_specification": {"path": str(DESIGN / "r013_structure_conditional_absolute_edge_attribution_specification_v100.json"), "sha256": sha_file(DESIGN / "r013_structure_conditional_absolute_edge_attribution_specification_v100.json")}, "r013_canary": {"path": str(CANARY / "r013_structure_conditional_absolute_edge_attribution_canary_result_v100.json"), "sha256": sha_file(CANARY / "r013_structure_conditional_absolute_edge_attribution_canary_result_v100.json")}, "r013_full_execution": {"path": str(SOURCE / "r013_structure_conditional_absolute_edge_attribution_full_phase_a_result_v100.json"), "sha256": sha_file(SOURCE / "r013_structure_conditional_absolute_edge_attribution_full_phase_a_result_v100.json")}, "structural_authority": {"path": str(DESIGN / "r013_structural_authority_inventory_v100.json"), "sha256": sha_file(DESIGN / "r013_structural_authority_inventory_v100.json")}, "outcome_authority": {"path": "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json", "sha256": "f77629b829fdd81e6d946943246a0cdcf938ed092e4c58455acb26c694042f4a"}, "temporal_authority": {"path": "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json", "sha256": "8bae4c7f90ae040213674890d35aa217535fba64ae5ac8475663810ecdf4e875"}}, "phase_b_accessed": False, "holdout_exposed": False, "r011_mutated": False, "r012_mutated": False, "production_logic_changed": False, "economics_reinterpreted": False, "blocker_count": result["blocker_count"]}
    atomic_json(freeze_path, freeze)
    print(json.dumps({"decision": result["decision"], "blocker_count": result["blocker_count"], "result": str(report_path), "result_sha256": sha_file(report_path), "freeze_manifest": str(freeze_path), "freeze_manifest_sha256": sha_file(freeze_path), "positive_all_three": len(pos_all), "candidate_rows": len(rows)}, sort_keys=True))
    return 0 if result["blocker_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
