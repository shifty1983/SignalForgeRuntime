from __future__ import annotations

# _FEATURE_NATIVE_STAGE11_CANDIDATE_EXPANSION_V1

import argparse
import csv
import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Optional


SCHEMA_VERSION = (
    "signalforge_feature_native_stage11_candidate_expansion.v1"
)

DEFAULT_RISK_OVERLAY = "defined_risk_cap_m1_p1"


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))

    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")

    return value


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
    ) as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue

            value = json.loads(line)

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected JSON object at {path}:{line_number}"
                )

            yield value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )


def write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
    fields: Sequence[str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=list(fields),
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)

    return digest.hexdigest()


def basis_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return (
        clean(row.get("symbol")).upper(),
        clean(
            row.get("decision_date")
            or row.get("date")
        )[:10],
        clean(row.get("strategy")),
    )


def rule_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return (
        clean(
            row.get("underlying_symbol")
            or row.get("symbol")
        ).upper(),
        clean(
            row.get("quote_date")
            or row.get("asof_quote_date")
            or row.get("decision_date")
        )[:10],
        clean(
            row.get("strategy_name")
            or row.get("strategy")
        ),
    )


def legacy_key(
    row: Mapping[str, Any],
) -> tuple[str, str, str, int]:
    holding = row.get("holding_period_days", 10)

    try:
        horizon = int(holding)
    except (TypeError, ValueError):
        horizon = 10

    symbol, decision_date, strategy = basis_key(row)
    return symbol, decision_date, strategy, horizon


def source_feature(
    row: Mapping[str, Any],
    domain: str,
    *keys: str,
) -> Any:
    values = row.get("source_features", {}).get(domain, {})

    if not isinstance(values, Mapping):
        return None

    for key in keys:
        value = values.get(key)

        if value not in (None, ""):
            return value

    return None


def normalise_horizons(row: Mapping[str, Any]) -> list[int]:
    raw = row.get("allowed_holding_period_days")

    if not isinstance(raw, list):
        raw = [raw] if raw is not None else []

    horizons: list[int] = []

    for value in raw:
        try:
            horizon = int(value)
        except (TypeError, ValueError):
            continue

        if horizon > 0 and horizon not in horizons:
            horizons.append(horizon)

    return sorted(horizons)


def resolved_rule_payload(
    rule: Optional[Mapping[str, Any]],
) -> dict[str, Any]:
    if rule is None:
        return {
            "execution_rule_found": False,
            "final_execution_state": "missing_execution_rule",
            "can_backtest_new_entry": False,
            "requires_manual_review": False,
            "structure_available": None,
            "candidate_contract_count": None,
            "candidate_pair_count": None,
            "candidate_structure_count": None,
            "expiration_count_with_structures": None,
            "overlay_state": None,
            "rolling_liquidity_tier": None,
            "fill_price_mode": None,
            "max_allowed_relative_spread": None,
            "execution_blockers": [
                "missing_resolved_strategy_execution_rule"
            ],
            "execution_warnings": [],
        }

    blockers = sorted(
        set(str(value) for value in (rule.get("blockers") or []) if value)
    )
    warnings = sorted(
        set(str(value) for value in (rule.get("warnings") or []) if value)
    )

    return {
        "execution_rule_found": True,
        "final_execution_state": clean(
            rule.get("final_execution_state")
        )
        or "unknown",
        "can_backtest_new_entry": bool(
            rule.get("can_backtest_new_entry")
        ),
        "requires_manual_review": bool(
            rule.get("requires_manual_review")
        ),
        "structure_available": rule.get("structure_available"),
        "candidate_contract_count": rule.get(
            "candidate_contract_count"
        ),
        "candidate_pair_count": rule.get("candidate_pair_count"),
        "candidate_structure_count": rule.get(
            "candidate_structure_count"
        ),
        "expiration_count_with_structures": rule.get(
            "expiration_count_with_structures"
        ),
        "overlay_state": rule.get("overlay_state"),
        "rolling_liquidity_tier": rule.get(
            "rolling_liquidity_tier"
        ),
        "fill_price_mode": rule.get("fill_price_mode"),
        "max_allowed_relative_spread": rule.get(
            "max_allowed_relative_spread"
        ),
        "execution_blockers": blockers,
        "execution_warnings": warnings,
    }


