"""Read-only exit-timing policy ablation for retained historical structures."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Any

from signalforge.engines.execution.historical_exit_timing_policy import (
    SCHEMA_VERSION as ENGINE_SCHEMA_VERSION,
    TimingCandidate,
    TimingPolicy,
    candidates_from_common_date_row,
    default_timing_policies,
    parse_date,
    select_timing_candidate,
    timing_policy_accepts_lifecycle,
)
from signalforge.engines.execution.held_contract_retention import (
    contract_key,
    dte,
    normalize_option_symbol,
)
from signalforge.engines.execution.historical_executable_outcome import (
    PLANNING_POLICY_ID,
    default_historical_fill_policies,
    evaluate_policy_set,
)

SCHEMA_VERSION = "signalforge_feature_native_exit_timing_policy_ablation.v1"
EXPECTED_LIFECYCLE_ROWS = 9_154
EXPECTED_SAME_EXPIRATION = 7_460
EXPECTED_MULTI_EXPIRATION = 1_587
EXPECTED_LATE = 104
EXPECTED_PRICE_KIND = 3
EXPECTED_BOUNDED_EXTENSION = 48
EXPECTED_BASELINE_TRAINING = 68_262


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"Expected JSON object at {path}:{line_number}")
            yield value


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), sort_keys=True, default=str) + "\n")
            count += 1
    return count


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fields: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        fields_list: list[str] = []
        seen: set[str] = set()
        for row in rows:
            for key in row:
                if key not in seen:
                    fields_list.append(key)
                    seen.add(key)
        fields = fields_list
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


def latest_summary(repo_root: Path, filename: str, predicate) -> Path:
    candidates = sorted(repo_root.joinpath("artifacts").rglob(filename), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in candidates:
        try:
            value = read_json(path)
        except Exception:
            continue
        if predicate(value):
            return path
    raise FileNotFoundError(f"No retained {filename} satisfied the required contract.")


def discover_inputs(repo_root: Path) -> dict[str, Path]:
    lifecycle_summary_path = latest_summary(
        repo_root,
        "signalforge_exit_lifecycle_timing_audit_summary.json",
        lambda value: bool(value.get("is_ready")) and int(value.get("input_row_count") or 0) == EXPECTED_LIFECYCLE_ROWS,
    )
    lifecycle_summary = read_json(lifecycle_summary_path)
    lifecycle_rows_path = Path(clean((lifecycle_summary.get("paths") or {}).get("rows_path")))

    observability_summary_path = Path(clean((lifecycle_summary.get("inputs") or {}).get("observability_summary_path")))
    if not observability_summary_path.is_file():
        observability_summary_path = latest_summary(
            repo_root,
            "signalforge_historical_executable_outcome_observability_resolution_summary.json",
            lambda value: bool(value.get("is_ready")) and int(value.get("training_eligible_row_count") or 0) == EXPECTED_BASELINE_TRAINING,
        )
    observability_summary = read_json(observability_summary_path)
    coverage_path = Path(clean((observability_summary.get("paths") or {}).get("strategy_horizon_coverage_path")))

    repair_summary_path = latest_summary(
        repo_root,
        "signalforge_held_contract_retention_repair_summary.json",
        lambda value: int(value.get("strict_repair_candidate_count") or 0) == 2_543 and int(value.get("output_row_count") or 0) == 77_470,
    )
    repair_summary = read_json(repair_summary_path)
    outcome_rows_path = Path(clean((repair_summary.get("paths") or {}).get("rows_path")))

    target_summary_path = latest_summary(
        repo_root,
        "signalforge_target_relative_contract_continuity_audit_summary.json",
        lambda value: bool(value.get("is_ready")) and int(value.get("input_deep_audited_structure_count") or 0) == 11_745,
    )
    target_summary = read_json(target_summary_path)
    target_repair_manifest_path = Path(clean((target_summary.get("paths") or {}).get("repair_manifest_path")))

    continuity_summary_path = Path(clean(target_summary.get("input_continuity_summary_path")))
    if not continuity_summary_path.is_file():
        continuity_summary_path = latest_summary(
            repo_root,
            "signalforge_option_contract_continuity_identity_retention_audit_summary.json",
            lambda value: bool(value.get("is_ready")) and int(value.get("input_structure_count") or 0) == 77_470,
        )
    continuity_summary = read_json(continuity_summary_path)
    continuity_paths = continuity_summary.get("paths") or {}

    paths = {
        "lifecycle_summary_path": lifecycle_summary_path,
        "lifecycle_rows_path": lifecycle_rows_path,
        "observability_summary_path": observability_summary_path,
        "coverage_path": coverage_path,
        "repair_summary_path": repair_summary_path,
        "outcome_rows_path": outcome_rows_path,
        "target_summary_path": target_summary_path,
        "target_repair_manifest_path": target_repair_manifest_path,
        "continuity_summary_path": continuity_summary_path,
        "common_date_audit_path": Path(clean(continuity_paths.get("common_date_audit_path"))),
        "layer_scan_summary_path": Path(clean(continuity_paths.get("layer_scan_summary_path"))),
        "sqlite_index_path": Path(clean(continuity_paths.get("sqlite_index_path"))),
    }
    for label, path in paths.items():
        if not path.is_file():
            raise FileNotFoundError(f"Required retained input is missing ({label}): {path}")
    return paths


def load_candidates(paths: Mapping[str, Path]) -> tuple[dict[str, dict[str, Any]], Counter[str]]:
    candidates: dict[str, dict[str, Any]] = {}
    counts: Counter[str] = Counter()
    for row in read_jsonl(paths["lifecycle_rows_path"]):
        structure_id = clean(row.get("structure_id"))
        category = clean(row.get("lifecycle_audit_category"))
        if not structure_id:
            continue
        counts[category] += 1
        candidates[structure_id] = dict(row)
    for row in read_jsonl(paths["target_repair_manifest_path"]):
        if clean(row.get("recommended_action")) != "bounded_extension_policy_candidate":
            continue
        structure_id = clean(row.get("structure_id"))
        if not structure_id:
            continue
        counts["bounded_extension_policy_candidate"] += 1
        candidates[structure_id] = {**dict(row), "lifecycle_audit_category": "bounded_extension_policy_candidate"}
    return candidates, counts


def load_common_date_candidates(
    path: Path,
    *,
    candidate_ids: set[str],
    layer_types: Mapping[str, str],
) -> dict[str, list[TimingCandidate]]:
    result: dict[str, list[TimingCandidate]] = defaultdict(list)
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle):
            structure_id = clean(row.get("structure_id"))
            if structure_id not in candidate_ids:
                continue
            layer_id = clean(row.get("layer_id"))
            enriched = dict(row)
            enriched["layer_type"] = layer_types.get(layer_id, clean(row.get("layer_type")))
            result[structure_id].extend(candidates_from_common_date_row(enriched))
    return result


def load_source_rows(path: Path, candidate_ids: set[str]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(path):
        structure_id = clean(row.get("quote_outcome_id") or row.get("structure_id"))
        if structure_id in candidate_ids:
            result[structure_id] = row
    return result


def load_market_sessions(connection: sqlite3.Connection, execution_layers: Sequence[str]) -> list[str]:
    placeholders = ",".join("?" for _ in execution_layers)
    if not placeholders:
        return []
    rows = connection.execute(
        f"SELECT DISTINCT quote_date FROM quotes WHERE layer_id IN ({placeholders}) ORDER BY quote_date",
        tuple(execution_layers),
    ).fetchall()
    return [clean(row[0]) for row in rows if row and clean(row[0])]


def previous_session(target_date: Any, sessions: Sequence[str]) -> str:
    target = parse_date(target_date)
    if target is None:
        return ""
    previous = ""
    for text in sessions:
        value = parse_date(text)
        if value is None:
            continue
        if value >= target:
            break
        previous = text
    return previous


def query_quote(
    connection: sqlite3.Connection,
    *,
    layer_id: str,
    quote_date: str,
    option_symbol: str,
    identity: str,
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT layer_id, layer_type, source_path, option_symbol_norm, contract_key,
               quote_date, bid, ask, mid, volume, open_interest, delta
          FROM quotes
         WHERE layer_id = ? AND quote_date = ? AND quote_complete = 1
           AND (option_symbol_norm = ? OR contract_key = ?)
         ORDER BY CASE WHEN option_symbol_norm = ? THEN 0 ELSE 1 END
         LIMIT 1
        """,
        (layer_id, quote_date, option_symbol, identity, option_symbol),
    ).fetchone()
    if row is None:
        return None
    fields = ("layer_id", "layer_type", "source_path", "option_symbol_norm", "contract_key", "quote_date", "bid", "ask", "mid", "volume", "open_interest", "delta")
    return dict(zip(fields, row))


