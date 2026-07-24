from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SCHEMA_VERSION = (
    "signalforge_all_structure_walk_forward_expectancy_basis_lock.v2"
)
ARTIFACT_TYPE = (
    "signalforge_all_structure_walk_forward_expectancy_basis_lock"
)

EXPECTED_FEATURE_SUMMARY_SHA256 = (
    "ab543bfa3d656e1b0a66cddabf4a30dd465ff20fac7c56ded36d9060cc1a94cc"
)
EXPECTED_FEATURE_SOURCE_SHA256 = (
    "061147e2a27ee5cd2f32705204c8d105ff9eff012cb7389ce27dbb682778735a"
)

EXPECTED_TOTAL_ROWS = 6_023_199
EXPECTED_LABEL_ELIGIBLE_ROWS = 6_023_199
EXPECTED_LABELED_ROWS = 3_673_743
EXPECTED_SAME_EXPIRATION_ROWS = 4_935_443
EXPECTED_MULTI_EXPIRATION_ROWS = 1_087_756
EXPECTED_REFERENCE_COVERED_100 = 5_989_838
EXPECTED_REFERENCE_UNCOVERED_100 = 33_361

MINIMUM_PRIOR_LABELED_COUNT = 100
HIERARCHY = (
    "exact",
    "strategy_horizon_symbol",
    "strategy_horizon_profile",
    "strategy_horizon",
    "strategy",
    "global_geometry",
)
EXPECTED_CHOSEN_LEVEL_COUNTS = {
    "exact": 3_314_849,
    "strategy_horizon_symbol": 2_382_845,
    "strategy_horizon_profile": 124_577,
    "strategy_horizon": 147_509,
    "strategy": 19_742,
    "global_geometry": 316,
    "insufficient_prior_labels": 33_361,
}
EXPECTED_THRESHOLD_100_COUNTS = {
    "exact": 3_314_849,
    "strategy_horizon_symbol": 5_697_694,
    "strategy_horizon_profile": 5_514_136,
    "strategy_horizon": 5_969_780,
    "strategy": 5_989_522,
    "global_geometry": 5_989_838,
}


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _latest_ready_summary(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_all_structure_label_availability_"
        "confidence_features_summary.json"
    )
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob(filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            value = read_json(path)
        except Exception:
            continue
        metrics = value.get("metrics") or {}
        assessment = value.get("assessment") or {}
        feature_contract = value.get("feature_contract") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and clean(value.get("schema_version"))
            == "signalforge_all_structure_label_availability_confidence_features.v2"
            and int(metrics.get("feature_row_count") or 0)
            == EXPECTED_TOTAL_ROWS
            and int(metrics.get("unique_structure_id_count") or 0)
            == EXPECTED_TOTAL_ROWS
            and int(metrics.get("label_eligible_count") or 0)
            == EXPECTED_LABEL_ELIGIBLE_ROWS
            and int(metrics.get("labeled_outcome_count") or 0)
            == EXPECTED_LABELED_ROWS
            and int(metrics.get("same_expiration_count") or 0)
            == EXPECTED_SAME_EXPIRATION_ROWS
            and int(metrics.get("multi_expiration_count") or 0)
            == EXPECTED_MULTI_EXPIRATION_ROWS
            and int(
                metrics.get(
                    "eligible_rows_with_reference_evidence_100_count"
                )
                or 0
            )
            == EXPECTED_REFERENCE_COVERED_100
            and int(
                metrics.get(
                    "eligible_rows_without_reference_evidence_100_count"
                )
                or 0
            )
            == EXPECTED_REFERENCE_UNCOVERED_100
            and bool(
                assessment.get("walk_forward_basis_relock_authorized")
            )
            and not bool(
                assessment.get(
                    "walk_forward_probability_feature_rebuild_authorized"
                )
            )
            and bool(
                feature_contract.get(
                    "all_rule_compliant_structures_label_eligible"
                )
            )
            and not bool(
                feature_contract.get(
                    "current_period_label_availability_used_as_filter"
                )
            )
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfied the expanded lock contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_ready_summary(repo_root)
    actual_summary_hash = sha256(summary_path)
    if actual_summary_hash != EXPECTED_FEATURE_SUMMARY_SHA256:
        raise ValueError(
            "Feature summary changed: "
            f"expected {EXPECTED_FEATURE_SUMMARY_SHA256}, "
            f"found {actual_summary_hash}"
        )

    source_path = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_label_availability_confidence_features.py"
    )
    if not source_path.is_file():
        raise FileNotFoundError(f"Feature source is missing: {source_path}")
    actual_source_hash = sha256(source_path)
    if actual_source_hash != EXPECTED_FEATURE_SOURCE_SHA256:
        raise ValueError(
            "Feature source changed: "
            f"expected {EXPECTED_FEATURE_SOURCE_SHA256}, "
            f"found {actual_source_hash}"
        )

    paths = summary.get("paths") or {}
    threshold_path = Path(clean(paths.get("threshold_coverage")))
    reference_path = Path(clean(paths.get("reference_distribution")))
    year_path = Path(clean(paths.get("year")))
    candidate_type_path = Path(clean(paths.get("candidate_type")))
    for path in (
        threshold_path,
        reference_path,
        year_path,
        candidate_type_path,
    ):
        if not path.is_file():
            raise FileNotFoundError(
                f"Required feature report is missing: {path}"
            )

    return {
        "summary_path": summary_path,
        "summary": summary,
        "source_path": source_path,
        "threshold_path": threshold_path,
        "reference_path": reference_path,
        "year_path": year_path,
        "candidate_type_path": candidate_type_path,
    }


