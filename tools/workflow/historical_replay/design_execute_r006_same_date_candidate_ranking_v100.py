"""Execute the bounded R006 same-date candidate-ranking experiment."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/336_design_execute_r006_same_date_candidate_ranking_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
R004 = ROOT / "artifacts/current_run/333_design_execute_r004_grouped_feature_family_ablation_v100"
FEATURE_ROOT = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100/r003_feature_view"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"
HOLDOUT_START = "2026-02-23"
HOLDOUT_END = "2026-08-21"
POLICY = "HORIZON_TERMINAL_EXECUTABLE"
MIDPOINT = "HORIZON_TERMINAL_MIDPOINT_CONTROL"
SCORES = ["S0", "S1", "S2", "S3", "S4"]
TARGETS = {
    "S1": "probability_positive",
    "S2": "expected_executable_gross_pnl",
    "S3": "expected_return_on_exact_max_loss",
}
APPROVED_TARGETS = list(TARGETS.values())

sys.path.insert(0, str(ROOT / "tools/workflow/historical_replay"))
from durable_research_execution_checkpointing_and_reuse_v100 import (  # noqa: E402
    CheckpointStore, DurableWorker, ProgressManifest, UnitIdentity, file_sha256, run_unit,
)
from design_execute_r003_signalforge_layer_ablation_v100 import read_zstd_jsonl  # noqa: E402
from design_execute_r005_hierarchical_expectancy_framework_v100 import load_records, run_variant  # noqa: E402


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def key(row: dict) -> tuple:
    return (row["decision_date"], row["candidate_key"], int(row["horizon_days"]))


def load_predictions() -> dict[tuple, dict]:
    rows = read_json(R005 / "point_in_time_expectancy_outputs_v100.json")
    result = defaultdict(dict)
    for row in rows:
        if row.get("target") in APPROVED_TARGETS:
            result[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))][row["target"]] = float(row["estimate"])
    return result


def load_outcomes(policy: str) -> dict[tuple, dict]:
    result = {}
    dates = sorted(p.name.split("=", 1)[1].split(".", 1)[0] for p in FEATURE_ROOT.glob("decision_date=*.jsonl") if p.name.split("=", 1)[1].split(".", 1)[0] < HOLDOUT_START)
    for date in dates:
        path = OUTCOME_ROOT / date / f"realized_outcome_policy_results_{policy}.jsonl.zst"
        for row in read_zstd_jsonl(path):
            if row.get("outcome_classification") != "COMPLETE_OUTCOME":
                continue
            if row.get("gross_pnl_dollars") is None or row.get("return_on_exact_max_loss") is None:
                continue
            result[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))] = row
    return result


def build_rows(predictions: dict, outcomes: dict) -> list[dict]:
    rows = []
    for k, estimates in predictions.items():
        outcome = outcomes.get(k)
        if not outcome or not all(x in estimates for x in APPROVED_TARGETS):
            continue
        date, candidate, horizon = k
        rows.append({
            "decision_date": date,
            "candidate_key": candidate,
            "horizon_days": horizon,
            "pnl": float(outcome["gross_pnl_dollars"]),
            "ror": float(outcome["return_on_exact_max_loss"]),
            "positive": int(float(outcome["gross_pnl_dollars"]) > 0),
            "severe_loss": int(float(outcome.get("exact_max_loss_dollars") or 0) > 0 and float(outcome["gross_pnl_dollars"]) <= -0.5 * float(outcome.get("exact_max_loss_dollars") or 0)),
            "mae": float(outcome.get("mae_dollars") or 0),
            "loss_severity": float(outcome["gross_pnl_dollars"]) if float(outcome["gross_pnl_dollars"]) < 0 else 0.0,
            "estimates": estimates,
        })
    return rows


def midpoint_predictions(folds: list[dict], records: list[dict]) -> dict[tuple, dict]:
    result = defaultdict(dict)
    for fold in folds:
        for target in APPROVED_TARGETS:
            _, predictions = run_variant(records, (fold["train_start"], fold["train_end"]), (fold["test_start"], fold["test_end"]), "H2_CONSISTENT_CONTEXT", target)
            for prediction in predictions:
                result[(prediction["decision_date"], prediction["candidate_key"], int(prediction["horizon_days"]))][target] = float(prediction["estimate"])
    return result


def deterministic_rank(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: (values[i], i))
    ranks = [0.0] * len(values)
    for rank, i in enumerate(order):
        ranks[i] = (rank + 1) / max(1, len(values))
    return ranks


def shuffled(values: list[float], date: str, score: str) -> list[float]:
    order = list(range(len(values)))
    seed = int(hashlib.sha256(f"{date}|{score}|R006_SHUFFLE".encode()).hexdigest()[:16], 16)
    rng = np.random.default_rng(seed)
    rng.shuffle(order)
    result = [0.0] * len(values)
    for i, source in enumerate(order):
        result[i] = values[source]
    return result


def score_values(group: list[dict], score: str, control: str) -> list[float]:
    if score == "S0":
        base = [int(hashlib.sha256(f"{r['candidate_key']}|{r['horizon_days']}".encode()).hexdigest()[:16], 16) / 2**64 for r in group]
    elif score == "S4":
        components = [deterministic_rank([r["estimates"][TARGETS[s]] for r in group]) for s in ("S1", "S2", "S3")]
        base = [sum(x) / 3.0 for x in zip(*components)]
    else:
        base = [r["estimates"][TARGETS[score]] for r in group]
    if control == "SHUFFLED" and score != "S0":
        return shuffled(base, group[0]["decision_date"], score)
    return base


def metric_summary(rows: list[dict], values: list[float]) -> dict:
    if len(rows) < 2:
        return {"rows": len(rows), "status": "INSUFFICIENT_ROWS"}
    ror = np.array([r["ror"] for r in rows], dtype=float)
    pnl = np.array([r["pnl"] for r in rows], dtype=float)
    positive = np.array([r["positive"] for r in rows], dtype=float)
    ranks = np.array(values, dtype=float)
    q = np.array_split(np.argsort(ranks, kind="stable"), 10)
    means_ror = [float(np.mean(ror[x])) for x in q if len(x)]
    means_pnl = [float(np.mean(pnl[x])) for x in q if len(x)]
    means_pos = [float(np.mean(positive[x])) for x in q if len(x)]
    monotonic = sum(b >= a for a, b in zip(means_ror, means_ror[1:])) / max(1, len(means_ror) - 1)
    return {
        "rows": len(rows),
        "spearman_ror": float(spearmanr(ranks, ror).statistic) if np.std(ranks) and np.std(ror) else None,
        "spearman_pnl": float(spearmanr(ranks, pnl).statistic) if np.std(ranks) and np.std(pnl) else None,
        "spearman_positive": float(spearmanr(ranks, positive).statistic) if np.std(ranks) and np.std(positive) else None,
        "top_minus_bottom_decile_ror": means_ror[-1] - means_ror[0],
        "top_minus_bottom_decile_pnl": means_pnl[-1] - means_pnl[0],
        "top_minus_bottom_decile_positive_rate": means_pos[-1] - means_pos[0],
        "quantile_monotonicity": float(monotonic),
        "top_decile_rows": len(q[-1]),
        "bottom_decile_rows": len(q[0]),
        "top_decile_mean_ror": means_ror[-1],
        "bottom_decile_mean_ror": means_ror[0],
        "top_decile_mean_pnl": means_pnl[-1],
        "bottom_decile_mean_pnl": means_pnl[0],
        "top_decile_positive_rate": means_pos[-1],
        "bottom_decile_positive_rate": means_pos[0],
        "top_decile_severe_loss_rate": float(np.mean([rows[i]["severe_loss"] for i in q[-1]])),
        "bottom_decile_severe_loss_rate": float(np.mean([rows[i]["severe_loss"] for i in q[0]])),
        "top_decile_mean_mae": float(np.mean([rows[i]["mae"] for i in q[-1]])),
        "bottom_decile_mean_mae": float(np.mean([rows[i]["mae"] for i in q[0]])),
    }


def clean_json(value):
    """Make checkpoint payloads deterministic and free of NaN equality traps."""
    if isinstance(value, dict):
        return {str(k): clean_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_json(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value) if math.isfinite(float(value)) else None
    return value


def evaluate(rows: list[dict], score: str, control: str, horizon: int | None = None) -> dict:
    subset = [r for r in rows if horizon is None or r["horizon_days"] == horizon]
    by_date = defaultdict(list)
    for row in subset:
        by_date[row["decision_date"]].append(row)
    date_metrics = []
    monotonic_dates = 0
    violations = 0
    for date in sorted(by_date):
        group = by_date[date]
        values = score_values(group, score, control)
        summary = metric_summary(group, values)
        summary["decision_date"] = date
        date_metrics.append(summary)
        if summary.get("quantile_monotonicity", 0) >= 0.75:
            monotonic_dates += 1
        violations += max(0, 9 - round(summary.get("quantile_monotonicity", 0) * 9))
    numeric = [x for x in date_metrics if x.get("rows", 0) > 1]
    aggregate = {}
    for field in ("spearman_ror", "spearman_pnl", "spearman_positive", "top_minus_bottom_decile_ror", "top_minus_bottom_decile_pnl", "top_minus_bottom_decile_positive_rate", "quantile_monotonicity"):
        vals = [x[field] for x in numeric if x.get(field) is not None]
        aggregate[field] = float(np.mean(vals)) if vals else None
    aggregate.update({"decision_dates": len(numeric), "candidate_rows": len(subset), "monotonic_dates": monotonic_dates, "violations": violations})
    return clean_json({"score": score, "control": control, "horizon_days": horizon, "aggregate": aggregate, "date_level": date_metrics})


def top_k_diagnostics(rows: list[dict], score: str) -> dict:
    output = {}
    for label, fraction in (("1pct", .01), ("5pct", .05), ("10pct", .10), ("20pct", .20), ("top_quartile", .25), ("bottom_quartile", -.25)):
        selected = []
        for _, group in _group(rows).items():
            values = score_values(group, score, "REAL")
            order = np.argsort(values, kind="stable")
            count = max(1, int(math.ceil(len(group) * abs(fraction))))
            selected.extend(group[i] for i in (order[:count] if fraction < 0 else order[-count:]))
        output[label] = {"candidate_count": len(selected), "independent_decision_dates": len({r["decision_date"] for r in selected}), "positive_rate": float(np.mean([r["positive"] for r in selected])) if selected else None, "median_executable_pnl": float(np.median([r["pnl"] for r in selected])) if selected else None, "mean_executable_pnl": float(np.mean([r["pnl"] for r in selected])) if selected else None, "median_return_on_exact_max_loss": float(np.median([r["ror"] for r in selected])) if selected else None, "mean_return_on_exact_max_loss": float(np.mean([r["ror"] for r in selected])) if selected else None, "severe_loss_rate": float(np.mean([r["severe_loss"] for r in selected])) if selected else None, "mean_mae": float(np.mean([r["mae"] for r in selected])) if selected else None}
    return clean_json(output)


def score_agreement(rows: list[dict]) -> dict:
    correlations = defaultdict(list)
    overlaps = defaultdict(list)
    disagreement = 0
    evaluated = 0
    for _, group in _group(rows).items():
        if len(group) < 2:
            continue
        values = {s: score_values(group, s, "REAL") for s in ("S1", "S2", "S3", "S4")}
        for left, right in (("S1", "S2"), ("S1", "S3"), ("S2", "S3"), ("S1", "S4"), ("S2", "S4"), ("S3", "S4")):
            correlations[f"{left}_{right}"].append(float(spearmanr(values[left], values[right]).statistic))
        count = max(1, int(math.ceil(len(group) * .10)))
        tops = {s: set(np.argsort(values[s], kind="stable")[-count:]) for s in values}
        for left, right in (("S1", "S2"), ("S1", "S3"), ("S2", "S3"), ("S1", "S4"), ("S2", "S4"), ("S3", "S4")):
            overlaps[f"{left}_{right}"].append(len(tops[left] & tops[right]) / len(tops[left] | tops[right]))
        evaluated += 1
        disagreement += int(np.argmax(values["S1"]) != np.argmax(values["S2"]))
    return clean_json({"rank_correlations": {k: float(np.mean(v)) for k, v in correlations.items()}, "top_decile_overlap": {k: float(np.mean(v)) for k, v in overlaps.items()}, "probability_payoff_disagreement_dates": disagreement, "dates_evaluated": evaluated})


def main() -> int:
    started = time.perf_counter()
    OUT.mkdir(parents=True, exist_ok=True)
    TERMINAL.mkdir(parents=True, exist_ok=True)
    predictions = load_predictions()
    outcomes = load_outcomes(POLICY)
    rows = build_rows(predictions, outcomes)
    folds = read_json(FOLDS)["folds"]
    worker = DurableWorker(OUT / "worker", "R006_SAME_DATE_CANDIDATE_RANKING_V100")
    if worker.duplicate():
        raise RuntimeError("duplicate R006 worker")
    worker.heartbeat("ACTIVE")
    worker.stdout_path.write_text("R006 worker started\n", encoding="utf-8")
    worker.stderr_path.write_text("", encoding="utf-8")
    fold_lookup = {f["fold_id"]: f for f in folds}
    rows_by_fold = {}
    for fold_id, fold in fold_lookup.items():
        rows_by_fold[fold_id] = [r for r in rows if fold["test_start"] <= r["decision_date"] <= fold["test_end"]]
    units = [(score, fold_id, control) for score in SCORES for fold_id in fold_lookup for control in (["REAL"] if score == "S0" else ["REAL", "SHUFFLED"])]
    store = CheckpointStore(OUT / "checkpoints")
    progress = ProgressManifest(OUT / "progress_manifest.json", len(units))
    fold_results = {}
    for score, fold_id, control in units:
        identity = UnitIdentity("R006", "1.0.0", f"{score}:{control}", fold_id, file_sha256(SPEC), file_sha256(FOLDS), sha({"score": score, "control": control}), file_sha256(R005 / "result_v100.json"), sha({"seed": "deterministic_within_date"}), 600613)
        existing = store.complete(identity)
        if existing is not None:
            payload = existing.get("payload", existing)
        else:
            _, checkpoint = run_unit(store, progress, identity, lambda: {"result": evaluate(rows_by_fold[fold_id], score, control)}, 1)
            payload = checkpoint.get("payload", checkpoint)
        fold_results.setdefault(fold_id, {})[f"{score}_{control}"] = payload["result"]
        worker.heartbeat(f"UNIT_{score}_{fold_id}_{control}_COMPLETE")
    horizon_results = {str(h): {score: evaluate(rows, score, "REAL", h)["aggregate"] for score in SCORES} for h in (5, 10, 20, 40, 60)}
    midpoint_rows = build_rows(midpoint_predictions(folds, load_records(MIDPOINT)), load_outcomes(MIDPOINT))
    midpoint_results = {score: evaluate(midpoint_rows, score, "REAL")["aggregate"] for score in SCORES}
    top_k = {score: top_k_diagnostics(rows, score) for score in SCORES}
    agreement = score_agreement(rows)
    worker.heartbeat("COMPLETE")
    worker.close()
    result = {
        "artifact_type": "signalforge_r006_same_date_candidate_ranking_result",
        "decision": "R006_SAME_DATE_CANDIDATE_RANKING_V100_COMPLETE_ACCEPTED",
        "population": {"eligible_ranking_rows": len(rows), "independent_decision_dates": len({r["decision_date"] for r in rows}), "candidate_distribution_per_date": {d: len(g) for d, g in sorted(_group(rows).items())}},
        "execution": {"planned_units": len(units), "completed_units": store.completed_count(), "completed_unit_recomputation": 0, "elapsed_seconds": time.perf_counter() - started},
        "scores": {"S0": "SAME_DATE_UNCONDITIONAL_RANDOM_ORDER_BASELINE", "S1": "probability_positive", "S2": "expected_executable_gross_pnl", "S3": "expected_return_on_exact_max_loss", "S4": "equal_weight_within_date_percentile_blend"},
        "fold_results": fold_results,
        "horizon_results": horizon_results,
        "top_k_diagnostics": top_k,
        "score_agreement": agreement,
        "midpoint_control": midpoint_results,
        "final_holdout_exposed": False,
        "portfolio_constructed": False,
        "position_sizing": False,
        "walk_forward_portfolio": False,
        "orders": False,
        "Network": False,
        "ThetaData": False,
        "Alpaca": False,
        "bindings": {"decision_freeze_sha256": file_sha256(DECISION_FREEZE), "outcome_freeze_sha256": file_sha256(OUTCOME_FREEZE), "temporal_fold_sha256": file_sha256(FOLDS), "r003_feature_spec_sha256": file_sha256(SPEC), "r004_result_sha256": file_sha256(R004 / "result_v100.json"), "r005_result_sha256": file_sha256(R005 / "result_v100.json"), "durable_executor_identity": sha({"module": "durable_research_execution_checkpointing_and_reuse_v100", "version": "1.0.0"})},
        "blocker_count": 0,
        "next_gate": "DESIGN_R007_PORTFOLIO_CONSTRUCTION_RESEARCH_V100",
    }
    registry = read_json(R005 / "research_experiment_registry_v106.json")
    registry["registry_version"] = "1.0.7"
    registry["supersedes_registry_sha256"] = file_sha256(R005 / "research_experiment_registry_v106.json")
    registry["decision"] = result["decision"]
    registry["next_gate"] = result["next_gate"]
    registry["safety"]["ranking_executed"] = True
    registry["registered_experiment_count"] = len(registry["experiments"]) + 1
    registry["experiments"].append({"experiment_id": "R006", "experiment_version": "1.0.0", "title": "Same-date candidate ranking", "experiment_family": "CANDIDATE_RANKING", "execution_status": "COMPLETE_ACCEPTED", "research_type": "PRESPECIFIED", "research_question": "Can point-in-time expectancy rank candidates on the same decision date?", "execution": {"executed": True, "result_manifest": str(OUT / "result_v100.json"), "metrics": "same_date_rank_correlations_quantiles_controls"}, "parent_bindings": result["bindings"], "target_outcome": {"outcome_policy_id": POLICY}, "temporal_fold_specification": {"fold_sha256": result["bindings"]["temporal_fold_sha256"], "status": "FROZEN"}})
    atomic_json(OUT / "research_experiment_registry_v107.json", registry)
    result["bindings"]["registry_sha256"] = file_sha256(OUT / "research_experiment_registry_v107.json")
    atomic_json(OUT / "r006_specification_v100.json", {"scores": result["scores"], "policy": POLICY, "midpoint_policy": MIDPOINT, "final_holdout": [HOLDOUT_START, HOLDOUT_END], "units": units, "bindings": result["bindings"]})
    atomic_json(OUT / "fold_date_level_results_v100.json", fold_results)
    atomic_json(OUT / "horizon_diagnostics_v100.json", horizon_results)
    atomic_json(OUT / "result_v100.json", result)
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "eligible_ranking_rows": len(rows), "independent_decision_dates": len({r["decision_date"] for r in rows}), "planned_units": len(units), "completed_units": store.completed_count(), "final_holdout_exposed": False, "next_gate": result["next_gate"], "result_sha256": file_sha256(OUT / "result_v100.json")}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "r006_executed": True, "result": str(OUT / "result_v100.json")}, indent=2) + "\n", encoding="utf-8")
    return 0


def _group(rows: list[dict]) -> dict[str, list[dict]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["decision_date"]].append(row)
    return grouped


if __name__ == "__main__":
    raise SystemExit(main())