def build_exit_legs(
    *,
    row: Mapping[str, Any],
    candidate: TimingCandidate,
    connection: sqlite3.Connection,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    selected_legs = [dict(leg) for leg in row.get("selected_legs") or [] if isinstance(leg, Mapping)]
    underlying = clean(row.get("symbol") or row.get("underlying_symbol")).upper()
    quote_date = candidate.quote_date
    exit_legs: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    for index, leg in enumerate(selected_legs, start=1):
        option_symbol = normalize_option_symbol(leg.get("option_symbol"))
        identity = contract_key(underlying, leg.get("expiration"), leg.get("strike"), leg.get("option_right") or leg.get("right"))
        quote = query_quote(connection, layer_id=candidate.layer_id, quote_date=quote_date, option_symbol=option_symbol, identity=identity)
        if quote is None:
            return [], provenance
        exit_leg = dict(leg)
        exit_leg.update({
            "exit_quote_date": quote_date,
            "exit_bid": number(quote.get("bid")),
            "exit_ask": number(quote.get("ask")),
            "exit_mid_price": number(quote.get("mid")),
            "exit_delta": number(quote.get("delta")),
            "exit_volume": number(quote.get("volume")),
            "exit_open_interest": number(quote.get("open_interest")),
            "exit_dte": dte(leg.get("expiration"), quote_date),
            "exit_quote_source_layer_id": quote.get("layer_id"),
            "exit_quote_source_path": quote.get("source_path"),
        })
        exit_legs.append(exit_leg)
        provenance.append({
            "leg_index": index,
            "option_symbol": leg.get("option_symbol"),
            "quote_date": quote_date,
            "source_layer_id": quote.get("layer_id"),
            "source_layer_type": quote.get("layer_type"),
            "source_path": quote.get("source_path"),
            "bid": quote.get("bid"),
            "ask": quote.get("ask"),
            "mid": quote.get("mid"),
        })
    return exit_legs, provenance


def policy_metrics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    complete = [row for row in rows if clean(row.get("data_state")) == "complete"]
    returns = [number(row.get("strategy_adjusted_return")) for row in complete]
    returns = [value for value in returns if value is not None]
    pnls = [number(row.get("strategy_net_pnl_per_contract_dollars")) for row in complete]
    pnls = [value for value in pnls if value is not None]
    gross_profit = sum(value for value in pnls if value > 0)
    gross_loss = -sum(value for value in pnls if value < 0)
    return {
        "candidate_count": len(rows),
        "complete_outcome_count": len(complete),
        "completion_rate": len(complete) / len(rows) if rows else 0.0,
        "average_adjusted_return": sum(returns) / len(returns) if returns else None,
        "median_adjusted_return": median(returns) if returns else None,
        "win_rate": sum(1 for value in pnls if value > 0) / len(pnls) if pnls else None,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else None,
        "total_net_pnl_per_one_contract_dollars": sum(pnls),
        "average_timing_deviation_days": sum(number(row.get("timing_deviation_days")) or 0.0 for row in complete) / len(complete) if complete else None,
    }


def build_feature_native_exit_timing_policy_ablation(*, repo_root: Path, output_dir: Path) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = discover_inputs(repo_root)
    candidates, category_counts = load_candidates(paths)
    candidate_ids = set(candidates)

    layer_rows = load_csv(paths["layer_scan_summary_path"])
    layer_types = {clean(row.get("layer_id")): clean(row.get("layer_type")) for row in layer_rows}
    layer_order = {clean(row.get("layer_id")): index for index, row in enumerate(layer_rows)}
    execution_layers = [clean(row.get("layer_id")) for row in layer_rows if clean(row.get("layer_type")) == "execution_feature"]
    common_candidates = load_common_date_candidates(paths["common_date_audit_path"], candidate_ids=candidate_ids, layer_types=layer_types)
    source_rows = load_source_rows(paths["outcome_rows_path"], candidate_ids)

    policies = default_timing_policies()
    rows_path = output_dir / "signalforge_exit_timing_policy_ablation_rows.jsonl"
    sample_path = output_dir / "signalforge_exit_timing_policy_ablation_sample.jsonl"
    policy_path = output_dir / "signalforge_exit_timing_policy_ablation_policy_comparison.csv"
    strategy_path = output_dir / "signalforge_exit_timing_policy_ablation_by_strategy_horizon.csv"
    summary_path = output_dir / "signalforge_exit_timing_policy_ablation_summary.json"

    output_rows: list[dict[str, Any]] = []
    missing_source: list[str] = []
    quote_failures: Counter[str] = Counter()
    temporal_violations = 0
    expiration_violations = 0
    multi_expiration_processed = 0
    price_kind_processed = 0

    connection = sqlite3.connect(f"file:{paths['sqlite_index_path'].as_posix()}?mode=ro", uri=True)
    try:
        sessions = load_market_sessions(connection, execution_layers)
        for policy in policies:
            for structure_id, meta in candidates.items():
                category = clean(meta.get("lifecycle_audit_category"))
                lifecycle_type = clean(meta.get("lifecycle_type"))
                if not timing_policy_accepts_lifecycle(
                    category=category, lifecycle_type=lifecycle_type, policy=policy
                ):
                    continue
                source = source_rows.get(structure_id)
                if source is None:
                    missing_source.append(structure_id)
                    continue
                prior_session = previous_session(meta.get("target_exit_date"), sessions)
                chosen = select_timing_candidate(
                    common_candidates.get(structure_id, ()),
                    policy=policy,
                    decision_date=meta.get("decision_date") or source.get("decision_date") or source.get("date"),
                    target_exit_date=meta.get("target_exit_date") or source.get("target_exit_date"),
                    earliest_expiration=meta.get("earliest_expiration"),
                    previous_market_session=prior_session,
                    layer_order=layer_order,
                )
                if chosen is None:
                    continue
                if lifecycle_type == "multi_expiration":
                    multi_expiration_processed += 1
                if category == "execution_price_kind_policy_required":
                    price_kind_processed += 1
                exit_legs, provenance = build_exit_legs(row=source, candidate=chosen, connection=connection)
                if len(exit_legs) != len(source.get("selected_legs") or []):
                    quote_failures[policy.policy_id] += 1
                    continue
                outcomes = evaluate_policy_set(row=source, exit_legs=exit_legs, policies=default_historical_fill_policies())
                training = outcomes[PLANNING_POLICY_ID]
                selected_date = parse_date(chosen.quote_date)
                decision = parse_date(meta.get("decision_date") or source.get("decision_date") or source.get("date"))
                expiration = parse_date(meta.get("earliest_expiration"))
                if decision and selected_date and selected_date <= decision:
                    temporal_violations += 1
                if expiration and selected_date and selected_date > expiration:
                    expiration_violations += 1
                output_rows.append({
                    "structure_id": structure_id,
                    "strategy": meta.get("strategy") or source.get("strategy"),
                    "holding_period_days": meta.get("holding_period_days") or source.get("holding_period_days"),
                    "lifecycle_audit_category": category,
                    "timing_policy_id": policy.policy_id,
                    "timing_direction": policy.direction,
                    "target_exit_date": meta.get("target_exit_date") or source.get("target_exit_date"),
                    "selected_exit_date": chosen.quote_date,
                    "timing_deviation_days": chosen.deviation_days,
                    "previous_market_session": prior_session,
                    "source_layer_id": chosen.layer_id,
                    "source_layer_type": chosen.layer_type,
                    "data_state": training.get("data_state"),
                    "outcome_state": training.get("outcome_state"),
                    "strategy_adjusted_return": training.get("net_executable_adjusted_return"),
                    "strategy_net_pnl_per_contract_dollars": training.get("net_pnl_per_contract_dollars"),
                    "risk_capital_dollars": training.get("executable_risk_capital_per_contract_dollars"),
                    "round_trip_fees_per_contract_dollars": training.get("round_trip_fees_per_contract_dollars"),
                    "entry_fill_concession_per_contract_dollars": training.get("entry_fill_concession_per_contract_dollars"),
                    "exit_fill_concession_per_contract_dollars": training.get("exit_fill_concession_per_contract_dollars"),
                    "leg_quote_provenance": provenance,
                    "policy_outcomes": {
                        policy_id: {key: value for key, value in result.items() if key != "fill_observations"}
                        for policy_id, result in outcomes.items()
                    },
                })
    finally:
        connection.close()

    write_jsonl(rows_path, output_rows)
    write_jsonl(sample_path, output_rows[:100])

    by_policy: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_group_policy: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in output_rows:
        pid = clean(row.get("timing_policy_id"))
        by_policy[pid].append(row)
        by_group_policy[(clean(row.get("strategy")), clean(row.get("holding_period_days")), pid)].append(row)

    policy_rows: list[dict[str, Any]] = []
    for policy in policies:
        metrics = policy_metrics(by_policy.get(policy.policy_id, []))
        policy_rows.append({**policy.contract(), **metrics, "quote_lookup_failure_count": quote_failures.get(policy.policy_id, 0)})
    write_csv(policy_path, policy_rows)

    baseline_coverage = load_csv(paths["coverage_path"])
    baseline: dict[tuple[str, str], dict[str, Any]] = {}
    for row in baseline_coverage:
        key = (clean(row.get("strategy")), clean(row.get("holding_period_days")))
        baseline[key] = {
            "raw_candidate_count": int(float(row.get("raw_candidate_count") or 0)),
            "training_eligible_count": int(float(row.get("training_eligible_count") or 0)),
            "training_coverage": float(row.get("training_coverage") or 0.0),
            "baseline_recommendation": row.get("training_scope_recommendation"),
        }

    group_rows: list[dict[str, Any]] = []
    for key in sorted(baseline):
        strategy, horizon = key
        base = baseline[key]
        raw = int(base["raw_candidate_count"])
        for policy in policies:
            additions = by_group_policy.get((strategy, horizon, policy.policy_id), [])
            complete_add = sum(1 for row in additions if clean(row.get("data_state")) == "complete")
            projected = min(raw, int(base["training_eligible_count"]) + complete_add)
            coverage = projected / raw if raw else 0.0
            group_rows.append({
                "strategy": strategy,
                "holding_period_days": horizon,
                "timing_policy_id": policy.policy_id,
                "raw_candidate_count": raw,
                "baseline_training_eligible_count": base["training_eligible_count"],
                "ablation_complete_add_count": complete_add,
                "projected_training_eligible_count": projected,
                "baseline_training_coverage": base["training_coverage"],
                "projected_training_coverage": coverage,
                "baseline_scope_recommendation": base["baseline_recommendation"],
                "projected_scope_recommendation": "eligible_scope" if raw >= 100 and coverage >= 0.80 else ("insufficient_sample" if raw < 100 else "review_low_coverage"),
            })
    write_csv(strategy_path, group_rows)

    expected_counts = {
        "same_expiration_quote_cessation_review": EXPECTED_SAME_EXPIRATION,
        "multi_expiration_state_machine_required": EXPECTED_MULTI_EXPIRATION,
        "late_common_quote_policy_review": EXPECTED_LATE,
        "execution_price_kind_policy_required": EXPECTED_PRICE_KIND,
        "bounded_extension_policy_candidate": EXPECTED_BOUNDED_EXTENSION,
    }
    checks = {
        "lifecycle_rows_9154": sum(category_counts[name] for name in expected_counts if name != "bounded_extension_policy_candidate") == EXPECTED_LIFECYCLE_ROWS,
        "lifecycle_category_counts_match": all(category_counts[name] == count for name, count in expected_counts.items()),
        "baseline_training_68262": int(read_json(paths["observability_summary_path"]).get("training_eligible_row_count") or 0) == EXPECTED_BASELINE_TRAINING,
        "source_candidate_rows_complete": len(source_rows) == len(candidate_ids),
        "market_sessions_present": bool(sessions),
        "temporal_violations_zero": temporal_violations == 0,
        "expiration_violations_zero": expiration_violations == 0,
        "multi_expiration_not_processed": multi_expiration_processed == 0,
        "price_kind_not_processed": price_kind_processed == 0,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    summary = {
        "adapter_type": "feature_native_exit_timing_policy_ablation_builder",
        "artifact_type": "signalforge_exit_timing_policy_ablation",
        "contract": "exit_timing_policy_ablation",
        "schema_version": SCHEMA_VERSION,
        "engine_schema_version": ENGINE_SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_lifecycle_row_count": EXPECTED_LIFECYCLE_ROWS,
        "candidate_category_counts": dict(sorted(category_counts.items())),
        "policy_summaries": {row["policy_id"]: {key: value for key, value in row.items() if key != "policy_id"} for row in policy_rows},
        "output_ablation_row_count": len(output_rows),
        "quote_lookup_failure_counts": dict(sorted(quote_failures.items())),
        "missing_source_row_count": len(set(missing_source)),
        "missing_source_sample": sorted(set(missing_source))[:20],
        "temporal_validation": {
            "selected_exit_not_after_decision_violation_count": temporal_violations,
            "selected_exit_after_earliest_expiration_violation_count": expiration_violations,
        },
        "inputs": {label: str(path) for label, path in paths.items()},
        "input_hashes": {label: sha256(path) for label, path in paths.items()},
        "policies": {policy.policy_id: policy.contract() for policy in policies},
        "paths": {
            "rows_path": str(rows_path),
            "sample_path": str(sample_path),
            "policy_comparison_path": str(policy_path),
            "strategy_horizon_path": str(strategy_path),
            "summary_path": str(summary_path),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "paper_candidate_lock_authorized": False,
        "recommended_next_action": "review_timing_ablation_then_implement_only_operationally_justified_lifecycle_rules",
    }
    write_json(summary_path, summary)
    return summary