def aggregate_threshold_coverage(
    rows: list[dict[str, str]],
    threshold: int,
) -> list[dict[str, Any]]:
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows:
        if int(row["minimum_prior_labeled_count"]) != int(threshold):
            continue
        level = row["hierarchy_level"]
        totals[level][0] += int(row["eligible_structure_count"])
        totals[level][1] += int(row["structures_meeting_threshold"])
    output = []
    for level in HIERARCHY:
        eligible, meeting = totals[level]
        output.append(
            {
                "hierarchy_level": level,
                "minimum_prior_labeled_count": threshold,
                "eligible_structure_count": eligible,
                "structures_meeting_threshold": meeting,
                "threshold_coverage_fraction":
                    meeting / eligible if eligible else None,
            }
        )
    return output


def aggregate_chosen_levels(
    rows: list[dict[str, str]],
) -> list[dict[str, Any]]:
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for row in rows:
        level = row["reference_evidence_level_100"]
        totals[level][0] += int(row["structure_count"])
        totals[level][1] += int(row["label_eligible_count"])
        totals[level][2] += int(row["labeled_count"])

    order = (*HIERARCHY, "insufficient_prior_labels")
    output = []
    for level in order:
        structure_count, eligible_count, labeled_count = totals[level]
        output.append(
            {
                "chosen_hierarchy_level": level,
                "structure_count": structure_count,
                "label_eligible_count": eligible_count,
                "currently_labeled_count": labeled_count,
                "fraction_of_label_eligible_universe": (
                    eligible_count / EXPECTED_LABEL_ELIGIBLE_ROWS
                ),
            }
        )
    return output


def eligible_without_reference_by_year(
    rows: list[dict[str, str]],
) -> list[dict[str, Any]]:
    output = []
    for row in rows:
        eligible = int(row["label_eligible_count"])
        covered = int(
            row["eligible_with_reference_evidence_100_count"]
        )
        output.append(
            {
                "decision_year": int(row["decision_year"]),
                "label_eligible_count": eligible,
                "eligible_with_reference_evidence_100_count": covered,
                "eligible_without_reference_evidence_100_count":
                    eligible - covered,
                "reference_coverage_fraction":
                    covered / eligible if eligible else None,
            }
        )
    return output


