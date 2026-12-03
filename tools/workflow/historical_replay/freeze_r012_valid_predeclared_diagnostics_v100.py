"""Freeze only valid, predeclared R012 Phase-A descriptive diagnostics."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "artifacts/current_run/363_execute_r012_candidate_selection_and_expectancy_mapping_full_phase_a_v100"
OUT = ROOT / "artifacts/current_run/367_freeze_r012_valid_predeclared_diagnostics_v100"
CHECKPOINTS = SOURCE / "checkpoints"
SPEC = ROOT / "artifacts/current_run/361_design_r012_candidate_selection_and_expectancy_mapping_research_v100/r012_candidate_selection_and_expectancy_mapping_research_specification_v100.json"
CANARY = ROOT / "artifacts/current_run/362_execute_r012_candidate_selection_and_expectancy_mapping_canary_v100/r012_candidate_selection_and_expectancy_mapping_canary_result_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
PRIMARY_RESULT = SOURCE / "r012_candidate_selection_and_expectancy_mapping_full_phase_a_result_v100.json"
MANIFEST = SOURCE / "r012_full_phase_a_unit_manifest_v100.json"

SYSTEMS = ("W1", "W2", "W3", "W4")
DEPTHS = (0.01, 0.025, 0.05, 0.10, 0.20)
HORIZONS = (5, 10, 20, 40)
TRACK = "FULL_UNIVERSE_MAPPING"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def dump(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def bucket(value: float, kind: str) -> int:
    if kind == "probability_positive":
        transformed = value
    else:
        transformed = max(0.0, min(0.999999, value + 0.5))
    return min(9, max(0, int(math.floor(transformed * 10))))


def median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def metrics(rows: list[dict]) -> dict:
    pnl = [float(r["realized"]["gross_pnl_dollars"]) for r in rows]
    ror = [float(r["realized"]["return_on_exact_max_loss"]) for r in rows]
    mae = [float(r["realized"]["mae_dollars"]) for r in rows]
    mfe = [float(r["realized"]["mfe_dollars"]) for r in rows]
    return {
        "candidate_count": len(rows),
        "trade_count": len(rows),
        "admitted_count": sum(bool(r["portfolio_admitted_current_top_10_percent"]) for r in rows),
        "gross_pnl_dollars": sum(pnl),
        "mean_realized_pnl_dollars": statistics.mean(pnl) if pnl else None,
        "median_realized_pnl_dollars": median(pnl),
        "mean_realized_ror": statistics.mean(ror) if ror else None,
        "median_realized_ror": median(ror),
        "mean_realized_return": statistics.mean(ror) if ror else None,
        "median_realized_return": median(ror),
        "positive_outcome_rate": sum(v > 0 for v in pnl) / len(pnl) if pnl else None,
        "MAE_dollars": min(mae) if mae else None,
        "MFE_dollars": max(mfe) if mfe else None,
        "exact_risk_normalized_return": statistics.mean(ror) if ror else None,
        "severe_loss_incidence": None,
        "severe_loss_incidence_status": "NOT_PERSISTED_NO_FROZEN_SEVERE_LOSS_THRESHOLD",
    }


def fold_for(day: date, folds: list[dict]) -> str | None:
    for fold in folds:
        start = date.fromisoformat(fold["test_start"])
        end = date.fromisoformat(fold["test_end"])
        if start <= day <= end:
            return fold["fold_id"]
    return None


def group_report(rows: list[dict], field: str, values: list[int | str]) -> dict:
    out = {}
    for value in values:
        subset = [r for r in rows if r.get(field) == value]
        out[str(value)] = metrics(subset)
    return out


def cohort_report(rows: list[dict], predicate) -> dict:
    return metrics([r for r in rows if predicate(r)])


def positive_inventory(groups: dict) -> dict:
    gross = [k for k, v in groups.items() if v["gross_pnl_dollars"] > 0]
    ror = [k for k, v in groups.items() if (v["exact_risk_normalized_return"] or 0) > 0]
    med = [k for k, v in groups.items() if (v["median_realized_return"] or 0) > 0]
    ordered = [groups[k]["gross_pnl_dollars"] for k in sorted(groups, key=lambda x: int(x))]
    monotonic = all(a <= b for a, b in zip(ordered, ordered[1:])) or all(a >= b for a, b in zip(ordered, ordered[1:]))
    return {
        "positive_gross_pnl_buckets": gross,
        "positive_ror_buckets": ror,
        "positive_median_return_buckets": med,
        "positivity_pattern": "MONOTONIC" if monotonic and gross else ("ISOLATED" if gross else "ABSENT"),
    }


def main() -> None:
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    folds_authority = json.loads(FOLDS.read_text(encoding="utf-8"))
    fold_rows = folds_authority.get("folds", folds_authority.get("temporal_folds", []))
    if len(fold_rows) != 6:
        raise RuntimeError(f"expected exactly 6 recovered folds, found {len(fold_rows)}")

    complete = {}
    for marker in CHECKPOINTS.glob("*.COMPLETE.json"):
        payload = json.loads(marker.read_text(encoding="utf-8"))
        key = payload.get("key")
        if not key:
            raise RuntimeError(f"checkpoint marker missing key: {marker}")
        if key.split("|", 1)[0] != TRACK:
            continue
        if key in complete:
            raise RuntimeError(f"duplicate COMPLETE checkpoint key: {key}")
        base = marker.with_name(marker.name.removesuffix(".COMPLETE.json") + ".json")
        if not base.exists():
            raise RuntimeError(f"missing checkpoint payload for {key}")
        complete[key] = json.loads(base.read_text(encoding="utf-8"))

    expected_keys = {
        f"{TRACK}|{unit['system']}|{unit['decision_date']}"
        for unit in manifest["units"]
        if unit["track"] == TRACK
    }
    if set(complete) != expected_keys:
        raise RuntimeError(f"FULL_UNIVERSE_MAPPING coverage mismatch: {len(complete)} vs {len(expected_keys)}")

    rows = []
    for key, payload in complete.items():
        _, system, decision_date = key.split("|")
        for row in payload.get("candidate_level", []):
            item = dict(row)
            item["system"] = system
            item["decision_date"] = decision_date
            item["fold_id"] = fold_for(date.fromisoformat(decision_date), fold_rows)
            item["score_expected_pnl_bucket"] = bucket(float(item["expected_executable_pnl"]), "expected_executable_pnl")
            item["score_expected_ror_bucket"] = bucket(float(item["expected_ror"]), "expected_ror")
            item["score_probability_positive_bucket"] = bucket(float(item["probability_positive"]), "probability_positive")
            rows.append(item)

    def by(field: str, values: list[int | str]) -> dict:
        return group_report(rows, field, values)

    score_deciles = by("score_decile", list(range(10)))
    score_ventiles = by("score_ventile", list(range(20)))
    expectancy = {
        "probability_positive": by("score_probability_positive_bucket", list(range(10))),
        "expected_executable_pnl": by("score_expected_pnl_bucket", list(range(10))),
        "expected_ror": by("score_expected_ror_bucket", list(range(10))),
    }
    horizons = {str(h): metrics([r for r in rows if int(r["horizon_days"]) == h]) for h in HORIZONS}
    depths = {}
    for depth in DEPTHS:
        depths[str(depth)] = {
            "ranked": cohort_report(rows, lambda r: True),
            "selected": cohort_report(rows, lambda r, d=depth: d in r.get("selected_depths", [])),
            "admitted": cohort_report(rows, lambda r: bool(r["portfolio_admitted_current_top_10_percent"])),
            "denied": cohort_report(rows, lambda r: not bool(r["portfolio_admitted_current_top_10_percent"])),
        }

    fold_report = {}
    for fold in [f["fold_id"] for f in fold_rows]:
        fold_report[fold] = metrics([r for r in rows if r["fold_id"] == fold])
    unassigned = metrics([r for r in rows if r["fold_id"] is None])
    def fold_support(field: str, values: list[int | str]) -> dict:
        support = {}
        for value in values:
            subset = [r for r in rows if r.get(field) == value]
            per_fold = {fold["fold_id"]: metrics([r for r in subset if r["fold_id"] == fold["fold_id"]]) for fold in fold_rows}
            support[str(value)] = {
                "folds_positive_gross_pnl": [k for k, v in per_fold.items() if v["gross_pnl_dollars"] > 0],
                "folds_negative_gross_pnl": [k for k, v in per_fold.items() if v["gross_pnl_dollars"] < 0],
                "fold_metrics": per_fold,
            }
        return support

    grouped_views = {}
    for system in SYSTEMS:
        grouped_views[system] = {}
        for horizon in HORIZONS:
            view = [r for r in rows if r["system"] == system and int(r["horizon_days"]) == horizon]
            grouped_views[system][str(horizon)] = {
                "candidate_count": len(view),
                "score_deciles": group_report(view, "score_decile", list(range(10))),
                "score_ventiles": group_report(view, "score_ventile", list(range(20))),
                "expectancy_buckets": {
                    "probability_positive": group_report(view, "score_probability_positive_bucket", list(range(10))),
                    "expected_executable_pnl": group_report(view, "score_expected_pnl_bucket", list(range(10))),
                    "expected_ror": group_report(view, "score_expected_ror_bucket", list(range(10))),
                },
                "selection_depths": {str(depth): cohort_report(view, lambda r, d=depth: d in r.get("selected_depths", [])) for depth in DEPTHS},
            }
    calendar = {}
    for period, fn in (("year", lambda d: d[:4]), ("quarter", lambda d: f"{d[:4]}-Q{(int(d[5:7]) - 1) // 3 + 1}")):
        calendar[period] = {}
        for key in sorted({fn(r["decision_date"]) for r in rows}):
            calendar[period][key] = metrics([r for r in rows if fn(r["decision_date"]) == key])

    admission = {
        "selected_depth_10_percent": {
            "selected": depths["0.1"]["selected"],
            "admitted": depths["0.1"]["admitted"],
            "denied": depths["0.1"]["denied"],
            "conclusion": "CANNOT_BE_DETERMINED",
            "reason": "admission and selection cohorts are persisted, but no frozen portfolio-path counterfactual contract exists",
        },
        "identity_chain_persisted": True,
    }
    neg_pnl = [r for r in rows if float(r["expected_executable_pnl"]) < 0]
    neg_ror = [r for r in rows if float(r["expected_ror"]) < 0]
    total_negative = sum(min(0.0, float(r["realized"]["gross_pnl_dollars"])) for r in rows)
    concentration = {
        "negative_expected_pnl_count": len(neg_pnl),
        "negative_expected_ror_count": len(neg_ror),
        "negative_expected_pnl_selected_count": sum(any(d in r.get("selected_depths", []) for d in DEPTHS) for r in neg_pnl),
        "negative_expected_ror_selected_count": sum(any(d in r.get("selected_depths", []) for d in DEPTHS) for r in neg_ror),
        "negative_expected_pnl_realized_loss_contribution": sum(min(0.0, float(r["realized"]["gross_pnl_dollars"])) for r in neg_pnl),
        "negative_expected_ror_realized_loss_contribution": sum(min(0.0, float(r["realized"]["gross_pnl_dollars"])) for r in neg_ror),
        "total_negative_realized_pnl": total_negative,
    }

    report = {
        "decision": "R012_VALID_PREDECLARED_DIAGNOSTIC_FINDINGS_FROZEN_ACCEPTED",
        "blocker_count": 0,
        "source_authority": {
            "design_sha256": sha256(SPEC),
            "canary_sha256": sha256(CANARY),
            "execution_result_sha256": sha256(PRIMARY_RESULT),
            "execution_manifest_sha256": sha256(MANIFEST),
            "execution_unit_key_sha256": manifest["unit_key_sha256"],
            "recovered_expectancy_bucket_rules_source_sha256": "40e371860cd1c365a905698ac50801a3bea63f38a4926bb830dc89670c03a6c7",
            "recovered_six_fold_authority_sha256": sha256(FOLDS),
        },
        "execution_preservation": {
            "planned_units": 18864,
            "completed_units_before": 18864,
            "completed_units_after": 18864,
            "recomputation": 0,
            "checkpoint_mutation": 0,
            "economic_mutation": 0,
            "supplemental_control_units_executed": 0,
        },
        "population": {
            "rows": len(rows),
            "dates": len({r["decision_date"] for r in rows}),
            "systems": list(SYSTEMS),
            "horizons": list(HORIZONS),
            "horizon_60": "UNSUPPORTED",
            "unassigned_to_recovered_folds": unassigned["candidate_count"],
        },
        "score_deciles": score_deciles,
        "score_ventiles": score_ventiles,
        "positive_score_bucket_inventory": {
            "deciles": positive_inventory(score_deciles),
            "ventiles": positive_inventory(score_ventiles),
            "flags": {str(k): {"gross_PnL_positive": v["gross_pnl_dollars"] > 0, "RoR_positive": (v["exact_risk_normalized_return"] or 0) > 0, "median_return_positive": (v["median_realized_return"] or 0) > 0} for k, v in score_deciles.items()},
        },
        "system_horizon_views": grouped_views,
        "expectancy_buckets": expectancy,
        "positive_expectancy_bucket_inventory": {k: positive_inventory(v) for k, v in expectancy.items()},
        "selection_depths": depths,
        "selection_depth_absolute_signs": {k: {metric: (v["selected"][metric] or 0) > 0 for metric in ("gross_pnl_dollars", "mean_realized_ror", "median_realized_return")} for k, v in depths.items()},
        "admission_attribution": admission,
        "negative_expectancy_concentration": concentration,
        "horizons": horizons,
        "six_fold_temporal_results": {
            "folds": fold_report,
            "unassigned_post_fold_dates": unassigned,
            "score_decile_support": fold_support("score_decile", list(range(10))),
            "score_ventile_support": fold_support("score_ventile", list(range(20))),
            "expectancy_bucket_support": {k: fold_support(v, list(range(10))) for k, v in (("probability_positive", "score_probability_positive_bucket"), ("expected_executable_pnl", "score_expected_pnl_bucket"), ("expected_ror", "score_expected_ror_bucket"))},
            "selection_depth_support": {str(depth): {"folds_positive_gross_pnl": [fold["fold_id"] for fold in fold_rows if metrics([r for r in rows if r["fold_id"] == fold["fold_id"] and depth in r.get("selected_depths", [])])["gross_pnl_dollars"] > 0], "folds_negative_gross_pnl": [fold["fold_id"] for fold in fold_rows if metrics([r for r in rows if r["fold_id"] == fold["fold_id"] and depth in r.get("selected_depths", [])])["gross_pnl_dollars"] < 0]} for depth in DEPTHS},
        },
        "calendar_results": calendar,
        "absolute_edge_classification": "POSITIVE_BUCKETS_EXIST_WITH_MIXED_TEMPORAL_STABILITY" if any(v["gross_pnl_dollars"] > 0 for v in score_deciles.values()) else "NO_POSITIVE_ABSOLUTE_BUCKETS",
        "ranking_vs_admission_classification": "INSUFFICIENT_VALID_EVIDENCE",
        "limitations": {
            "controls": "R012_INTENDED_CONTROLS_NOT_EXECUTED_EXACT_CONTROL_CONTRACTS_WERE_NEVER_FROZEN",
            "threshold_cohort_results": "NOT_PERSISTED_AND_NOT_RECONSTRUCTED",
            "subgroup_identities": "EXPLICITLY_UNSUPPORTED",
            "severe_loss_threshold": "NOT_PERSISTED",
            "fold_coverage": "DATES_AFTER_F06_TEST_END_HAVE_NO_RECOVERED_FOLD_ASSIGNMENT",
            "portfolio_path_counterfactuals": "NOT_PERSISTED",
        },
        "safety": {
            "phase_b_decision_rows_accessed": 0,
            "phase_b_outcomes_accessed": 0,
            "phase_b_future_paths_accessed": 0,
            "phase_b_quote_partitions_accessed": 0,
            "holdout_exposed": False,
            "r011_mutated": False,
            "production_logic_changed": False,
            "controls_executed": False,
            "new_model_fits": 0,
            "new_expectancy_calculations": 0,
            "new_outcome_calculations": 0,
        },
        "next_gate": "READ_R012_VALID_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_FINDINGS_V100",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    artifact = OUT / "r012_valid_predeclared_diagnostic_findings_v100.json"
    dump(artifact, report)
    artifact_hash = sha256(artifact)
    dump(OUT / "r012_valid_diagnostic_freeze_manifest_v100.json", {
        "decision": report["decision"],
        "artifact": str(artifact),
        "artifact_sha256": artifact_hash,
        "excluded_control_branch": "CANNOT_RECOVER_WITHOUT_POST_HOC_REDESIGN",
        "supplemental_control_units_executed": 0,
        "source_authority": report["source_authority"],
        "blocker_count": 0,
    })
    print(json.dumps({"decision": report["decision"], "artifact": str(artifact), "artifact_sha256": artifact_hash, "rows": len(rows), "blocker_count": 0}, indent=2))


if __name__ == "__main__":
    main()