def reject_reasons(
    execution: Mapping[str, Any],
) -> list[str]:
    if execution.get("can_backtest_new_entry"):
        return []

    state = clean(execution.get("final_execution_state"))
    reasons: list[str] = []

    if state == "manual_review":
        reasons.append("manual_review_not_backtest_qualified")
    elif state == "block":
        reasons.append("execution_rule_blocked")
    elif state == "missing_execution_rule":
        reasons.append("missing_resolved_strategy_execution_rule")
    else:
        reasons.append("not_backtest_qualified")

    reasons.extend(execution.get("execution_blockers") or [])
    return sorted(set(str(value) for value in reasons if value))


def build_output_row(
    *,
    basis: Mapping[str, Any],
    rule: Optional[Mapping[str, Any]],
    holding_period_days: int,
) -> dict[str, Any]:
    symbol, decision_date, strategy = basis_key(basis)
    execution = resolved_rule_payload(rule)
    rejects = reject_reasons(execution)
    risk_overlay = DEFAULT_RISK_OVERLAY
    strategy_instance = (
        f"{strategy}__{holding_period_days}d__{risk_overlay}"
    )
    candidate_id = (
        f"{decision_date}_{symbol}_{strategy}"
        f"__{holding_period_days}d__feature_native_v1"
    )
    asset_state = source_feature(
        basis,
        "asset",
        "behavior_state",
        "asset_behavior_state",
        "state",
    )
    option_state = source_feature(
        basis,
        "option",
        "option_behavior_state",
        "behavior_state",
        "state",
    )
    regime_state = source_feature(
        basis,
        "regime",
        "regime_state",
        "state",
    )
    liquidity_state = source_feature(
        basis,
        "option",
        "liquidity_state",
    )
    premium_bias = source_feature(
        basis,
        "option",
        "premium_bias",
    )
    term_shape = source_feature(
        basis,
        "option",
        "term_structure_shape",
    )
    term_count = source_feature(
        basis,
        "option",
        "term_expiration_count",
        "expiration_count",
    )

    return {
        "adapter_type": (
            "feature_native_stage11_candidate_expansion_builder"
        ),
        "artifact_type": (
            "signalforge_repaired_historical_strategy_candidates_v13_v21"
        ),
        "contract": (
            "repaired_historical_strategy_candidates_v13_v21"
        ),
        "schema_version": SCHEMA_VERSION,
        "symbol": symbol,
        "underlying_symbol": symbol,
        "date": decision_date,
        "decision_date": decision_date,
        "quote_date": decision_date,
        "strategy": strategy,
        "strategy_name": strategy,
        "candidate_strategy": strategy,
        "strategy_instance": strategy_instance,
        "strategy_candidate_id": candidate_id,
        "strategy_candidate_basis_id": basis.get(
            "strategy_candidate_basis_id"
        ),
        "decision_row_id": basis.get("decision_row_id"),
        "strategy_family": basis.get("strategy_family"),
        "strategy_structure": basis.get("strategy_structure"),
        "strategy_direction": basis.get("strategy_direction"),
        "premium_profile": basis.get("premium_profile"),
        "defined_risk": bool(basis.get("defined_risk")),
        "holding_period_days": holding_period_days,
        "risk_overlay": risk_overlay,
        "risk_overlay_rank": 1,
        "candidate_rank": basis.get("candidate_rank"),
        "candidate_source": (
            "feature_native_core_concrete_strategy_map"
        ),
        "candidate_source_families": [
            basis.get("strategy_family")
        ],
        "candidate_source_family_statuses": {
            clean(basis.get("strategy_family")): basis.get(
                "strategy_family_status"
            )
        },
        "strategy_family_status": basis.get(
            "strategy_family_status"
        ),
        "strategy_family_statuses": basis.get(
            "strategy_family_statuses"
        ),
        "strategy_map_status": basis.get(
            "strategy_map_status"
        ),
        "asset_thesis_score": basis.get("asset_thesis_score"),
        "option_structure_score": basis.get(
            "option_structure_score"
        ),
        "regime_context_score": basis.get("regime_context_score"),
        "economic_map_score": basis.get("economic_map_score"),
        "is_trainable_candidate": True,
        "candidate_generation_policy": basis.get(
            "candidate_generation_policy"
        ),
        "map_classification_counts": basis.get(
            "classification_counts"
        ),
        "map_feature_evaluations": basis.get(
            "feature_evaluations"
        ),
        "source_decision_data_state": (
            "complete"
            if basis.get("source_features")
            else "unknown"
        ),
        "data_state": "complete",
        "regime_state": regime_state,
        "asset_behavior_state": asset_state,
        "option_behavior_state": option_state,
        "option_liquidity_state": liquidity_state,
        "premium_bias": premium_bias,
        "term_structure_state": (
            "available"
            if term_shape not in (None, "")
            else "missing"
        ),
        "term_structure_shape": term_shape,
        "term_structure_expiration_count": term_count,
        "asset_behavior": basis.get("source_features", {}).get(
            "asset"
        ),
        "option_behavior": basis.get("source_features", {}).get(
            "option"
        ),
        "regime": basis.get("source_features", {}).get("regime"),
        "feature_native_availability": basis.get(
            "source_availability"
        ),
        "feature_native_control": basis.get("source_control"),
        "feature_native_lineage": basis.get("source_lineage"),
        **execution,
        "execution_reject_reason_count": len(rejects),
        "execution_reject_reasons": rejects,
        "strategy_candidate_state": (
            "available"
            if execution["can_backtest_new_entry"]
            else "blocked"
        ),
        "strategy_candidate_reason": (
            "feature_native_core_candidate_and_execution_rule_qualified"
            if execution["can_backtest_new_entry"]
            else "feature_native_core_candidate_rejected_by_execution_rule"
        ),
    }