def run_lock(*, repo_root: Path, output_dir: Path) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    inputs = discover_inputs(repo_root)
    threshold_rows = read_csv(inputs["threshold_path"])
    reference_rows = read_csv(inputs["reference_path"])
    year_rows = read_csv(inputs["year_path"])
    candidate_type_rows = read_csv(inputs["candidate_type_path"])

    threshold_100 = aggregate_threshold_coverage(
        threshold_rows,
        MINIMUM_PRIOR_LABELED_COUNT,
    )
    chosen_levels = aggregate_chosen_levels(reference_rows)
    uncovered_by_year = eligible_without_reference_by_year(year_rows)

    observed_chosen = {
        row["chosen_hierarchy_level"]: int(
            row["label_eligible_count"]
        )
        for row in chosen_levels
    }
    observed_threshold = {
        row["hierarchy_level"]: int(
            row["structures_meeting_threshold"]
        )
        for row in threshold_100
    }
    uncovered_after_2021 = sum(
        int(row["eligible_without_reference_evidence_100_count"])
        for row in uncovered_by_year
        if int(row["decision_year"]) > 2021
    )
    candidate_type_total = sum(
        int(row["structure_count"])
        for row in candidate_type_rows
    )

    feature_contract = inputs["summary"].get("feature_contract") or {}

    checks = {
        "feature_summary_exact":
            sha256(inputs["summary_path"])
            == EXPECTED_FEATURE_SUMMARY_SHA256,
        "feature_source_exact":
            sha256(inputs["source_path"])
            == EXPECTED_FEATURE_SOURCE_SHA256,
        "chosen_level_counts_exact":
            observed_chosen == EXPECTED_CHOSEN_LEVEL_COUNTS,
        "chosen_level_eligible_total_exact":
            sum(observed_chosen.values())
            == EXPECTED_LABEL_ELIGIBLE_ROWS,
        "threshold_100_counts_exact":
            observed_threshold == EXPECTED_THRESHOLD_100_COUNTS,
        "reference_covered_exact":
            sum(
                value
                for key, value in observed_chosen.items()
                if key != "insufficient_prior_labels"
            )
            == EXPECTED_REFERENCE_COVERED_100,
        "reference_uncovered_exact":
            observed_chosen["insufficient_prior_labels"]
            == EXPECTED_REFERENCE_UNCOVERED_100,
        "uncovered_after_2021_zero":
            uncovered_after_2021 == 0,
        "candidate_type_report_total_exact":
            candidate_type_total == EXPECTED_TOTAL_ROWS,
        "all_rule_compliant_structures_label_eligible":
            bool(
                feature_contract.get(
                    "all_rule_compliant_structures_label_eligible"
                )
            ),
        "same_and_multi_expiration_retained":
            bool(
                feature_contract.get(
                    "same_expiration_geometry_retained"
                )
            )
            and bool(
                feature_contract.get(
                    "multi_expiration_geometry_retained"
                )
            ),
        "candidate_type_not_live_feature":
            not bool(
                feature_contract.get(
                    "candidate_type_used_as_live_feature"
                )
            ),
        "same_day_history_excluded":
            bool(
                feature_contract.get(
                    "same_day_rows_excluded_from_history"
                )
            ),
        "outcome_values_not_used_in_confidence_features":
            not bool(
                feature_contract.get(
                    "outcome_values_used_in_confidence_features"
                )
            ),
        "current_label_availability_not_filter":
            not bool(
                feature_contract.get(
                    "current_period_label_availability_used_as_filter"
                )
            ),
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "grouped_selection_not_run": True,
        "promotion_not_performed": True,
    }
    blockers = [
        name
        for name, passed in checks.items()
        if not passed
    ]

    threshold_output = (
        output_dir
        / "signalforge_walk_forward_expectancy_basis_"
        "threshold_100_coverage.csv"
    )
    chosen_output = (
        output_dir
        / "signalforge_walk_forward_expectancy_basis_"
        "chosen_level_distribution.csv"
    )
    year_output = (
        output_dir
        / "signalforge_walk_forward_expectancy_basis_"
        "uncovered_by_year.csv"
    )
    write_csv(threshold_output, threshold_100)
    write_csv(chosen_output, chosen_levels)
    write_csv(year_output, uncovered_by_year)

    lock_path = (
        output_dir
        / "signalforge_walk_forward_expectancy_basis_lock.json"
    )
    lock = {
        "artifact_type":
            "signalforge_walk_forward_expectancy_basis_lock",
        "schema_version": SCHEMA_VERSION,
        "lock_state": "locked" if not blockers else "blocked",
        "label_contract": {
            "training_label_required":
                "data_state_equals_complete",
            "positive_outcome_definition":
                "net_pnl_per_contract_dollars_strictly_greater_than_zero",
            "all_rule_compliant_structures_candidate_eligible": True,
            "same_expiration_candidate_eligible": True,
            "multi_expiration_candidate_eligible": True,
            "scheduled_close_labels_included": True,
            "prespecified_prior_close_labels_included": True,
            "multi_expiration_exact_date_close_labels_included": True,
            "censored_rows_retained_but_not_used_as_outcome_labels":
                True,
        },
        "walk_forward_contract": {
            "history_cutoff":
                "labeled_outcome_decision_date_strictly_less_than_"
                "candidate_decision_date",
            "same_day_labels_excluded": True,
            "future_labels_excluded": True,
            "minimum_prior_labeled_count":
                MINIMUM_PRIOR_LABELED_COUNT,
            "fallback_hierarchy": list(HIERARCHY),
            "global_fallback_partitioned_by_geometry": True,
            "insufficient_history_action":
                "retain_candidate_with_unscored_"
                "insufficient_history_status",
        },
        "ranking_contract": {
            "primary_rank_basis":
                "historical_probability_of_strictly_positive_net_pnl",
            "positive_or_negative_expectancy_used_as_filter": False,
            "historical_expected_return_carried_as_secondary_feature":
                True,
            "historical_sample_count_carried_as_confidence_feature":
                True,
            "historical_label_availability_carried_as_confidence_feature":
                True,
            "candidate_type_allowed_as_ranking_feature": False,
            "future_label_availability_allowed_as_filter": False,
        },
        "promotion_authorized": False,
        "expectancy_training_authorized": False,
        "grouped_selection_authorized": False,
    }
    write_json(lock_path, lock)

    summary_path = (
        output_dir
        / "signalforge_all_structure_walk_forward_"
        "expectancy_basis_lock_summary.json"
    )
    summary = {
        "adapter_type":
            "all_structure_walk_forward_expectancy_basis_lock_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract":
            "all_structure_walk_forward_expectancy_basis_lock",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "feature_summary_path": str(inputs["summary_path"]),
            "feature_summary_sha256":
                sha256(inputs["summary_path"]),
            "feature_source_path": str(inputs["source_path"]),
            "feature_source_sha256":
                sha256(inputs["source_path"]),
            "threshold_coverage_path":
                str(inputs["threshold_path"]),
            "reference_distribution_path":
                str(inputs["reference_path"]),
            "year_path": str(inputs["year_path"]),
            "candidate_type_path":
                str(inputs["candidate_type_path"]),
        },
        "lock": lock,
        "metrics": {
            "label_eligible_count":
                EXPECTED_LABEL_ELIGIBLE_ROWS,
            "same_expiration_count":
                EXPECTED_SAME_EXPIRATION_ROWS,
            "multi_expiration_count":
                EXPECTED_MULTI_EXPIRATION_ROWS,
            "currently_labeled_count":
                EXPECTED_LABELED_ROWS,
            "eligible_with_minimum_100_prior_labels_count":
                EXPECTED_REFERENCE_COVERED_100,
            "eligible_without_minimum_100_prior_labels_count":
                EXPECTED_REFERENCE_UNCOVERED_100,
            "eligible_with_minimum_100_prior_labels_fraction":
                EXPECTED_REFERENCE_COVERED_100
                / EXPECTED_LABEL_ELIGIBLE_ROWS,
            "chosen_level_counts": observed_chosen,
            "threshold_100_counts": observed_threshold,
            "uncovered_after_2021_count":
                uncovered_after_2021,
        },
        "paths": {
            "lock": str(lock_path),
            "threshold_100_coverage":
                str(threshold_output),
            "chosen_level_distribution":
                str(chosen_output),
            "uncovered_by_year": str(year_output),
            "summary": str(summary_path),
        },
        "assessment": {
            "walk_forward_probability_feature_rebuild_authorized":
                not blockers,
            "expectancy_training_authorized": False,
            "grouped_selection_authorized": False,
        },
        "recommended_next_action": (
            "rebuild all-structure walk-forward positive-outcome "
            "probability and return-distribution features under this "
            "locked hierarchy, using only complete labels from strictly "
            "prior dates. Retain all 6,023,199 candidates and mark the "
            "33,361 early-history rows unscored rather than filtering them."
            if not blockers
            else "resolve basis-lock blockers before probability feature rebuilding."
        ),
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "training_authorized": False,
        "grouped_selection_run": False,
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    print("")
    print("--- expanded walk-forward expectancy basis lock compact ---")
    print(f"is_ready: {summary['is_ready']}")
    print(f"blocker_count: {summary['blocker_count']}")
    print(
        "label_eligible_count: "
        f"{EXPECTED_LABEL_ELIGIBLE_ROWS:,}"
    )
    print(
        "currently_labeled_count: "
        f"{EXPECTED_LABELED_ROWS:,}"
    )
    print(
        "eligible_with_minimum_100_prior_labels_count: "
        f"{EXPECTED_REFERENCE_COVERED_100:,}"
    )
    print(
        "eligible_without_minimum_100_prior_labels_count: "
        f"{EXPECTED_REFERENCE_UNCOVERED_100:,}"
    )
    print(
        "eligible_with_minimum_100_prior_labels_fraction: "
        f"{EXPECTED_REFERENCE_COVERED_100 / EXPECTED_LABEL_ELIGIBLE_ROWS:.6f}"
    )
    print(
        f"uncovered_after_2021_count: "
        f"{uncovered_after_2021:,}"
    )
    print(
        "walk_forward_probability_feature_rebuild_authorized: "
        f"{summary['assessment']['walk_forward_probability_feature_rebuild_authorized']}"
    )
    print("expectancy_training_authorized: False")
    print("grouped_selection_authorized: False")
    print(
        f"recommended_next_action: "
        f"{summary['recommended_next_action']}"
    )
    return summary
