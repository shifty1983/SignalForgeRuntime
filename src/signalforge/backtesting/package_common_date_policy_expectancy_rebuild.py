from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from signalforge.engines.execution.lifecycle_policy import (
    LifecycleAuthorization,
    default_lifecycle_policy_catalog,
)
from signalforge.engines.strategy_selection.policy_aware_walk_forward_expectancy import (
    SCHEMA_VERSION as ENGINE_SCHEMA_VERSION,
    StreamingPriorOnlyPolicyExpectancy,
    TrainingObservation,
)

SCHEMA_VERSION = "signalforge_package_common_date_policy_expectancy_rebuild.v1"
LIFECYCLE_POLICY_ID = "scheduled_close_common_date.planning_25pct_fees.v1"
PLANNING_POLICY_ID = "planning_25pct_adverse_half_spread_fees_v1"
COST_POLICY_IDS = (
    PLANNING_POLICY_ID,
    "conservative_50pct_adverse_half_spread_fees_v1",
    "full_bid_ask_fees_stress",
)


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def finite(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def row_id(row: Mapping[str, Any]) -> str:
    for key in ("quote_outcome_id", "leg_selection_id", "source_leg_selection_id", "strategy_candidate_id"):
        value = clean(row.get(key))
        if value:
            return value
    return "|".join(
        (
            clean(row.get("decision_date") or row.get("date"))[:10],
            clean(row.get("symbol")).upper(),
            clean(row.get("strategy") or row.get("strategy_name")),
            clean(row.get("holding_period_days")),
        )
    )


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"Expected object at {path}:{line_number}")
            yield value


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fields: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        ordered: list[str] = []
        seen: set[str] = set()
        for row in rows:
            for key in row:
                if key not in seen:
                    seen.add(key)
                    ordered.append(key)
        fields = ordered
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def discover_ready_rebuild_summary(repo_root: Path) -> Path:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_scheduled_close_common_date_rebuild_summary.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        if not summary.get("is_ready") or int(summary.get("blocker_count") or 0) != 0:
            continue
        policy = summary.get("lifecycle_policy") or {}
        if clean(policy.get("policy_id")) != LIFECYCLE_POLICY_ID:
            continue
        paths = summary.get("paths") or {}
        scheduled = Path(clean(paths.get("scheduled_rows_path")))
        training = Path(clean(paths.get("training_rows_path")))
        if scheduled.is_file() and training.is_file():
            return path
    raise FileNotFoundError("No ready package-level scheduled-close rebuild summary was found below artifacts.")


class EvaluationStats:
    def __init__(self) -> None:
        self.values: list[float] = []

    def add(self, value: float | None) -> None:
        if value is not None:
            self.values.append(value)

    def metrics(self) -> dict[str, Any]:
        if not self.values:
            return {
                "count": 0,
                "average_return": None,
                "median_return": None,
                "win_rate": None,
                "profit_factor": None,
                "gross_profit": 0.0,
                "gross_loss_abs": 0.0,
            }
        gains = sum(max(value, 0.0) for value in self.values)
        losses = -sum(min(value, 0.0) for value in self.values)
        return {
            "count": len(self.values),
            "average_return": statistics.fmean(self.values),
            "median_return": statistics.median(self.values),
            "win_rate": sum(value > 0 for value in self.values) / len(self.values),
            "profit_factor": gains / losses if losses > 0 else None,
            "gross_profit": gains,
            "gross_loss_abs": losses,
        }


def _policy_return(row: Mapping[str, Any], policy_id: str) -> float | None:
    if policy_id == PLANNING_POLICY_ID:
        direct = finite(row.get("strategy_adjusted_return"))
        if direct is not None:
            return direct
    policies = row.get("execution_policy_outcomes") or {}
    result = policies.get(policy_id) if isinstance(policies, Mapping) else None
    if not isinstance(result, Mapping) or clean(result.get("data_state")) != "complete":
        return None
    return finite(result.get("net_executable_adjusted_return"))


def _rank_buckets(scored_rows: Sequence[dict[str, Any]], bucket_count: int = 10) -> dict[str, int]:
    ranked = sorted(
        (row for row in scored_rows if finite(row.get("expectancy_score")) is not None),
        key=lambda row: (float(row["expectancy_score"]), row_id(row)),
    )
    assignments: dict[str, int] = {}
    total = len(ranked)
    for index, row in enumerate(ranked):
        bucket = min(bucket_count, int(index * bucket_count / total) + 1) if total else 0
        assignments[row_id(row)] = bucket
    return assignments


