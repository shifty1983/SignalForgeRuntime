from __future__ import annotations

# _HISTORICAL_FEATURE_NATIVE_STRATEGY_CANDIDATES_V1

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

from signalforge.engines.strategy_selection.feature_native_strategy_family_eligibility import (
    build_signalforge_feature_native_strategy_family_eligibility,
)
from signalforge.engines.strategy_selection.feature_native_strategy_maps import (
    FAMILY_ORDER,
    STRATEGY_MAPS,
    STRATEGY_ORDER,
    build_signalforge_feature_native_strategy_map_catalog,
    evaluate_signalforge_feature_native_strategy_map,
)


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(value, dict):
        raise ValueError(
            f"Expected JSON object: {path}"
        )

    return value


def read_jsonl(
    path: Path,
) -> Iterable[dict[str, Any]]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
    ) as handle:
        for line_number, line in enumerate(
            handle,
            start=1,
        ):
            if not line.strip():
                continue

            value = json.loads(line)

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected object at "
                    f"{path}:{line_number}"
                )

            yield value


def write_json(
    path: Path,
    value: Mapping[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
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
    rows: Sequence[
        Mapping[str, Any]
    ],
    fields: Sequence[str],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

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
        for block in iter(
            lambda: handle.read(
                1024 * 1024
            ),
            b"",
        ):
            digest.update(block)

    return digest.hexdigest()


def decision_key(
    row: Mapping[str, Any],
) -> tuple[str, str]:
    return (
        clean(
            row.get("symbol")
        ).upper(),
        clean(
            row.get("decision_date")
            or row.get("date")
        )[:10],
    )


def strategy_key(
    row: Mapping[str, Any],
) -> tuple[str, str, str]:
    symbol, decision_date = (
        decision_key(row)
    )

    return (
        symbol,
        decision_date,
        clean(
            row.get("strategy")
        ),
    )


def load_legacy_keys(
    path: Optional[Path],
) -> tuple[
    set[tuple[str, str, str]],
    Counter[str],
]:
    keys: set[
        tuple[str, str, str]
    ] = set()
    counts: Counter[str] = Counter()

    if path is None:
        return keys, counts

    for row in read_jsonl(path):
        key = strategy_key(row)

        if not all(key):
            continue

        keys.add(key)
        counts[key[2]] += 1

    return keys, counts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--assembly-v3-summary",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--legacy-candidate-rows",
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    args = parser.parse_args()

    assembly_summary_path = (
        args.assembly_v3_summary.resolve()
    )
    output_dir = (
        args.output_dir.resolve()
    )
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    assembly_summary = read_json(
        assembly_summary_path
    )

    if not assembly_summary.get(
        "is_ready"
    ):
        raise ValueError(
            "Assembly v3 is not ready."
        )

    if int(
        assembly_summary.get(
            "feature_count",
            0,
        )
    ) != 200:
        raise ValueError(
            "Assembly v3 does not contain "
            "200 features."
        )

    assembly_rows_path = Path(
        assembly_summary["paths"][
            "rows"
        ]
    ).resolve()

    if not assembly_rows_path.is_file():
        raise FileNotFoundError(
            assembly_rows_path
        )

    legacy_path = (
        args.legacy_candidate_rows.resolve()
        if args.legacy_candidate_rows
        else None
    )

    if (
        legacy_path is not None
        and not legacy_path.is_file()
    ):
        raise FileNotFoundError(
            legacy_path
        )

    legacy_keys, legacy_counts = (
        load_legacy_keys(
            legacy_path
        )
    )

    catalog = (
        build_signalforge_feature_native_strategy_map_catalog()
    )
    catalog_path = (
        output_dir
        / "signalforge_feature_native_strategy_map_catalog.json"
    )
    lineage_path = (
        output_dir
        / "signalforge_feature_native_strategy_map_feature_lineage.csv"
    )
    family_rows_path = (
        output_dir
        / "signalforge_feature_native_strategy_family_eligibility_rows.jsonl"
    )
    candidate_rows_path = (
        output_dir
        / "signalforge_feature_native_strategy_candidate_basis_rows.jsonl"
    )
    family_sample_path = (
        output_dir
        / "signalforge_feature_native_strategy_family_eligibility_sample.jsonl"
    )
    candidate_sample_path = (
        output_dir
        / "signalforge_feature_native_strategy_candidate_basis_sample.jsonl"
    )
    strategy_summary_path = (
        output_dir
        / "signalforge_feature_native_strategy_candidate_basis_strategy_summary.csv"
    )
    family_summary_path = (
        output_dir
        / "signalforge_feature_native_strategy_family_status_summary.csv"
    )
    legacy_comparison_path = (
        output_dir
        / "signalforge_feature_native_strategy_candidate_legacy_comparison.csv"
    )
    summary_path = (
        output_dir
        / "signalforge_feature_native_strategy_candidate_basis_summary.json"
    )

    write_json(
        catalog_path,
        catalog,
    )
    write_csv(
        lineage_path,
        catalog["feature_lineage"],
        (
            "strategy",
            "strategy_family",
            "domain",
            "feature_key",
            "layer",
            "concept",
            "criterion_type",
            "affirm_values",
            "contradict_values",
            "numeric_rule",
            "threshold",
            "weight",
        ),
    )

    decision_count = 0
    unique_decision_keys: set[
        tuple[str, str]
    ] = set()
    duplicate_decision_key_count = 0
    candidate_keys: set[
        tuple[str, str, str]
    ] = set()
    duplicate_candidate_key_count = 0
    strategy_counts: Counter[str] = Counter()
    strategy_status_counts: dict[
        str,
        Counter[str],
    ] = defaultdict(Counter)
    family_status_counts: dict[
        str,
        Counter[str],
    ] = defaultdict(Counter)
    execution_block_counts: Counter[
        str
    ] = Counter()
    ready_option_row_count = 0
    missing_option_row_count = 0
    decision_rows_with_candidate = 0
    decision_rows_without_candidate = 0
    candidate_sample: list[
        dict[str, Any]
    ] = []
    family_sample: list[
        dict[str, Any]
    ] = []

    with (
        family_rows_path.open(
            "w",
            encoding="utf-8",
        ) as family_handle,
        candidate_rows_path.open(
            "w",
            encoding="utf-8",
        ) as candidate_handle,
    ):
        for feature_row in read_jsonl(
            assembly_rows_path
        ):
            decision_count += 1
            symbol, decision_date = (
                decision_key(
                    feature_row
                )
            )
            key = (
                symbol,
                decision_date,
            )

            if key in unique_decision_keys:
                duplicate_decision_key_count += 1

            unique_decision_keys.add(key)
            control = feature_row.get(
                "control",
                {},
            )
            rich_status = clean(
                control.get(
                    "rich_option_replay_status"
                )
            ).lower()

            if (
                control.get(
                    "rich_option_ready"
                )
                or rich_status == "ready"
                or feature_row.get(
                    "lineage",
                    {},
                ).get(
                    "rich_option_exact_chain_available"
                )
            ):
                ready_option_row_count += 1
            else:
                missing_option_row_count += 1

            evaluations = [
                evaluate_signalforge_feature_native_strategy_map(
                    feature_row=feature_row,
                    strategy=strategy,
                )
                for strategy in STRATEGY_ORDER
            ]
            family = build_signalforge_feature_native_strategy_family_eligibility(
                feature_row=feature_row,
                strategy_evaluations=evaluations,
            )
            family_row = {
                "artifact_type": (
                    "signalforge_feature_native_strategy_family_eligibility_row"
                ),
                "schema_version": (
                    "feature_native_strategy_family_eligibility_row.v1"
                ),
                "row_id": (
                    f"{symbol}|{decision_date}"
                ),
                "symbol": symbol,
                "decision_date": (
                    decision_date
                ),
                "strategy_family_eligibility": (
                    family
                ),
                "strategy_evaluations": [
                    {
                        "strategy": (
                            item[
                                "strategy"
                            ]
                        ),
                        "strategy_family": (
                            item[
                                "strategy_family"
                            ]
                        ),
                        "strategy_map_status": (
                            item[
                                "strategy_map_status"
                            ]
                        ),
                        "economic_map_score": (
                            item[
                                "economic_map_score"
                            ]
                        ),
                        "execution_feasible": (
                            item[
                                "is_trainable_candidate"
                            ]
                        ),
                    }
                    for item in evaluations
                ],
                "source_assembly_v3_row_id": (
                    feature_row.get(
                        "row_id"
                    )
                ),
            }
            family_handle.write(
                json.dumps(
                    family_row,
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )

            if len(family_sample) < 100:
                family_sample.append(
                    family_row
                )

            for family_name, status in family[
                "strategy_family_statuses"
            ].items():
                family_status_counts[
                    family_name
                ][status] += 1

            emitted_for_decision = 0

            for evaluation in evaluations:
                strategy = evaluation[
                    "strategy"
                ]
                status = evaluation[
                    "strategy_map_status"
                ]
                strategy_status_counts[
                    strategy
                ][status] += 1

                if not evaluation[
                    "is_trainable_candidate"
                ]:
                    for reason in evaluation[
                        "execution"
                    ][
                        "execution_block_reasons"
                    ]:
                        execution_block_counts[
                            reason
                        ] += 1
                    continue

                candidate_key = (
                    symbol,
                    decision_date,
                    strategy,
                )

                if (
                    candidate_key
                    in candidate_keys
                ):
                    duplicate_candidate_key_count += 1
                    continue

                candidate_keys.add(
                    candidate_key
                )
                emitted_for_decision += 1
                strategy_counts[
                    strategy
                ] += 1

                candidate_row = {
                    "artifact_type": (
                        "signalforge_feature_native_strategy_candidate_basis_row"
                    ),
                    "schema_version": (
                        "feature_native_strategy_candidate_basis.v1"
                    ),
                    "strategy_candidate_basis_id": (
                        f"{symbol}|{decision_date}|{strategy}"
                    ),
                    "decision_row_id": (
                        f"{symbol}|{decision_date}"
                    ),
                    "symbol": symbol,
                    "date": (
                        decision_date
                    ),
                    "decision_date": (
                        decision_date
                    ),
                    "strategy": strategy,
                    "strategy_family": (
                        evaluation[
                            "strategy_family"
                        ]
                    ),
                    "strategy_structure": (
                        evaluation[
                            "strategy_structure"
                        ]
                    ),
                    "strategy_direction": (
                        evaluation[
                            "strategy_direction"
                        ]
                    ),
                    "premium_profile": (
                        evaluation[
                            "premium_profile"
                        ]
                    ),
                    "defined_risk": (
                        evaluation[
                            "defined_risk"
                        ]
                    ),
                    "candidate_rank": (
                        evaluation[
                            "candidate_rank"
                        ]
                    ),
                    "allowed_holding_period_days": (
                        evaluation[
                            "allowed_holding_period_days"
                        ]
                    ),
                    "strategy_map_status": (
                        status
                    ),
                    "is_trainable_candidate": True,
                    "asset_thesis_score": (
                        evaluation[
                            "asset_thesis_score"
                        ]
                    ),
                    "option_structure_score": (
                        evaluation[
                            "option_structure_score"
                        ]
                    ),
                    "regime_context_score": (
                        evaluation[
                            "regime_context_score"
                        ]
                    ),
                    "economic_map_score": (
                        evaluation[
                            "economic_map_score"
                        ]
                    ),
                    "execution": (
                        evaluation[
                            "execution"
                        ]
                    ),
                    "classification_counts": (
                        evaluation[
                            "classification_counts"
                        ]
                    ),
                    "feature_evaluations": (
                        evaluation[
                            "feature_evaluations"
                        ]
                    ),
                    "strategy_family_status": (
                        family[
                            "strategy_family_statuses"
                        ].get(
                            evaluation[
                                "strategy_family"
                            ]
                        )
                    ),
                    "strategy_family_statuses": (
                        family[
                            "strategy_family_statuses"
                        ]
                    ),
                    "source_assembly_v3_row_id": (
                        feature_row.get(
                            "row_id"
                        )
                    ),
                    "source_features": (
                        feature_row.get(
                            "features"
                        )
                    ),
                    "source_availability": (
                        feature_row.get(
                            "availability"
                        )
                    ),
                    "source_control": (
                        feature_row.get(
                            "control"
                        )
                    ),
                    "source_lineage": (
                        feature_row.get(
                            "lineage"
                        )
                    ),
                    "candidate_generation_policy": {
                        "economic_score_hard_gate": False,
                        "execution_feasibility_hard_gate": True,
                        "defined_risk_only_is_constraint_not_family": True,
                        "legacy_candidate_generation_used": False,
                    },
                }
                candidate_handle.write(
                    json.dumps(
                        candidate_row,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )

                if (
                    len(candidate_sample)
                    < 200
                ):
                    candidate_sample.append(
                        candidate_row
                    )

            if emitted_for_decision:
                decision_rows_with_candidate += 1
            else:
                decision_rows_without_candidate += 1

    family_sample_path.write_text(
        "".join(
            json.dumps(
                row,
                sort_keys=True,
                default=str,
            )
            + "\n"
            for row in family_sample
        ),
        encoding="utf-8",
    )
    candidate_sample_path.write_text(
        "".join(
            json.dumps(
                row,
                sort_keys=True,
                default=str,
            )
            + "\n"
            for row in candidate_sample
        ),
        encoding="utf-8",
    )

    strategy_summary_rows = [
        {
            "strategy": strategy,
            "strategy_family": (
                STRATEGY_MAPS[
                    strategy
                ][
                    "strategy_family"
                ]
            ),
            "feature_native_candidate_count": (
                strategy_counts[
                    strategy
                ]
            ),
            "favored_row_count": (
                strategy_status_counts[
                    strategy
                ]["favored"]
            ),
            "allowed_row_count": (
                strategy_status_counts[
                    strategy
                ]["allowed"]
            ),
            "discouraged_row_count": (
                strategy_status_counts[
                    strategy
                ]["discouraged"]
            ),
            "blocked_row_count": (
                strategy_status_counts[
                    strategy
                ]["blocked"]
            ),
            "legacy_candidate_count": (
                legacy_counts[
                    strategy
                ]
            ),
            "candidate_count_delta_vs_legacy": (
                strategy_counts[
                    strategy
                ]
                - legacy_counts[
                    strategy
                ]
            ),
        }
        for strategy in STRATEGY_ORDER
    ]
    write_csv(
        strategy_summary_path,
        strategy_summary_rows,
        (
            "strategy",
            "strategy_family",
            "feature_native_candidate_count",
            "favored_row_count",
            "allowed_row_count",
            "discouraged_row_count",
            "blocked_row_count",
            "legacy_candidate_count",
            "candidate_count_delta_vs_legacy",
        ),
    )

    family_summary_rows = [
        {
            "strategy_family": family,
            "favored_row_count": (
                family_status_counts[
                    family
                ]["favored"]
            ),
            "allowed_row_count": (
                family_status_counts[
                    family
                ]["allowed"]
            ),
            "discouraged_row_count": (
                family_status_counts[
                    family
                ]["discouraged"]
            ),
            "blocked_row_count": (
                family_status_counts[
                    family
                ]["blocked"]
            ),
        }
        for family in FAMILY_ORDER
    ]
    write_csv(
        family_summary_path,
        family_summary_rows,
        (
            "strategy_family",
            "favored_row_count",
            "allowed_row_count",
            "discouraged_row_count",
            "blocked_row_count",
        ),
    )

    overlap = candidate_keys & legacy_keys
    new_only = candidate_keys - legacy_keys
    legacy_only = legacy_keys - candidate_keys
    comparison_rows = []

    for strategy in sorted(
        set(STRATEGY_ORDER)
        | set(legacy_counts)
    ):
        new_strategy_keys = {
            key
            for key in candidate_keys
            if key[2] == strategy
        }
        legacy_strategy_keys = {
            key
            for key in legacy_keys
            if key[2] == strategy
        }
        comparison_rows.append(
            {
                "strategy": strategy,
                "feature_native_key_count": len(
                    new_strategy_keys
                ),
                "legacy_key_count": len(
                    legacy_strategy_keys
                ),
                "overlap_key_count": len(
                    new_strategy_keys
                    & legacy_strategy_keys
                ),
                "feature_native_only_key_count": len(
                    new_strategy_keys
                    - legacy_strategy_keys
                ),
                "legacy_only_key_count": len(
                    legacy_strategy_keys
                    - new_strategy_keys
                ),
            }
        )

    write_csv(
        legacy_comparison_path,
        comparison_rows,
        (
            "strategy",
            "feature_native_key_count",
            "legacy_key_count",
            "overlap_key_count",
            "feature_native_only_key_count",
            "legacy_only_key_count",
        ),
    )

    blockers: list[str] = []

    if decision_count != 32980:
        blockers.append(
            "decision_row_count_not_32980"
        )

    if len(unique_decision_keys) != 32980:
        blockers.append(
            "unique_decision_key_count_not_32980"
        )

    if duplicate_decision_key_count != 0:
        blockers.append(
            "duplicate_decision_keys"
        )

    if ready_option_row_count != 15427:
        blockers.append(
            "ready_option_row_count_not_15427"
        )

    if missing_option_row_count != 17553:
        blockers.append(
            "missing_option_row_count_not_17553"
        )

    if duplicate_candidate_key_count != 0:
        blockers.append(
            "duplicate_candidate_keys"
        )

    if len(STRATEGY_MAPS) != 10:
        blockers.append(
            "strategy_map_count_not_10"
        )

    if len(FAMILY_ORDER) != 5:
        blockers.append(
            "strategy_family_count_not_5"
        )

    if not candidate_keys:
        blockers.append(
            "no_feature_native_candidates"
        )

    if any(
        strategy_counts[
            strategy
        ] == 0
        for strategy in STRATEGY_ORDER
    ):
        blockers.append(
            "one_or_more_strategies_have_no_candidates"
        )

    summary = {
        "artifact_type": (
            "signalforge_historical_feature_native_strategy_candidate_basis"
        ),
        "schema_version": (
            "historical_feature_native_strategy_candidate_basis.v1"
        ),
        "is_ready": not blockers,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "input_decision_row_count": (
            decision_count
        ),
        "unique_decision_key_count": len(
            unique_decision_keys
        ),
        "duplicate_decision_key_count": (
            duplicate_decision_key_count
        ),
        "ready_exact_option_chain_row_count": (
            ready_option_row_count
        ),
        "missing_exact_option_chain_row_count": (
            missing_option_row_count
        ),
        "strategy_map_count": len(
            STRATEGY_MAPS
        ),
        "strategy_family_count": len(
            FAMILY_ORDER
        ),
        "candidate_basis_row_count": len(
            candidate_keys
        ),
        "unique_candidate_key_count": len(
            candidate_keys
        ),
        "duplicate_candidate_key_count": (
            duplicate_candidate_key_count
        ),
        "decision_rows_with_at_least_one_candidate": (
            decision_rows_with_candidate
        ),
        "decision_rows_with_no_candidate": (
            decision_rows_without_candidate
        ),
        "strategy_candidate_counts": dict(
            sorted(
                strategy_counts.items()
            )
        ),
        "strategy_map_status_counts": {
            strategy: dict(
                sorted(
                    counts.items()
                )
            )
            for strategy, counts
            in sorted(
                strategy_status_counts.items()
            )
        },
        "strategy_family_status_counts": {
            family: dict(
                sorted(
                    counts.items()
                )
            )
            for family, counts
            in sorted(
                family_status_counts.items()
            )
        },
        "execution_block_reason_counts": dict(
            sorted(
                execution_block_counts.items()
            )
        ),
        "legacy_comparison": {
            "legacy_rows_provided": (
                legacy_path is not None
            ),
            "legacy_unique_strategy_key_count": len(
                legacy_keys
            ),
            "overlap_key_count": len(
                overlap
            ),
            "feature_native_only_key_count": len(
                new_only
            ),
            "legacy_only_key_count": len(
                legacy_only
            ),
            "feature_native_expands_candidate_universe": (
                len(candidate_keys)
                > len(legacy_keys)
                if legacy_keys
                else None
            ),
        },
        "architectural_changes": [
            "full_feature_native_asset_option_regime_inputs",
            "defined_risk_only_removed_as_strategy_family",
            "concrete_strategy_maps_replace_family_expansion",
            "regime_context_scores_but_does_not_create_direction",
            "economic_scores_do_not_hard_filter_candidates",
            "execution_and_required_structure_are_hard_gates",
            "call_credit_spread_is_concrete_strategy_map",
            "legacy_candidate_chain_preserved_as_control",
        ],
        "recommended_next_action": (
            "adapt_stage11_candidate_generation_to_call_feature_native_core_and_expand_holding_periods"
            if not blockers
            else "resolve_feature_native_candidate_basis_blockers"
        ),
        "paths": {
            "map_catalog": str(
                catalog_path
            ),
            "map_feature_lineage": str(
                lineage_path
            ),
            "family_rows": str(
                family_rows_path
            ),
            "candidate_basis_rows": str(
                candidate_rows_path
            ),
            "family_sample": str(
                family_sample_path
            ),
            "candidate_sample": str(
                candidate_sample_path
            ),
            "strategy_summary": str(
                strategy_summary_path
            ),
            "family_summary": str(
                family_summary_path
            ),
            "legacy_comparison": str(
                legacy_comparison_path
            ),
            "summary": str(
                summary_path
            ),
        },
        "inputs": {
            "assembly_v3_summary": str(
                assembly_summary_path
            ),
            "assembly_v3_rows": str(
                assembly_rows_path
            ),
            "assembly_v3_rows_sha256": (
                sha256(
                    assembly_rows_path
                )
            ),
            "legacy_candidate_rows": (
                str(legacy_path)
                if legacy_path
                else None
            ),
            "legacy_candidate_rows_sha256": (
                sha256(legacy_path)
                if legacy_path
                else None
            ),
        },
        "source_modification_performed": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
    }

    write_json(
        summary_path,
        summary,
    )
    print(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