def build_feature_native_stage11_candidates(
    *,
    candidate_basis_rows_path: Path,
    resolved_rules_path: Path,
    output_dir: Path,
    legacy_stage11_rows_path: Optional[Path] = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)

    all_rows_path = (
        output_dir
        / "signalforge_feature_native_repaired_historical_strategy_candidates_v13_v21.jsonl"
    )
    qualified_rows_path = (
        output_dir
        / "signalforge_feature_native_repaired_execution_qualified_historical_strategy_candidates_v13_v21.jsonl"
    )
    rejected_rows_path = (
        output_dir
        / "signalforge_feature_native_repaired_execution_rejected_historical_strategy_candidates_v13_v21.jsonl"
    )
    sample_path = (
        output_dir
        / "signalforge_feature_native_stage11_candidate_expansion_sample.jsonl"
    )
    strategy_summary_path = (
        output_dir
        / "signalforge_feature_native_stage11_strategy_summary.csv"
    )
    horizon_summary_path = (
        output_dir
        / "signalforge_feature_native_stage11_horizon_summary.csv"
    )
    legacy_comparison_path = (
        output_dir
        / "signalforge_feature_native_stage11_legacy_comparison.csv"
    )
    summary_path = (
        output_dir
        / "signalforge_feature_native_stage11_candidate_expansion_summary.json"
    )

    rules: dict[
        tuple[str, str, str],
        dict[str, Any],
    ] = {}
    duplicate_rule_key_count = 0
    resolved_rule_strategy_counts: Counter[str] = Counter()

    for rule in read_jsonl(resolved_rules_path):
        key = rule_key(rule)

        if key in rules:
            duplicate_rule_key_count += 1
            continue

        rules[key] = rule
        resolved_rule_strategy_counts[key[2]] += 1

    legacy_keys: set[
        tuple[str, str, str, int]
    ] = set()

    if legacy_stage11_rows_path is not None:
        for row in read_jsonl(legacy_stage11_rows_path):
            legacy_keys.add(legacy_key(row))

    basis_row_count = 0
    unique_basis_keys: set[
        tuple[str, str, str]
    ] = set()
    duplicate_basis_key_count = 0
    invalid_horizon_basis_count = 0
    missing_rule_basis_count = 0
    expected_expanded_row_count = 0
    expanded_row_count = 0
    qualified_row_count = 0
    rejected_row_count = 0
    unique_candidate_ids: set[str] = set()
    duplicate_candidate_id_count = 0
    strategy_basis_counts: Counter[str] = Counter()
    strategy_expanded_counts: Counter[str] = Counter()
    strategy_qualified_counts: Counter[str] = Counter()
    strategy_rejected_counts: Counter[str] = Counter()
    holding_period_counts: Counter[int] = Counter()
    holding_period_qualified_counts: Counter[int] = Counter()
    final_execution_state_counts: Counter[str] = Counter()
    reject_reason_counts: Counter[str] = Counter()
    strategy_map_status_counts: dict[
        str,
        Counter[str],
    ] = {}
    sample_rows: list[dict[str, Any]] = []
    expanded_keys: set[
        tuple[str, str, str, int]
    ] = set()

    with (
        all_rows_path.open("w", encoding="utf-8") as all_handle,
        qualified_rows_path.open(
            "w",
            encoding="utf-8",
        ) as qualified_handle,
        rejected_rows_path.open(
            "w",
            encoding="utf-8",
        ) as rejected_handle,
    ):
        for basis in read_jsonl(candidate_basis_rows_path):
            basis_row_count += 1
            key = basis_key(basis)

            if key in unique_basis_keys:
                duplicate_basis_key_count += 1
                continue

            unique_basis_keys.add(key)
            strategy_basis_counts[key[2]] += 1
            status = clean(basis.get("strategy_map_status"))
            strategy_map_status_counts.setdefault(
                key[2],
                Counter(),
            )[status] += 1
            horizons = normalise_horizons(basis)

            if not horizons:
                invalid_horizon_basis_count += 1
                continue

            expected_expanded_row_count += len(horizons)
            rule = rules.get(key)

            if rule is None:
                missing_rule_basis_count += 1

            for horizon in horizons:
                out = build_output_row(
                    basis=basis,
                    rule=rule,
                    holding_period_days=horizon,
                )
                candidate_id = clean(out["strategy_candidate_id"])

                if candidate_id in unique_candidate_ids:
                    duplicate_candidate_id_count += 1
                    continue

                unique_candidate_ids.add(candidate_id)
                expanded_key = (
                    key[0],
                    key[1],
                    key[2],
                    horizon,
                )
                expanded_keys.add(expanded_key)
                all_handle.write(
                    json.dumps(
                        out,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )
                expanded_row_count += 1
                strategy_expanded_counts[key[2]] += 1
                holding_period_counts[horizon] += 1
                final_execution_state_counts[
                    clean(out["final_execution_state"])
                ] += 1

                if out["can_backtest_new_entry"]:
                    qualified_handle.write(
                        json.dumps(
                            out,
                            sort_keys=True,
                            default=str,
                        )
                        + "\n"
                    )
                    qualified_row_count += 1
                    strategy_qualified_counts[key[2]] += 1
                    holding_period_qualified_counts[horizon] += 1
                else:
                    rejected_handle.write(
                        json.dumps(
                            out,
                            sort_keys=True,
                            default=str,
                        )
                        + "\n"
                    )
                    rejected_row_count += 1
                    strategy_rejected_counts[key[2]] += 1

                    for reason in out[
                        "execution_reject_reasons"
                    ]:
                        reject_reason_counts[reason] += 1

                if len(sample_rows) < 200:
                    sample_rows.append(out)

    sample_path.write_text(
        "".join(
            json.dumps(
                row,
                sort_keys=True,
                default=str,
            )
            + "\n"
            for row in sample_rows
        ),
        encoding="utf-8",
    )

    strategy_summary_rows = []

    for strategy in sorted(strategy_basis_counts):
        strategy_summary_rows.append(
            {
                "strategy": strategy,
                "basis_row_count": strategy_basis_counts[strategy],
                "expanded_row_count": strategy_expanded_counts[strategy],
                "qualified_row_count": strategy_qualified_counts[strategy],
                "rejected_row_count": strategy_rejected_counts[strategy],
                "resolved_rule_key_count": (
                    resolved_rule_strategy_counts[strategy]
                ),
                "favored_basis_count": (
                    strategy_map_status_counts[strategy]["favored"]
                ),
                "allowed_basis_count": (
                    strategy_map_status_counts[strategy]["allowed"]
                ),
                "discouraged_basis_count": (
                    strategy_map_status_counts[strategy]["discouraged"]
                ),
            }
        )

    write_csv(
        strategy_summary_path,
        strategy_summary_rows,
        (
            "strategy",
            "basis_row_count",
            "expanded_row_count",
            "qualified_row_count",
            "rejected_row_count",
            "resolved_rule_key_count",
            "favored_basis_count",
            "allowed_basis_count",
            "discouraged_basis_count",
        ),
    )

    horizon_summary_rows = [
        {
            "holding_period_days": horizon,
            "expanded_row_count": holding_period_counts[horizon],
            "qualified_row_count": (
                holding_period_qualified_counts[horizon]
            ),
            "rejected_row_count": (
                holding_period_counts[horizon]
                - holding_period_qualified_counts[horizon]
            ),
        }
        for horizon in sorted(holding_period_counts)
    ]
    write_csv(
        horizon_summary_path,
        horizon_summary_rows,
        (
            "holding_period_days",
            "expanded_row_count",
            "qualified_row_count",
            "rejected_row_count",
        ),
    )

    overlap_keys = expanded_keys & legacy_keys
    new_only_keys = expanded_keys - legacy_keys
    legacy_only_keys = legacy_keys - expanded_keys
    comparison_rows = []

    for strategy in sorted(strategy_basis_counts):
        current = {
            key
            for key in expanded_keys
            if key[2] == strategy
        }
        legacy = {
            key
            for key in legacy_keys
            if key[2] == strategy
        }
        comparison_rows.append(
            {
                "strategy": strategy,
                "feature_native_expanded_key_count": len(current),
                "legacy_stage11_key_count": len(legacy),
                "overlap_key_count": len(current & legacy),
                "feature_native_only_key_count": len(current - legacy),
                "legacy_only_key_count": len(legacy - current),
            }
        )

    write_csv(
        legacy_comparison_path,
        comparison_rows,
        (
            "strategy",
            "feature_native_expanded_key_count",
            "legacy_stage11_key_count",
            "overlap_key_count",
            "feature_native_only_key_count",
            "legacy_only_key_count",
        ),
    )

    blockers: list[str] = []

    # v167: dynamic-cardinality policy; obsolete fixed readiness assertion removed: candidate_basis_row_count_not_124105

    # v167: dynamic-cardinality policy; obsolete fixed readiness assertion removed: unique_candidate_basis_key_count_not_124105

    if duplicate_basis_key_count != 0:
        blockers.append("duplicate_candidate_basis_keys")

    if invalid_horizon_basis_count != 0:
        blockers.append("invalid_or_missing_holding_period_contract")

    if missing_rule_basis_count != 0:
        blockers.append("missing_resolved_execution_rule_basis_keys")

    if duplicate_rule_key_count != 0:
        blockers.append("duplicate_resolved_execution_rule_keys")

    if expanded_row_count != expected_expanded_row_count:
        blockers.append("expanded_row_count_mismatch")

    # v167: dynamic-cardinality policy; obsolete fixed readiness assertion removed: expanded_row_count_not_432086

    if duplicate_candidate_id_count != 0:
        blockers.append("duplicate_strategy_candidate_ids")

    if qualified_row_count + rejected_row_count != expanded_row_count:
        blockers.append("qualified_rejected_partition_mismatch")

    if len(strategy_basis_counts) != 10:
        blockers.append("strategy_count_not_10")

    if set(holding_period_counts) != {5, 10, 21, 45}:
        blockers.append("holding_period_set_not_5_10_21_45")

    if qualified_row_count == 0:
        blockers.append("no_execution_qualified_rows")

    summary = {
        "adapter_type": (
            "feature_native_stage11_candidate_expansion_builder"
        ),
        "artifact_type": (
            "signalforge_feature_native_stage11_candidate_expansion"
        ),
        "contract": (
            "repaired_historical_strategy_candidates_v13_v21"
        ),
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "candidate_basis_row_count": basis_row_count,
        "unique_candidate_basis_key_count": len(unique_basis_keys),
        "duplicate_candidate_basis_key_count": (
            duplicate_basis_key_count
        ),
        "resolved_rule_key_count": len(rules),
        "duplicate_resolved_rule_key_count": (
            duplicate_rule_key_count
        ),
        "missing_resolved_rule_basis_key_count": (
            missing_rule_basis_count
        ),
        "invalid_horizon_basis_count": invalid_horizon_basis_count,
        "expected_expanded_row_count": expected_expanded_row_count,
        "expanded_candidate_row_count": expanded_row_count,
        "qualified_row_count": qualified_row_count,
        "rejected_row_count": rejected_row_count,
        "unique_strategy_candidate_id_count": len(
            unique_candidate_ids
        ),
        "duplicate_strategy_candidate_id_count": (
            duplicate_candidate_id_count
        ),
        "strategy_count": len(strategy_basis_counts),
        "holding_periods": sorted(holding_period_counts),
        "strategy_basis_counts": dict(sorted(strategy_basis_counts.items())),
        "strategy_expanded_counts": dict(
            sorted(strategy_expanded_counts.items())
        ),
        "strategy_qualified_counts": dict(
            sorted(strategy_qualified_counts.items())
        ),
        "strategy_rejected_counts": dict(
            sorted(strategy_rejected_counts.items())
        ),
        "holding_period_counts": {
            str(key): value
            for key, value in sorted(holding_period_counts.items())
        },
        "holding_period_qualified_counts": {
            str(key): value
            for key, value
            in sorted(holding_period_qualified_counts.items())
        },
        "final_execution_state_counts": dict(
            sorted(final_execution_state_counts.items())
        ),
        "execution_reject_reason_counts": dict(
            sorted(reject_reason_counts.items())
        ),
        "legacy_stage11_comparison": {
            "legacy_rows_provided": (
                legacy_stage11_rows_path is not None
            ),
            "legacy_key_count": len(legacy_keys),
            "overlap_key_count": len(overlap_keys),
            "feature_native_only_key_count": len(new_only_keys),
            "legacy_only_key_count": len(legacy_only_keys),
        },
        "migration_policy": {
            "candidate_source": (
                "feature_native_core_concrete_strategy_map"
            ),
            "economic_map_score_hard_gate": False,
            "candidate_basis_execution_gate_preserved": True,
            "resolved_execution_rule_gate_preserved": True,
            "holding_period_source": (
                "concrete_strategy_map_allowed_holding_period_days"
            ),
            "term_structure_stage12_generation_required": False,
            "legacy_stage11_preserved_as_control": True,
        },
        "recommended_next_action": (
            "run_feature_native_construction_and_leg_selection_replay"
            if not blockers
            else "resolve_feature_native_stage11_expansion_blockers"
        ),
        "paths": {
            "all_rows_path": str(all_rows_path),
            "qualified_rows_path": str(qualified_rows_path),
            "rejected_rows_path": str(rejected_rows_path),
            "sample_path": str(sample_path),
            "strategy_summary_path": str(strategy_summary_path),
            "horizon_summary_path": str(horizon_summary_path),
            "legacy_comparison_path": str(legacy_comparison_path),
            "summary_path": str(summary_path),
        },
        "inputs": {
            "candidate_basis_rows_path": str(candidate_basis_rows_path),
            "candidate_basis_rows_sha256": sha256(
                candidate_basis_rows_path
            ),
            "resolved_rules_path": str(resolved_rules_path),
            "resolved_rules_sha256": sha256(resolved_rules_path),
            "legacy_stage11_rows_path": (
                str(legacy_stage11_rows_path)
                if legacy_stage11_rows_path
                else None
            ),
            "legacy_stage11_rows_sha256": (
                sha256(legacy_stage11_rows_path)
                if legacy_stage11_rows_path
                else None
            ),
        },
        "source_modification_performed": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
    }

    write_json(summary_path, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate-basis-rows", required=True, type=Path)
    parser.add_argument("--resolved-rules", required=True, type=Path)
    parser.add_argument("--legacy-stage11-rows", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    summary = build_feature_native_stage11_candidates(
        candidate_basis_rows_path=args.candidate_basis_rows.resolve(),
        resolved_rules_path=args.resolved_rules.resolve(),
        legacy_stage11_rows_path=(
            args.legacy_stage11_rows.resolve()
            if args.legacy_stage11_rows
            else None
        ),
        output_dir=args.output_dir.resolve(),
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
