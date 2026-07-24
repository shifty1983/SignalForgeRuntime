"""Read-only same-expiration expiration-close payoff feasibility ablation."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

from signalforge.engines.execution.historical_expiration_settlement import (
    SCHEMA_VERSION as ENGINE_SCHEMA_VERSION,
    ExpirationSettlementProxyPolicy,
    evaluate_expiration_close_proxy,
)

SCHEMA_VERSION = "signalforge_feature_native_same_expiration_settlement_feasibility_ablation.v1"
EXPECTED_LIFECYCLE_ROWS = 9154
EXPECTED_SAME_EXPIRATION_CANDIDATES = 7460
EXPECTED_BASELINE_TRAINING = 68262
WINDOWS = (3, 5, 10, 15, 30, 10_000)


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig", errors="ignore") as handle:
        for line in handle:
            if line.strip():
                value = json.loads(line)
                if isinstance(value, dict):
                    yield value


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]], fields: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader(); writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def date_text(value: Any) -> str:
    text = str(value or "").strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return ""


def structure_id(row: Mapping[str, Any]) -> str:
    return str(row.get("structure_id") or row.get("quote_outcome_id") or "")


def discover_latest_ready(repo_root: Path, filename: str) -> Path:
    candidates = sorted(repo_root.joinpath("artifacts").rglob(filename), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in candidates:
        try:
            if bool(read_json(path).get("is_ready")):
                return path
        except Exception:
            continue
    raise FileNotFoundError(f"No ready {filename} under {repo_root / 'artifacts'}")


def load_layer_paths(inventory_path: Path) -> tuple[Path | None, Path | None]:
    execution: Path | None = None
    raw: Path | None = None
    with inventory_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if str(row.get("selected_for_scan") or "").lower() != "true":
                continue
            path = Path(str(row.get("path") or ""))
            layer_type = str(row.get("layer_type") or "")
            layer_id = str(row.get("layer_id") or "")
            if layer_type == "execution_feature" and execution is None:
                execution = path
            if layer_id == "L01_raw_or_source_raw":
                raw = path
    return execution, raw


def row_underlying_key(row: Mapping[str, Any]) -> tuple[str, str] | None:
    symbol = str(row.get("underlying_symbol") or row.get("underlying") or row.get("symbol") or "").strip().upper()
    qdate = date_text(row.get("quote_date") or row.get("date"))
    return (symbol, qdate) if symbol and qdate else None


def scan_underlying_close_proxies(path: Path, needed: set[tuple[str, str]]) -> dict[tuple[str, str], list[float]]:
    values: dict[tuple[str, str], list[float]] = defaultdict(list)
    if not needed or not path.is_file():
        return values
    with path.open("r", encoding="utf-8-sig", errors="ignore") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict):
                continue
            key = row_underlying_key(row)
            if key not in needed:
                continue
            price = number(row.get("underlying_price") or row.get("underlying_close") or row.get("close"))
            if price is not None and price > 0:
                values[key].append(price)
    return values


def summarize_proxy(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"state": "missing", "observation_count": 0}
    median = statistics.median(values)
    low = min(values); high = max(values)
    tolerance = max(0.02, abs(median) * 0.0001)
    consistent = (high - low) <= tolerance + 1e-12
    return {
        "state": "complete" if consistent else "inconsistent",
        "observation_count": len(values),
        "median": median,
        "minimum": low,
        "maximum": high,
        "range": high - low,
        "tolerance": tolerance,
    }


def target_to_expiration_days(row: Mapping[str, Any]) -> int | None:
    target = date_text(row.get("target_exit_date"))
    expiration = date_text(row.get("earliest_expiration"))
    if not target or not expiration:
        return None
    return (datetime.strptime(expiration, "%Y-%m-%d").date() - datetime.strptime(target, "%Y-%m-%d").date()).days


def gap_bucket(days: int | None) -> str:
    if days is None: return "missing"
    if days <= 0: return "0_or_negative"
    if days <= 3: return "1_3_days"
    if days <= 5: return "4_5_days"
    if days <= 10: return "6_10_days"
    if days <= 15: return "11_15_days"
    if days <= 30: return "16_30_days"
    return "31_plus_days"


def scope_recommendation(raw_count: int, eligible_count: int) -> str:
    if raw_count < 100:
        return "insufficient_sample"
    coverage = eligible_count / raw_count if raw_count else 0.0
    return "eligible_scope" if coverage >= 0.80 else "review_low_coverage"


def aggregate_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    complete = [row for row in results if row.get("data_state") == "complete"]
    returns = [number(row.get("net_executable_adjusted_return")) for row in complete]
    returns = [x for x in returns if x is not None]
    pnls = [number(row.get("net_pnl_per_contract_dollars")) for row in complete]
    pnls = [x for x in pnls if x is not None]
    gains = sum(x for x in pnls if x > 0); losses = -sum(x for x in pnls if x < 0)
    return {
        "candidate_count": len(results),
        "complete_outcome_count": len(complete),
        "completion_rate": len(complete) / len(results) if results else 0.0,
        "average_adjusted_return": statistics.fmean(returns) if returns else None,
        "median_adjusted_return": statistics.median(returns) if returns else None,
        "win_rate": sum(1 for x in pnls if x > 0) / len(pnls) if pnls else None,
        "profit_factor": gains / losses if losses > 0 else None,
        "total_net_pnl_per_one_contract_dollars": sum(pnls),
        "pin_risk_within_0_05_count": sum(bool(row.get("pin_risk_within_0_05")) for row in complete),
        "pin_risk_within_0_10_count": sum(bool(row.get("pin_risk_within_0_10")) for row in complete),
    }


def partition_lifecycle_rows(rows) -> dict[str, Any]:
    """Partition lifecycle rows by mutually exclusive audit category.

    This intentionally gives audit category precedence over overlapping
    lifecycle_type metadata.  In particular, a price-kind transition may also
    be a multi-expiration structure but must remain counted in the price-kind
    exclusion bucket.
    """
    candidates: dict[str, dict[str, Any]] = {}
    input_category_counts = Counter()
    candidate_lifecycle_type_counts = Counter()
    excluded_category_counts = Counter()
    candidate_multi_expiration_count = 0
    unknown_lifecycle_category_count = 0
    lifecycle_input_count = 0
    for row in rows:
        lifecycle_input_count += 1
        category = str(row.get("lifecycle_audit_category") or "")
        lifecycle_type = str(row.get("lifecycle_type") or "")
        input_category_counts[category or "missing"] += 1
        if category == "same_expiration_quote_cessation_review":
            if lifecycle_type == "multi_expiration":
                candidate_multi_expiration_count += 1
                continue
            candidates[structure_id(row)] = row
            candidate_lifecycle_type_counts[lifecycle_type or "missing"] += 1
        elif category in {
            "multi_expiration_state_machine_required",
            "execution_price_kind_policy_required",
            "late_common_quote_policy_review",
        }:
            excluded_category_counts[category] += 1
        else:
            unknown_lifecycle_category_count += 1
    return {
        "lifecycle_input_count": lifecycle_input_count,
        "candidates": candidates,
        "input_category_counts": input_category_counts,
        "candidate_lifecycle_type_counts": candidate_lifecycle_type_counts,
        "excluded_category_counts": excluded_category_counts,
        "candidate_multi_expiration_count": candidate_multi_expiration_count,
        "unknown_lifecycle_category_count": unknown_lifecycle_category_count,
    }


def build_same_expiration_settlement_feasibility_ablation(*, repo_root: Path, output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    lifecycle_summary_path = discover_latest_ready(repo_root, "signalforge_exit_lifecycle_timing_audit_summary.json")
    lifecycle_summary = read_json(lifecycle_summary_path)
    lifecycle_rows_path = Path(str(lifecycle_summary["paths"]["rows_path"]))
    observability_summary_path = Path(str(lifecycle_summary["inputs"]["observability_summary_path"]))
    observability_summary = read_json(observability_summary_path)
    outcome_rows_path = Path(str(observability_summary["inputs"]["outcome_rows_path"]))
    baseline_coverage_path = Path(str(observability_summary["paths"]["strategy_horizon_coverage_path"]))
    continuity_summary_path = discover_latest_ready(repo_root, "signalforge_option_contract_continuity_identity_retention_audit_summary.json")
    continuity_summary = read_json(continuity_summary_path)
    inventory_path = Path(str(continuity_summary["paths"]["layer_inventory_path"]))
    execution_path, raw_path = load_layer_paths(inventory_path)
    if execution_path is None:
        execution_path = Path(str(continuity_summary.get("input_execution_feature_path") or ""))

    partition = partition_lifecycle_rows(read_jsonl(lifecycle_rows_path))
    lifecycle_input_count = partition["lifecycle_input_count"]
    candidates = partition["candidates"]
    input_category_counts = partition["input_category_counts"]
    candidate_lifecycle_type_counts = partition["candidate_lifecycle_type_counts"]
    excluded_category_counts = partition["excluded_category_counts"]
    candidate_multi_expiration_count = partition["candidate_multi_expiration_count"]
    unknown_lifecycle_category_count = partition["unknown_lifecycle_category_count"]

    source_rows: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(outcome_rows_path):
        rid = structure_id(row)
        if rid in candidates:
            source_rows[rid] = row

    needed_keys: set[tuple[str, str]] = set()
    for row in candidates.values():
        symbol = str(row.get("symbol") or "").strip().upper()
        expiration = date_text(row.get("earliest_expiration"))
        if symbol and expiration:
            needed_keys.add((symbol, expiration))

    execution_values = scan_underlying_close_proxies(execution_path, needed_keys) if execution_path else {}
    missing_after_execution = {key for key in needed_keys if not execution_values.get(key)}
    raw_values = scan_underlying_close_proxies(raw_path, missing_after_execution) if raw_path and missing_after_execution else {}

    proxy_rows: list[dict[str, Any]] = []
    proxy_map: dict[tuple[str, str], dict[str, Any]] = {}
    for key in sorted(needed_keys):
        source = "execution_feature"
        values = execution_values.get(key) or []
        if not values:
            source = "raw_or_source_raw"
            values = raw_values.get(key) or []
        summary = summarize_proxy(values)
        proxy_map[key] = {**summary, "source": source if values else "missing"}
        proxy_rows.append({"symbol": key[0], "expiration_date": key[1], "source": proxy_map[key]["source"], **summary})

    policy = ExpirationSettlementProxyPolicy()
    rows_path = output_dir / "signalforge_same_expiration_settlement_feasibility_rows.jsonl"
    sample_path = output_dir / "signalforge_same_expiration_settlement_feasibility_sample.jsonl"
    proxy_path = output_dir / "signalforge_expiration_underlying_close_proxy_audit.csv"
    timing_path = output_dir / "signalforge_same_expiration_settlement_timing_gap_counts.csv"
    scenario_path = output_dir / "signalforge_same_expiration_settlement_scenario_comparison.csv"
    scope_path = output_dir / "signalforge_same_expiration_settlement_by_strategy_horizon.csv"
    summary_path = output_dir / "signalforge_same_expiration_settlement_feasibility_ablation_summary.json"

    output_rows: list[dict[str, Any]] = []
    samples: list[dict[str, Any]] = []
    gap_counts = Counter(); state_counts = Counter(); source_counts = Counter()
    temporal_violations = 0; exact_expiration_violations = 0
    with rows_path.open("w", encoding="utf-8") as handle:
        for rid, lifecycle in candidates.items():
            source = source_rows.get(rid)
            days = target_to_expiration_days(lifecycle)
            gap_counts[gap_bucket(days)] += 1
            symbol = str(lifecycle.get("symbol") or "").strip().upper()
            expiration = date_text(lifecycle.get("earliest_expiration"))
            proxy = proxy_map.get((symbol, expiration), {"state": "missing", "source": "missing"})
            source_counts[str(proxy.get("source"))] += 1
            if source is None:
                result = {"data_state": "partial_source_outcome_row_missing", "outcome_state": "partial_source_outcome_row_missing"}
            elif proxy.get("state") == "missing":
                result = {"data_state": "partial_underlying_close_proxy_missing", "outcome_state": "partial_underlying_close_proxy_missing"}
            elif proxy.get("state") == "inconsistent":
                result = {"data_state": "partial_underlying_close_proxy_inconsistent", "outcome_state": "partial_underlying_close_proxy_inconsistent"}
            else:
                result = evaluate_expiration_close_proxy(row=source, underlying_close_proxy=proxy.get("median"), policy=policy)
            state_counts[str(result.get("data_state") or "unknown")] += 1
            decision = date_text(lifecycle.get("decision_date")); target = date_text(lifecycle.get("target_exit_date"))
            if expiration and decision and expiration <= decision:
                temporal_violations += 1
            if days is not None and days < 0:
                exact_expiration_violations += 1
            enriched = {
                "structure_id": rid,
                "symbol": symbol,
                "strategy": lifecycle.get("strategy"),
                "holding_period_days": lifecycle.get("holding_period_days"),
                "decision_date": decision,
                "target_exit_date": target,
                "expiration_date": expiration,
                "outcome_date": expiration,
                "outcome_availability_date": expiration,
                "target_to_expiration_days": days,
                "target_to_expiration_bucket": gap_bucket(days),
                "underlying_close_proxy_source": proxy.get("source"),
                "underlying_close_proxy_state": proxy.get("state"),
                "underlying_close_proxy_observation_count": proxy.get("observation_count", 0),
                "underlying_close_proxy": proxy.get("median"),
                "official_settlement_value_used": False,
                "lifecycle_policy_authorized": False,
                **{k: v for k, v in result.items() if k != "leg_observations"},
            }
            output_rows.append(enriched)
            handle.write(json.dumps(enriched, sort_keys=True, default=str) + "\n")
            if len(samples) < 200:
                samples.append({**enriched, "leg_observations": result.get("leg_observations")})
    sample_path.write_text("".join(json.dumps(row, sort_keys=True, default=str) + "\n" for row in samples), encoding="utf-8")
    write_csv(proxy_path, proxy_rows, ("symbol","expiration_date","source","state","observation_count","median","minimum","maximum","range","tolerance"))
    write_csv(timing_path, [{"target_to_expiration_bucket": key, "candidate_count": value, "fraction": value / len(candidates) if candidates else 0.0} for key, value in sorted(gap_counts.items())], ("target_to_expiration_bucket","candidate_count","fraction"))

    scenario_rows: list[dict[str, Any]] = []
    scenario_results: dict[int, list[dict[str, Any]]] = {}
    for window in WINDOWS:
        selected = [row for row in output_rows if isinstance(row.get("target_to_expiration_days"), int) and 0 <= int(row["target_to_expiration_days"]) <= window]
        scenario_results[window] = [row for row in selected if row.get("data_state") == "complete"]
        label = "all_exact_expiration_proxy" if window == 10_000 else f"target_to_expiration_le_{window}_days"
        scenario_rows.append({"scenario_id": label, "maximum_target_to_expiration_days": None if window == 10_000 else window, **aggregate_metrics(selected)})
    write_csv(scenario_path, scenario_rows, ("scenario_id","maximum_target_to_expiration_days","candidate_count","complete_outcome_count","completion_rate","average_adjusted_return","median_adjusted_return","win_rate","profit_factor","total_net_pnl_per_one_contract_dollars","pin_risk_within_0_05_count","pin_risk_within_0_10_count"))

    baseline: dict[tuple[str, int], dict[str, Any]] = {}
    with baseline_coverage_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            try: horizon = int(float(row.get("holding_period_days") or 0))
            except ValueError: continue
            baseline[(str(row.get("strategy") or ""), horizon)] = row
    additions: dict[tuple[str, int, int], int] = Counter()
    for window, selected in scenario_results.items():
        for row in selected:
            try: horizon = int(float(row.get("holding_period_days") or 0))
            except ValueError: continue
            additions[(str(row.get("strategy") or ""), horizon, window)] += 1
    scope_rows: list[dict[str, Any]] = []
    for (strategy, horizon), base in sorted(baseline.items()):
        raw_count = int(float(base.get("raw_candidate_count") or 0))
        baseline_count = int(float(base.get("training_eligible_count") or 0))
        baseline_rec = str(base.get("scope_recommendation") or "")
        for window in WINDOWS:
            add = additions.get((strategy, horizon, window), 0)
            projected = baseline_count + add
            scope_rows.append({
                "strategy": strategy,
                "holding_period_days": horizon,
                "scenario_id": "all_exact_expiration_proxy" if window == 10_000 else f"target_to_expiration_le_{window}_days",
                "raw_candidate_count": raw_count,
                "baseline_training_eligible_count": baseline_count,
                "settlement_proxy_complete_add_count": add,
                "projected_training_eligible_count": projected,
                "baseline_training_coverage": baseline_count / raw_count if raw_count else 0.0,
                "projected_training_coverage": projected / raw_count if raw_count else 0.0,
                "baseline_scope_recommendation": baseline_rec,
                "projected_scope_recommendation_if_hold_to_expiration_authorized": scope_recommendation(raw_count, projected),
            })
    write_csv(scope_path, scope_rows, ("strategy","holding_period_days","scenario_id","raw_candidate_count","baseline_training_eligible_count","settlement_proxy_complete_add_count","projected_training_eligible_count","baseline_training_coverage","projected_training_coverage","baseline_scope_recommendation","projected_scope_recommendation_if_hold_to_expiration_authorized"))

    checks = {
        "lifecycle_rows_9154": lifecycle_input_count == EXPECTED_LIFECYCLE_ROWS,
        "same_expiration_candidates_7460": len(candidates) == EXPECTED_SAME_EXPIRATION_CANDIDATES,
        "baseline_training_68262": int(observability_summary.get("training_eligible_row_count") or 0) == EXPECTED_BASELINE_TRAINING,
        "source_candidate_rows_complete": len(source_rows) == len(candidates),
        "all_candidates_classified": sum(state_counts.values()) == len(candidates),
        "multi_expiration_not_processed": excluded_category_counts.get("multi_expiration_state_machine_required", 0) == 1587,
        "price_kind_not_processed": excluded_category_counts.get("execution_price_kind_policy_required", 0) == 3,
        "late_common_quote_not_processed": excluded_category_counts.get("late_common_quote_policy_review", 0) == 104,
        "same_expiration_candidate_multi_expiration_zero": candidate_multi_expiration_count == 0,
        "unknown_lifecycle_categories_zero": unknown_lifecycle_category_count == 0,
        "lifecycle_category_partition_complete": (
            len(candidates)
            + sum(excluded_category_counts.values())
            + candidate_multi_expiration_count
            + unknown_lifecycle_category_count
            == lifecycle_input_count
        ),
        "expiration_after_decision_violations_zero": temporal_violations == 0,
        "target_after_expiration_violations_zero": exact_expiration_violations == 0,
        "official_settlement_not_claimed": all(not bool(row.get("official_settlement_value_used")) for row in output_rows),
        "lifecycle_policy_not_authorized": all(not bool(row.get("lifecycle_policy_authorized")) for row in output_rows),
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    summary = {
        "adapter_type": "feature_native_same_expiration_settlement_feasibility_ablation_builder",
        "artifact_type": "signalforge_same_expiration_settlement_feasibility_ablation",
        "contract": "same_expiration_settlement_feasibility_ablation",
        "schema_version": SCHEMA_VERSION,
        "engine_schema_version": ENGINE_SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_lifecycle_row_count": lifecycle_input_count,
        "input_candidate_row_count": len(candidates),
        "input_lifecycle_category_counts": dict(sorted(input_category_counts.items())),
        "candidate_lifecycle_type_counts": dict(sorted(candidate_lifecycle_type_counts.items())),
        "excluded_lifecycle_category_counts": dict(sorted(excluded_category_counts.items())),
        "candidate_multi_expiration_count": candidate_multi_expiration_count,
        "unknown_lifecycle_category_count": unknown_lifecycle_category_count,
        "candidate_state_counts": dict(sorted(state_counts.items())),
        "target_to_expiration_bucket_counts": dict(sorted(gap_counts.items())),
        "underlying_close_proxy_source_counts": dict(sorted(source_counts.items())),
        "underlying_close_proxy_key_count": len(needed_keys),
        "scenario_summaries": {row["scenario_id"]: {k: v for k, v in row.items() if k != "scenario_id"} for row in scenario_rows},
        "policy": policy.contract(),
        "official_settlement_source": "not_available_or_used; option-row underlying_price on expiration date is an EOD close proxy only",
        "lifecycle_policy_state": "ablation_only_not_authorized_for_training",
        "inputs": {
            "lifecycle_summary_path": str(lifecycle_summary_path),
            "lifecycle_rows_path": str(lifecycle_rows_path),
            "observability_summary_path": str(observability_summary_path),
            "outcome_rows_path": str(outcome_rows_path),
            "baseline_coverage_path": str(baseline_coverage_path),
            "continuity_summary_path": str(continuity_summary_path),
            "layer_inventory_path": str(inventory_path),
            "execution_option_rows_path": str(execution_path) if execution_path else None,
            "raw_option_rows_path": str(raw_path) if raw_path else None,
        },
        "input_hashes": {
            "lifecycle_summary_path": sha256(lifecycle_summary_path),
            "lifecycle_rows_path": sha256(lifecycle_rows_path),
            "observability_summary_path": sha256(observability_summary_path),
            "outcome_rows_path": sha256(outcome_rows_path),
            "baseline_coverage_path": sha256(baseline_coverage_path),
            "continuity_summary_path": sha256(continuity_summary_path),
            "layer_inventory_path": sha256(inventory_path),
        },
        "paths": {
            "rows_path": str(rows_path),
            "sample_path": str(sample_path),
            "underlying_close_proxy_audit_path": str(proxy_path),
            "timing_gap_counts_path": str(timing_path),
            "scenario_comparison_path": str(scenario_path),
            "strategy_horizon_path": str(scope_path),
            "summary_path": str(summary_path),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "paper_candidate_lock_authorized": False,
        "recommended_next_action": "review_close_proxy_availability_timing_and_economics_then_define_strategy_specific_hold_to_expiration_policy_or_keep_quarantined",
    }
    write_json(summary_path, summary)
    return summary