def _spearman_bucket_average(rows: Sequence[Mapping[str, Any]]) -> float | None:
    pairs = [(finite(row.get("bucket")), finite(row.get("average_return"))) for row in rows]
    pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
    if len(pairs) < 2:
        return None
    xs = [x for x, _ in pairs]
    ys = [y for _, y in pairs]
    mean_x = statistics.fmean(xs)
    mean_y = statistics.fmean(ys)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in pairs)
    denominator = math.sqrt(sum((x - mean_x) ** 2 for x in xs) * sum((y - mean_y) ** 2 for y in ys))
    return numerator / denominator if denominator else None


def build_policy_expectancy(
    *,
    repo_root: Path,
    output_dir: Path,
    minimum_sample_count: int = 20,
    shrinkage_prior_count: float = 40.0,
) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    source_summary_path = discover_ready_rebuild_summary(repo_root)
    source_summary = read_json(source_summary_path)
    source_paths = source_summary["paths"]
    scheduled_rows_path = Path(clean(source_paths["scheduled_rows_path"]))
    training_rows_path = Path(clean(source_paths["training_rows_path"]))

    catalog = {contract.policy_id: contract for contract in default_lifecycle_policy_catalog()}
    contract = catalog[LIFECYCLE_POLICY_ID]
    contract_errors = contract.validate()
    if contract_errors or contract.authorization != LifecycleAuthorization.TRAINING_AUTHORIZED:
        raise RuntimeError(f"Lifecycle policy contract is not training-ready: {contract_errors}")

    source_rows = list(iter_jsonl(scheduled_rows_path))
    training_rows = list(iter_jsonl(training_rows_path))
    source_ids = [row_id(row) for row in source_rows]
    training_ids = [row_id(row) for row in training_rows]
    duplicate_source_count = len(source_ids) - len(set(source_ids))
    duplicate_training_count = len(training_ids) - len(set(training_ids))

    observations: list[TrainingObservation] = []
    invalid_training_count = 0
    policy_mismatch_count = 0
    for row in training_rows:
        value = finite(row.get("strategy_adjusted_return"))
        policy_id = clean(row.get("lifecycle_policy_id"))
        if value is None or clean(row.get("data_state")) != "complete":
            invalid_training_count += 1
            continue
        if policy_id != LIFECYCLE_POLICY_ID:
            policy_mismatch_count += 1
            continue
        observations.append(
            TrainingObservation(
                entry_id=row_id(row),
                policy_id=policy_id,
                availability_date=clean(row.get("outcome_availability_date") or row.get("outcome_date"))[:10],
                decision_date=clean(row.get("decision_date") or row.get("date"))[:10],
                adjusted_return=value,
                row=row,
            )
        )

    estimator = StreamingPriorOnlyPolicyExpectancy(
        policy_id=LIFECYCLE_POLICY_ID,
        minimum_sample_count=minimum_sample_count,
        shrinkage_prior_count=shrinkage_prior_count,
    )
    scores, engine_diagnostics = estimator.score(
        query_rows=source_rows,
        observations=observations,
        entry_id_getter=row_id,
    )
    score_by_id = {score.entry_id: score.to_dict() for score in scores}

    rows_path = output_dir / "signalforge_scheduled_close_policy_aware_expectancy_rows.jsonl"
    sample_path = output_dir / "signalforge_scheduled_close_policy_aware_expectancy_sample.jsonl"
    summary_path = output_dir / "signalforge_scheduled_close_policy_aware_expectancy_summary.json"
    scope_path = output_dir / "signalforge_scheduled_close_policy_aware_expectancy_scope_distribution.csv"
    rank_path = output_dir / "signalforge_scheduled_close_policy_aware_expectancy_rank_bucket_evaluation.csv"
    year_rank_path = output_dir / "signalforge_scheduled_close_policy_aware_expectancy_year_rank_bucket_evaluation.csv"
    strategy_path = output_dir / "signalforge_scheduled_close_policy_aware_expectancy_strategy_horizon_evaluation.csv"
    state_path = output_dir / "signalforge_scheduled_close_policy_aware_expectancy_state_evaluation.csv"

    enriched_rows: list[dict[str, Any]] = []
    state_counts: Counter[str] = Counter()
    scope_counts: Counter[str] = Counter()
    sample: list[dict[str, Any]] = []
    missing_score_count = 0
    with rows_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in source_rows:
            rid = row_id(row)
            score = score_by_id.get(rid)
            if score is None:
                missing_score_count += 1
                continue
            enriched = dict(row)
            enriched.update(score)
            enriched["expectancy_training_target_policy_id"] = PLANNING_POLICY_ID
            enriched["expectancy_lifecycle_policy_id"] = LIFECYCLE_POLICY_ID
            enriched["expectancy_training_negative_outcomes_retained"] = True
            enriched["expectancy_scope_quarantine_applied"] = False
            enriched_rows.append(enriched)
            handle.write(json.dumps(enriched, sort_keys=True, default=str) + "\n")
            state_counts[clean(enriched.get("expectancy_state"))] += 1
            scope_counts[clean(enriched.get("expectancy_scope"))] += 1
            if len(sample) < 250:
                sample.append(enriched)
    with sample_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in sample:
            handle.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    bucket_by_id = _rank_buckets(enriched_rows, bucket_count=10)
    rank_stats: dict[tuple[str, int], EvaluationStats] = defaultdict(EvaluationStats)
    year_rank_stats: dict[tuple[str, int, str], EvaluationStats] = defaultdict(EvaluationStats)
    strategy_stats: dict[tuple[str, int, str], EvaluationStats] = defaultdict(EvaluationStats)
    state_stats: dict[tuple[str, str], EvaluationStats] = defaultdict(EvaluationStats)
    scored_realized_count = 0
    for row in enriched_rows:
        bucket = bucket_by_id.get(row_id(row))
        if bucket is None:
            continue
        year = clean(row.get("decision_date") or row.get("date"))[:4]
        strategy = clean(row.get("strategy") or row.get("strategy_name"))
        try:
            horizon = int(row.get("holding_period_days") or 0)
        except (TypeError, ValueError):
            horizon = 0
        state = clean(row.get("expectancy_state"))
        has_any = False
        for policy_id in COST_POLICY_IDS:
            value = _policy_return(row, policy_id)
            if value is None:
                continue
            has_any = True
            rank_stats[(policy_id, bucket)].add(value)
            year_rank_stats[(policy_id, bucket, year)].add(value)
            strategy_stats[(strategy, horizon, policy_id)].add(value)
            state_stats[(state, policy_id)].add(value)
        scored_realized_count += int(has_any)

    rank_rows: list[dict[str, Any]] = []
    for (policy_id, bucket), stats in sorted(rank_stats.items()):
        rank_rows.append({"cost_policy_id": policy_id, "bucket": bucket, **stats.metrics()})
    year_rank_rows: list[dict[str, Any]] = []
    for (policy_id, bucket, year), stats in sorted(year_rank_stats.items()):
        year_rank_rows.append({"cost_policy_id": policy_id, "bucket": bucket, "decision_year": year, **stats.metrics()})
    strategy_rows: list[dict[str, Any]] = []
    for (strategy, horizon, policy_id), stats in sorted(strategy_stats.items()):
        strategy_rows.append({"strategy": strategy, "holding_period_days": horizon, "cost_policy_id": policy_id, **stats.metrics()})
    state_rows: list[dict[str, Any]] = []
    for (state, policy_id), stats in sorted(state_stats.items()):
        state_rows.append({"expectancy_state": state, "cost_policy_id": policy_id, **stats.metrics()})
    scope_rows = [{"expectancy_scope": key, "row_count": value} for key, value in sorted(scope_counts.items())]
    write_csv(rank_path, rank_rows)
    write_csv(year_rank_path, year_rank_rows)
    write_csv(strategy_path, strategy_rows)
    write_csv(state_path, state_rows)
    write_csv(scope_path, scope_rows)

    planning_rank_rows = [row for row in rank_rows if row["cost_policy_id"] == PLANNING_POLICY_ID]
    planning_bucket_means = {int(row["bucket"]): finite(row.get("average_return")) for row in planning_rank_rows}
    top_bottom_spread = None
    if planning_bucket_means.get(10) is not None and planning_bucket_means.get(1) is not None:
        top_bottom_spread = planning_bucket_means[10] - planning_bucket_means[1]

    expected_scheduled_count = int((source_summary.get("category_counts") or {}).get("scheduled_same_expiration_rows") or len(source_rows))
    expected_training_count = int((source_summary.get("category_counts") or {}).get("training_eligible_rows") or len(training_rows))
    checks = {
        "source_rebuild_ready": bool(source_summary.get("is_ready")) and int(source_summary.get("blocker_count") or 0) == 0,
        "lifecycle_contract_valid": not contract_errors,
        "lifecycle_contract_training_authorized": contract.authorization == LifecycleAuthorization.TRAINING_AUTHORIZED,
        "scheduled_row_count_matches_source_summary": len(source_rows) == expected_scheduled_count,
        "training_row_count_matches_source_summary": len(training_rows) == expected_training_count,
        "all_source_rows_scored": len(enriched_rows) == len(source_rows) and missing_score_count == 0,
        "duplicate_source_ids_zero": duplicate_source_count == 0,
        "duplicate_training_ids_zero": duplicate_training_count == 0,
        "invalid_training_rows_zero": invalid_training_count == 0,
        "training_policy_mismatch_zero": policy_mismatch_count == 0,
        "future_visibility_violations_zero": int(engine_diagnostics["future_visibility_violation_count"]) == 0,
        "current_row_visibility_violations_zero": int(engine_diagnostics["current_row_visibility_violation_count"]) == 0,
        "all_training_signs_retained": (
            int(engine_diagnostics["training_negative_count"])
            + int(engine_diagnostics["training_zero_count"])
            + int(engine_diagnostics["training_positive_count"])
            == len(training_rows)
        ),
        "negative_outcomes_present": int(engine_diagnostics["training_negative_count"]) > 0,
        "performance_admission_gate_absent": all(not bool(row.get("expectancy_scope_quarantine_applied")) for row in enriched_rows),
        "rank_bucket_output_present": bool(rank_rows),
        "canonical_mutation_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    summary = {
        "adapter_type": "package_common_date_policy_expectancy_rebuild_builder",
        "artifact_type": "signalforge_scheduled_close_policy_aware_walk_forward_expectancy",
        "contract": "scheduled_close_policy_aware_walk_forward_expectancy",
        "schema_version": SCHEMA_VERSION,
        "engine_schema_version": ENGINE_SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_scheduled_row_count": len(source_rows),
        "training_observation_count": len(training_rows),
        "output_score_row_count": len(enriched_rows),
        "scored_row_with_any_realized_cost_outcome_count": scored_realized_count,
        "expectancy_state_counts": dict(sorted(state_counts.items())),
        "expectancy_scope_counts": dict(sorted(scope_counts.items())),
        "engine_diagnostics": engine_diagnostics,
        "rank_diagnostics": {
            "planning_bucket_average_spearman": _spearman_bucket_average(planning_rank_rows),
            "planning_top_decile_minus_bottom_decile_average_return": top_bottom_spread,
            "planning_rank_bucket_count": len(planning_rank_rows),
            "interpretation": "descriptive forward discrimination only; no positivity admission gate",
        },
        "training_contract": {
            "lifecycle_policy_id": LIFECYCLE_POLICY_ID,
            "training_target_cost_policy_id": PLANNING_POLICY_ID,
            "minimum_sample_count": minimum_sample_count,
            "shrinkage_prior_count": shrinkage_prior_count,
            "scope_ladder": ["symbol_strategy_horizon", "strategy_horizon", "strategy", "policy"],
            "availability_rule": "outcome_availability_date_strictly_before_decision_date",
            "negative_zero_positive_outcomes_retained": True,
            "performance_admission_gate": "none",
            "one_outcome_per_entry_policy": True,
        },
        "cost_policy_evaluation_ids": list(COST_POLICY_IDS),
        "inputs": {
            "source_rebuild_summary_path": str(source_summary_path),
            "source_rebuild_summary_sha256": sha256(source_summary_path),
            "scheduled_rows_path": str(scheduled_rows_path),
            "scheduled_rows_sha256": sha256(scheduled_rows_path),
            "training_rows_path": str(training_rows_path),
            "training_rows_sha256": sha256(training_rows_path),
        },
        "paths": {
            "rows_path": str(rows_path),
            "sample_path": str(sample_path),
            "summary_path": str(summary_path),
            "scope_distribution_path": str(scope_path),
            "rank_bucket_evaluation_path": str(rank_path),
            "year_rank_bucket_evaluation_path": str(year_rank_path),
            "strategy_horizon_evaluation_path": str(strategy_path),
            "state_evaluation_path": str(state_path),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "paper_candidate_lock_authorized": False,
        "recommended_next_action": (
            "review prior-only rank discrimination, then enumerate all rule-compliant entry structures"
            if not blockers
            else "resolve scheduled-close policy-aware expectancy blockers"
        ),
    }
    write_json(summary_path, summary)
    return summary
