
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.447"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_context_scheduler_semantic_predecessor_closure_v1447"
)

V1443_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_context_bounded_search_scheduler_v1443/"
    "opportunity_context_bounded_search_scheduler_result_v1443.json"
)

SCHEDULER_CORE_REL = Path(
    "src/signalforge/engines/construction/opportunity_search_context.py"
)
GENERATOR_CORE_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

RECORD_KEY = (
    "opportunity_context_scheduler_semantic_predecessor_closure_v1447"
)
CLOSURE_DOC_NAME = (
    "OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_CLOSURE.md"
)

DECISION = (
    "OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_"
    "DOCUMENTED_COMPLETE_ACCEPTED"
)
STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"

NEXT_GATE = (
    "RECONCILE_193_REQUEST_BOUNDED_GENERATION_READINESS_"
    "FROM_CLOSED_OPPORTUNITY_CONTEXT_SCHEDULER"
)

EXPECTED_HORIZONS = (5, 10, 20, 40, 60)
EXPECTED_OPERATOR_COUNT = 16


def read_json(path: Path) -> Any:
    return json.loads(
        path.read_text(
            encoding="utf-8-sig",
        )
    )


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    path.write_text(
        json.dumps(
            obj,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()

    with path.open("rb") as fh:
        for chunk in iter(
            lambda: fh.read(1024 * 1024),
            b"",
        ):
            h.update(chunk)

    return h.hexdigest()


def stage_snapshot(
    obj: dict[str, Any],
) -> Any:
    return copy.deepcopy(
        obj.get("stages")
    )


def append_markdown(
    path: Path,
    heading: str,
    body: str,
) -> None:
    text = path.read_text(
        encoding="utf-8-sig",
    )
    marker = f"## {heading}"

    if marker in text:
        raise RuntimeError(
            "workflow documentation already contains "
            f"v1447 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += (
        "\n"
        + marker
        + "\n\n"
        + body.strip()
        + "\n"
    )

    path.write_text(
        text,
        encoding="utf-8",
        newline="\n",
    )


def scalar_bool(
    obj: dict[str, Any],
    key: str,
    expected: bool,
    blockers: list[str],
) -> None:
    actual = obj.get(key)

    if actual is not expected:
        blockers.append(
            f"v1443_{key}_mismatch:"
            f"{actual}!={expected}"
        )


def validate_v1443(
    repo: Path,
    result_path: Path,
    result: dict[str, Any],
) -> tuple[
    list[str],
    dict[str, Any],
]:
    blockers: list[str] = []
    evidence: dict[str, Any] = {}

    if result.get("is_ready") is not True:
        blockers.append(
            "v1443_not_ready"
        )

    expected_decision = (
        "OPPORTUNITY_CHARACTERIZATION_CONTEXT_"
        "BOUND_TO_BOUNDED_SEARCH_SCHEDULING_ACCEPTED"
    )

    if result.get("decision") != expected_decision:
        blockers.append(
            "v1443_decision_mismatch:"
            f"{result.get('decision')}!={expected_decision}"
        )

    if result.get("blocker_count") != 0:
        blockers.append(
            "v1443_blocker_count_nonzero:"
            f"{result.get('blocker_count')}"
        )

    if result.get("decision_date") != "2026-08-27":
        blockers.append(
            "v1443_decision_date_mismatch:"
            f"{result.get('decision_date')}"
        )

    if result.get(
        "opportunity_population_row_count"
    ) != 965:
        blockers.append(
            "v1443_opportunity_population_row_count_mismatch:"
            f"{result.get('opportunity_population_row_count')}"
        )

    if result.get(
        "opportunity_population_symbol_count"
    ) != 193:
        blockers.append(
            "v1443_opportunity_population_symbol_count_mismatch:"
            f"{result.get('opportunity_population_symbol_count')}"
        )

    horizons = tuple(
        result.get("opportunity_horizons")
        or ()
    )

    if horizons != EXPECTED_HORIZONS:
        blockers.append(
            "v1443_opportunity_horizons_mismatch:"
            f"{horizons}"
        )

    if result.get("opportunity_role") != (
        "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY"
    ):
        blockers.append(
            "v1443_opportunity_role_mismatch:"
            f"{result.get('opportunity_role')}"
        )

    if result.get("scheduler_role") != (
        "DETERMINISTIC_TIEBREAK_ONLY"
    ):
        blockers.append(
            "v1443_scheduler_role_mismatch:"
            f"{result.get('scheduler_role')}"
        )

    scalar_bool(
        result,
        "operator_membership_preserved",
        True,
        blockers,
    )
    scalar_bool(
        result,
        "family_gate",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "hard_cap_mutation",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "conditioned_deterministic_replay",
        True,
        blockers,
    )

    if result.get(
        "baseline_candidate_count"
    ) != 512:
        blockers.append(
            "v1443_baseline_candidate_count_mismatch:"
            f"{result.get('baseline_candidate_count')}"
        )

    if result.get(
        "conditioned_candidate_count"
    ) != 512:
        blockers.append(
            "v1443_conditioned_candidate_count_mismatch:"
            f"{result.get('conditioned_candidate_count')}"
        )

    if result.get(
        "conditioned_duplicate_candidate_key_count"
    ) != 0:
        blockers.append(
            "v1443_duplicate_candidate_key_count_nonzero:"
            f"{result.get('conditioned_duplicate_candidate_key_count')}"
        )

    if result.get(
        "conditioned_equal_strike_diagonal_count"
    ) != 0:
        blockers.append(
            "v1443_equal_strike_diagonal_count_nonzero:"
            f"{result.get('conditioned_equal_strike_diagonal_count')}"
        )

    registry_order = tuple(
        result.get("registry_operator_order")
        or ()
    )
    conditioned_order = tuple(
        result.get(
            "opportunity_conditioned_operator_order"
        )
        or ()
    )

    if len(registry_order) != EXPECTED_OPERATOR_COUNT:
        blockers.append(
            "v1443_registry_operator_count_mismatch:"
            f"{len(registry_order)}"
        )

    if len(set(registry_order)) != len(
        registry_order
    ):
        blockers.append(
            "v1443_registry_operator_duplicates"
        )

    if len(conditioned_order) != EXPECTED_OPERATOR_COUNT:
        blockers.append(
            "v1443_conditioned_operator_count_mismatch:"
            f"{len(conditioned_order)}"
        )

    if set(conditioned_order) != set(
        registry_order
    ):
        blockers.append(
            "v1443_conditioned_operator_membership_changed"
        )

    baseline_counts = result.get(
        "baseline_operator_counts"
    ) or {}
    conditioned_counts = result.get(
        "conditioned_operator_counts"
    ) or {}
    count_delta = result.get(
        "per_operator_count_delta"
    ) or {}

    if not isinstance(
        baseline_counts,
        dict,
    ):
        blockers.append(
            "v1443_baseline_operator_counts_not_mapping"
        )
        baseline_counts = {}

    if not isinstance(
        conditioned_counts,
        dict,
    ):
        blockers.append(
            "v1443_conditioned_operator_counts_not_mapping"
        )
        conditioned_counts = {}

    if len(
        {
            key
            for key, value in baseline_counts.items()
            if int(value) > 0
        }
    ) != EXPECTED_OPERATOR_COUNT:
        blockers.append(
            "v1443_baseline_operator_coverage_not_16"
        )

    if len(
        {
            key
            for key, value in conditioned_counts.items()
            if int(value) > 0
        }
    ) != EXPECTED_OPERATOR_COUNT:
        blockers.append(
            "v1443_conditioned_operator_coverage_not_16"
        )

    if set(
        baseline_counts
    ) != set(
        registry_order
    ):
        blockers.append(
            "v1443_baseline_operator_count_keys_mismatch"
        )

    if set(
        conditioned_counts
    ) != set(
        registry_order
    ):
        blockers.append(
            "v1443_conditioned_operator_count_keys_mismatch"
        )

    if not isinstance(
        count_delta,
        dict,
    ):
        blockers.append(
            "v1443_per_operator_count_delta_not_mapping"
        )
        count_delta = {}

    if set(
        count_delta
    ) != set(
        registry_order
    ):
        blockers.append(
            "v1443_per_operator_count_delta_keys_mismatch"
        )
    else:
        for operator_id, value in (
            count_delta.items()
        ):
            try:
                numeric = int(value)
            except Exception:
                blockers.append(
                    "v1443_per_operator_count_delta_noninteger:"
                    f"{operator_id}:{value}"
                )
                continue

            if abs(numeric) > 1:
                blockers.append(
                    "v1443_per_operator_count_delta_exceeds_1:"
                    f"{operator_id}:{numeric}"
                )

    removed = result.get(
        "baseline_conditioned_candidate_set_removed_count"
    )
    added = result.get(
        "baseline_conditioned_candidate_set_added_count"
    )

    if removed != added:
        blockers.append(
            "v1443_candidate_set_removed_added_count_imbalance:"
            f"{removed}!={added}"
        )

    if removed is None:
        blockers.append(
            "v1443_candidate_set_removed_count_missing"
        )

    if added is None:
        blockers.append(
            "v1443_candidate_set_added_count_missing"
        )

    if result.get(
        "frozen_validation_result_count"
    ) != 512:
        blockers.append(
            "v1443_frozen_validation_result_count_mismatch:"
            f"{result.get('frozen_validation_result_count')}"
        )

    if result.get(
        "frozen_validation_exception_count"
    ) != 0:
        blockers.append(
            "v1443_frozen_validation_exception_count_nonzero:"
            f"{result.get('frozen_validation_exception_count')}"
        )

    if result.get(
        "frozen_valid_count"
    ) != 512:
        blockers.append(
            "v1443_frozen_valid_count_mismatch:"
            f"{result.get('frozen_valid_count')}"
        )

    if result.get(
        "frozen_invalid_count"
    ) != 0:
        blockers.append(
            "v1443_frozen_invalid_count_nonzero:"
            f"{result.get('frozen_invalid_count')}"
        )

    parity = result.get(
        "frozen_parity_fraction"
    )

    try:
        parity_value = float(parity)
    except Exception:
        parity_value = None

    if parity_value != 1.0:
        blockers.append(
            "v1443_frozen_parity_fraction_mismatch:"
            f"{parity}"
        )

    if result.get("forecast_role") != (
        "QUANTITATIVE_SEARCH_AUTHORITY"
    ):
        blockers.append(
            "v1443_forecast_role_mismatch:"
            f"{result.get('forecast_role')}"
        )

    scalar_bool(
        result,
        "opportunity_consumed_by_generator",
        True,
        blockers,
    )
    scalar_bool(
        result,
        "opportunity_adapter_pending",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "strategy_family_eligibility_authority",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "historical_expectancy_search_input",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "old_stage04_strategy_mapping_used",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "full_cartesian_materialization",
        False,
        blockers,
    )

    if result.get(
        "live_distinct_request_count_generated"
    ) != 1:
        blockers.append(
            "v1443_live_distinct_request_count_generated_mismatch:"
            f"{result.get('live_distinct_request_count_generated')}"
        )

    scalar_bool(
        result,
        "live_193_request_generation",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "forecast_conditioned_valuation_started",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "execution_fill_advance",
        False,
        blockers,
    )
    scalar_bool(
        result,
        "workflow_mutation",
        False,
        blockers,
    )

    scheduler_path = Path(
        str(
            result.get(
                "scheduler_core_path"
            )
            or ""
        )
    )
    generator_path = Path(
        str(
            result.get(
                "bounded_generator_path"
            )
            or ""
        )
    )

    if not scheduler_path.is_absolute():
        scheduler_path = repo / scheduler_path

    if not generator_path.is_absolute():
        generator_path = repo / generator_path

    expected_scheduler_path = (
        repo
        / SCHEDULER_CORE_REL
    ).resolve()
    expected_generator_path = (
        repo
        / GENERATOR_CORE_REL
    ).resolve()

    if not scheduler_path.is_file():
        blockers.append(
            "v1443_scheduler_core_missing:"
            f"{scheduler_path}"
        )
    else:
        if (
            scheduler_path.resolve()
            != expected_scheduler_path
        ):
            blockers.append(
                "v1443_scheduler_core_path_mismatch:"
                f"{scheduler_path.resolve()}!="
                f"{expected_scheduler_path}"
            )

        actual = sha256_file(
            scheduler_path
        )
        expected = result.get(
            "scheduler_core_sha256"
        )

        if actual != expected:
            blockers.append(
                "v1443_scheduler_core_sha256_mismatch:"
                f"{actual}!={expected}"
            )

    if not generator_path.is_file():
        blockers.append(
            "v1443_bounded_generator_missing:"
            f"{generator_path}"
        )
    else:
        if (
            generator_path.resolve()
            != expected_generator_path
        ):
            blockers.append(
                "v1443_bounded_generator_path_mismatch:"
                f"{generator_path.resolve()}!="
                f"{expected_generator_path}"
            )

        actual = sha256_file(
            generator_path
        )
        expected = result.get(
            "bounded_generator_sha256"
        )

        if actual != expected:
            blockers.append(
                "v1443_bounded_generator_sha256_mismatch:"
                f"{actual}!={expected}"
            )

    fingerprint = str(
        result.get(
            "opportunity_context_fingerprint"
        )
        or ""
    )

    if len(fingerprint) != 64:
        blockers.append(
            "v1443_opportunity_context_fingerprint_not_sha256_length"
        )

    evidence = {
        "accepted_scheduler_result_path":
            str(result_path.resolve()),
        "accepted_scheduler_result_sha256":
            sha256_file(result_path),
        "accepted_scheduler_decision":
            result.get("decision"),
        "opportunity_context_fingerprint":
            fingerprint,
        "opportunity_role":
            result.get("opportunity_role"),
        "scheduler_role":
            result.get("scheduler_role"),
        "operator_membership_preserved":
            result.get(
                "operator_membership_preserved"
            ),
        "registry_operator_count":
            len(registry_order),
        "conditioned_operator_coverage_count":
            len(
                {
                    key
                    for key, value in conditioned_counts.items()
                    if int(value) > 0
                }
            )
            if conditioned_counts
            else 0,
        "baseline_candidate_count":
            result.get(
                "baseline_candidate_count"
            ),
        "conditioned_candidate_count":
            result.get(
                "conditioned_candidate_count"
            ),
        "candidate_set_removed_count":
            removed,
        "candidate_set_added_count":
            added,
        "frozen_parity_fraction":
            parity_value,
        "scheduler_core_path":
            str(expected_scheduler_path),
        "scheduler_core_sha256":
            (
                sha256_file(
                    expected_scheduler_path
                )
                if expected_scheduler_path.is_file()
                else None
            ),
        "bounded_generator_path":
            str(expected_generator_path),
        "bounded_generator_sha256":
            (
                sha256_file(
                    expected_generator_path
                )
                if expected_generator_path.is_file()
                else None
            ),
    }

    return blockers, evidence


def find_prior_canary_closure(
    stage_status: dict[str, Any],
) -> tuple[
    str | None,
    dict[str, Any] | None,
]:
    target_decision = (
        "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_"
        "CANARY_DOCUMENTED_COMPLETE_ACCEPTED"
    )

    matches = []

    for key, value in stage_status.items():
        if not isinstance(
            value,
            dict,
        ):
            continue

        if (
            value.get("decision")
            == target_decision
            and value.get("status")
            == "COMPLETE_ACCEPTED"
        ):
            matches.append(
                (str(key), value)
            )

    if len(matches) == 1:
        return matches[0]

    return None, None


def detect_partial_scheduler_closures(
    workflow_paths: dict[str, Path],
) -> list[str]:
    markers = []

    terms = (
        "opportunity_context_scheduler_workflow_closure_v1444",
        "opportunity_context_scheduler_workflow_closure_v1445",
        "opportunity_context_scheduler_workflow_closure_v1446",
        "opportunity characterization context scheduler workflow closure — v1.0.444",
        "opportunity characterization context scheduler workflow closure — v1.0.445",
        "opportunity characterization context scheduler workflow closure — v1.0.446",
        "opportunity_characterization_context_scheduler_binding_documented_complete_accepted",
        "opportunity_characterization_context_scheduler_documented_complete_accepted",
    )

    for name, path in (
        workflow_paths.items()
    ):
        text = path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        ).lower()

        for term in terms:
            if term.lower() in text:
                markers.append(
                    f"{name}:{term}"
                )

    return markers


def make_record(
    *,
    prior_canary_key: str,
    v1443_path: Path,
    v1443: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    return {
        "runtime_version":
            VERSION,
        "decision":
            DECISION,
        "status":
            STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "predecessor_binding_mode":
            "EXACT_ACCEPTED_V1443_RESULT_PLUS_SEMANTIC_WORKFLOW_PREDECESSOR",
        "prior_canary_workflow_key":
            prior_canary_key,
        "scheduler_binding_authority": {
            "path":
                str(
                    v1443_path.resolve()
                ),
            "sha256":
                sha256_file(
                    v1443_path
                ),
            "decision":
                v1443.get(
                    "decision"
                ),
            "is_ready":
                v1443.get(
                    "is_ready"
                ),
            "blocker_count":
                v1443.get(
                    "blocker_count"
                ),
        },
        "accepted_behavior": {
            "forecast_role":
                "QUANTITATIVE_SEARCH_AUTHORITY",
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
            "scheduler_role":
                "DETERMINISTIC_TIEBREAK_ONLY",
            "opportunity_consumed_by_generator":
                True,
            "operator_membership_preserved":
                True,
            "conditioned_operator_coverage_count":
                EXPECTED_OPERATOR_COUNT,
            "baseline_candidate_count":
                512,
            "conditioned_candidate_count":
                512,
            "conditioned_deterministic_replay":
                True,
            "frozen_validation_result_count":
                512,
            "frozen_valid_count":
                512,
            "frozen_invalid_count":
                0,
            "frozen_parity_fraction":
                1.0,
            "evidence":
                evidence,
        },
        "source_authorities": {
            "opportunity_search_context": {
                "path":
                    evidence.get(
                        "scheduler_core_path"
                    ),
                "sha256":
                    evidence.get(
                        "scheduler_core_sha256"
                    ),
            },
            "bounded_candidate_generator": {
                "path":
                    evidence.get(
                        "bounded_generator_path"
                    ),
                "sha256":
                    evidence.get(
                        "bounded_generator_sha256"
                    ),
            },
        },
        "governance": {
            "strategy_family_eligibility_authority":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "historical_expectancy_search_input":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "full_cartesian_materialization":
                False,
            "opportunity_family_gate_authority":
                False,
            "hard_cap_mutation":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "execution_fill_advance_authorized":
                False,
        },
        "stage_model": {
            "granular_04_stage_model":
                True,
            "existing_stage_records_mutated":
                False,
            "existing_stage_statuses_preserved":
                True,
        },
        "advance_control": {
            "opportunity_context_scheduler_binding_status":
                "COMPLETE_ACCEPTED",
            "opportunity_context_scheduler_downstream_advance_authorized":
                True,
            "population_wide_193_request_generation_authorized":
                False,
            "forecast_conditioned_valuation_authorized":
                False,
            "construction_layer_close_authorized":
                False,
            "execution_fill_advance_authorized":
                False,
            "next_gate":
                NEXT_GATE,
        },
    }


def closure_markdown(
    record: dict[str, Any],
) -> str:
    evidence = (
        record[
            "accepted_behavior"
        ][
            "evidence"
        ]
    )

    return f"""# Opportunity Characterization Context Scheduler Closure

Status: **{STATUS}**

Decision: `{DECISION}`

Overall Construction/Search remains **{REBUILD_STATUS}**.

## Correct predecessor authority

The accepted behavioral authority is the v1443 scheduler-binding result:

`{record['scheduler_binding_authority']['path']}`

v1444, v1445, and v1446 were closure attempts. They are not required to exist
as accepted predecessor artifacts.

## Accepted authority split

Forecast remains **QUANTITATIVE_SEARCH_AUTHORITY**.

Opportunity remains **CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY**.

The scheduler role is **DETERMINISTIC_TIEBREAK_ONLY**.

Opportunity is consumed by the bounded generator but cannot:
- add or remove topology operators;
- become a family gate;
- mutate hard search caps;
- restore Strategy Family Eligibility;
- introduce historical expectancy;
- perform final economic ranking.

## Accepted v1443 evidence

- operator membership preserved: **True**
- conditioned operator coverage: **{evidence['conditioned_operator_coverage_count']} / 16**
- baseline candidates: **{evidence['baseline_candidate_count']}**
- conditioned candidates: **{evidence['conditioned_candidate_count']}**
- candidate-set removed: **{evidence['candidate_set_removed_count']}**
- candidate-set added: **{evidence['candidate_set_added_count']}**
- deterministic conditioned replay: **True**
- frozen v1.5.46 parity: **{evidence['frozen_parity_fraction']:.6f}**

## Prospective source authorities

Opportunity search context:

`{evidence['scheduler_core_path']}`

Bounded candidate generator:

`{evidence['bounded_generator_path']}`

Both are bound by the exact SHA-256 values recorded by the accepted v1443
result and revalidated at this closure.

## Workflow governance

The granular `04a...04k` stage array and all existing stage statuses are
preserved exactly.

No source code is changed by this closure.

No population-wide 193-request generation is authorized here. No
Forecast-conditioned valuation, Construction final closure, or Execution/Fill
advance is authorized.

## Next gate

`{NEXT_GATE}`
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    workflow = (
        repo
        / WORKFLOW_REL
    )

    if not workflow.is_dir():
        raise RuntimeError(
            "workflow/current missing: "
            f"{workflow}"
        )

    workflow_paths = {
        name:
            workflow
            / name
        for name in REQUIRED_WORKFLOW_FILES
    }

    missing = [
        str(path)
        for path in (
            workflow_paths.values()
        )
        if not path.is_file()
    ]

    if missing:
        raise RuntimeError(
            "required workflow/current "
            "authority missing: "
            + "; ".join(
                missing
            )
        )

    v1443_path = (
        repo
        / V1443_RESULT_REL
    )

    if not v1443_path.is_file():
        raise RuntimeError(
            "accepted v1443 scheduler "
            "result missing: "
            f"{v1443_path}"
        )

    v1443 = read_json(
        v1443_path
    )

    blockers, evidence = (
        validate_v1443(
            repo,
            v1443_path,
            v1443,
        )
    )

    live_status = read_json(
        workflow_paths[
            "signalforge_current_stage_status.json"
        ]
    )

    if not isinstance(
        live_status,
        dict,
    ):
        blockers.append(
            "live_stage_status_root_not_object"
        )

    prior_canary_key = None

    if isinstance(
        live_status,
        dict,
    ):
        (
            prior_canary_key,
            prior_canary_record,
        ) = find_prior_canary_closure(
            live_status
        )

        if (
            prior_canary_key
            is None
        ):
            blockers.append(
                "closed_v1442_one_request_canary_"
                "semantic_predecessor_not_resolved"
            )
        else:
            if (
                prior_canary_record.get(
                    "construction_search_rebuild_overall_status"
                )
                != "ACTIVE_UPDATE"
            ):
                blockers.append(
                    "prior_canary_rebuild_status_"
                    "not_active_update"
                )

    partial_markers = (
        detect_partial_scheduler_closures(
            workflow_paths
        )
    )

    if partial_markers:
        blockers.append(
            "partial_v1444_v1446_scheduler_"
            "closure_promotion_detected:"
            + ";".join(
                partial_markers
            )
        )

    closure_live = (
        workflow
        / CLOSURE_DOC_NAME
    )

    if closure_live.exists():
        blockers.append(
            "scheduler_closure_document_"
            "already_exists:"
            f"{closure_live}"
        )

    if isinstance(
        live_status,
        dict,
    ):
        if RECORD_KEY in live_status:
            blockers.append(
                "v1447_record_already_present_"
                "in_live_stage_status"
            )

    if blockers:
        raise RuntimeError(
            "v1447 semantic predecessor "
            "closure preflight blocked: "
            + "; ".join(
                blockers
            )
        )

    original_stages = (
        stage_snapshot(
            live_status
        )
    )

    record = make_record(
        prior_canary_key=(
            prior_canary_key
        ),
        v1443_path=(
            v1443_path
        ),
        v1443=(
            v1443
        ),
        evidence=(
            evidence
        ),
    )

    out_dir = (
        repo
        / OUT_REL
    )

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    staging = (
        out_dir
        / "workflow_current_staging"
    )

    backup = (
        out_dir
        / "workflow_current_pre_v1447_backup"
    )

    if staging.exists():
        shutil.rmtree(
            staging
        )

    if backup.exists():
        shutil.rmtree(
            backup
        )

    staging.mkdir(
        parents=True
    )
    backup.mkdir(
        parents=True
    )

    for name, source in (
        workflow_paths.items()
    ):
        shutil.copy2(
            source,
            backup
            / name,
        )
        shutil.copy2(
            source,
            staging
            / name,
        )

    append_markdown(
        staging
        / "README.md",
        (
            "Opportunity characterization "
            "context scheduler closure — "
            "v1.0.447"
        ),
        (
            f"`{DECISION}`\n\n"
            "The Opportunity characterization-context "
            "scheduler binding is documented "
            "COMPLETE_ACCEPTED directly from the "
            "accepted v1443 behavioral result. "
            "v1444-v1446 closure attempts are not "
            "treated as predecessor authorities.\n\n"
            "Forecast remains quantitative search "
            "authority. Opportunity remains deterministic "
            "characterization-context tiebreak input only. "
            "All granular 04-stage records and statuses "
            "are preserved exactly.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging
        / "DECISIONS.md",
        (
            "v1447 — Opportunity characterization "
            "context scheduler binding COMPLETE_ACCEPTED"
        ),
        (
            "- Bind the closure directly to the accepted "
            "v1443 scheduler-binding result.\n"
            "- Do not require an accepted v1444/v1445/v1446 "
            "closure artifact to exist.\n"
            "- Require 512 baseline and 512 conditioned "
            "candidates, 16/16 operator membership, "
            "deterministic conditioned replay, zero "
            "duplicate keys, zero equal-strike diagonals, "
            "and 512/512 frozen v1.5.46 parity.\n"
            "- Bind the installed "
            "`opportunity_search_context.py` and "
            "`bounded_candidate_generator.py` by exact "
            "SHA-256 from v1443.\n"
            "- Preserve Forecast as quantitative authority "
            "and Opportunity as characterization-context "
            "tiebreak only.\n"
            "- Do not restore Strategy Family Eligibility, "
            "historical-expectancy scheduling, hard-cap "
            "mutation, or full Cartesian generation.\n"
            "- Preserve every granular 04-stage record and "
            "status unchanged.\n"
            "- Do not authorize the 193-request run in this "
            "closure; require a separate readiness gate."
        ),
    )

    (
        staging
        / CLOSURE_DOC_NAME
    ).write_text(
        closure_markdown(
            record
        ),
        encoding="utf-8",
        newline="\n",
    )

    for name in (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
    ):
        obj = read_json(
            workflow_paths[
                name
            ]
        )

        if not isinstance(
            obj,
            dict,
        ):
            raise RuntimeError(
                "workflow JSON root "
                "is not object: "
                f"{name}"
            )

        old_stages = copy.deepcopy(
            obj.get("stages")
        )

        if RECORD_KEY in obj:
            raise RuntimeError(
                "v1447 record already "
                f"present in {name}"
            )

        obj[
            RECORD_KEY
        ] = copy.deepcopy(
            record
        )

        if obj.get(
            "stages"
        ) != old_stages:
            raise RuntimeError(
                "stages mutated while "
                "staging v1447: "
                f"{name}"
            )

        write_json(
            staging
            / name,
            obj,
        )

    lock_obj = read_json(
        workflow_paths[
            "CURRENT_WORKFLOW.lock.json"
        ]
    )

    if not isinstance(
        lock_obj,
        dict,
    ):
        raise RuntimeError(
            "CURRENT_WORKFLOW.lock.json "
            "root is not object"
        )

    if RECORD_KEY in lock_obj:
        raise RuntimeError(
            "v1447 record already "
            "present in workflow lock"
        )

    authority_hashes = {}

    for name in (
        "README.md",
        "DECISIONS.md",
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        CLOSURE_DOC_NAME,
    ):
        authority_hashes[
            name
        ] = sha256_file(
            staging
            / name
        )

    lock_record = copy.deepcopy(
        record
    )

    lock_record[
        "workflow_authority_sha256"
    ] = authority_hashes

    lock_record[
        "promoted_utc"
    ] = datetime.now(
        timezone.utc
    ).isoformat()

    lock_obj[
        RECORD_KEY
    ] = lock_record

    write_json(
        staging
        / "CURRENT_WORKFLOW.lock.json",
        lock_obj,
    )

    staged_status = read_json(
        staging
        / "signalforge_current_stage_status.json"
    )

    if stage_snapshot(
        staged_status
    ) != original_stages:
        raise RuntimeError(
            "staged v1447 changed "
            "live stages[]"
        )

    staged_record = (
        staged_status.get(
            RECORD_KEY
        )
    )

    if not isinstance(
        staged_record,
        dict,
    ):
        raise RuntimeError(
            "staged v1447 record missing"
        )

    if staged_record.get(
        "status"
    ) != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1447 status "
            "is not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged v1447 Construction/Search "
            "status is not ACTIVE_UPDATE"
        )

    if staged_record.get(
        "advance_control",
        {},
    ).get(
        "population_wide_193_request_generation_authorized"
    ) is not False:
        raise RuntimeError(
            "staged v1447 unexpectedly "
            "authorizes 193-request generation"
        )

    promotion_order = (
        "README.md",
        "DECISIONS.md",
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        CLOSURE_DOC_NAME,
        "CURRENT_WORKFLOW.lock.json",
    )

    try:
        for name in (
            promotion_order
        ):
            src = (
                staging
                / name
            )
            dst = (
                workflow
                / name
            )
            tmp = (
                workflow
                / (
                    name
                    + ".v1447.tmp"
                )
            )

            shutil.copy2(
                src,
                tmp,
            )

            os.replace(
                tmp,
                dst,
            )

    except Exception:
        for name in (
            REQUIRED_WORKFLOW_FILES
        ):
            source = (
                backup
                / name
            )

            if not source.is_file():
                continue

            tmp = (
                workflow
                / (
                    name
                    + ".v1447.rollback.tmp"
                )
            )

            shutil.copy2(
                source,
                tmp,
            )

            os.replace(
                tmp,
                workflow
                / name,
            )

        if closure_live.exists():
            closure_live.unlink()

        raise

    promoted_hashes = {}

    for name in (
        promotion_order
    ):
        live = (
            workflow
            / name
        )
        staged = (
            staging
            / name
        )

        live_hash = sha256_file(
            live
        )
        staged_hash = sha256_file(
            staged
        )

        if live_hash != staged_hash:
            raise RuntimeError(
                "promoted workflow "
                "hash mismatch: "
                f"{name}"
            )

        promoted_hashes[
            name
        ] = live_hash

    final_status = read_json(
        workflow
        / "signalforge_current_stage_status.json"
    )

    if stage_snapshot(
        final_status
    ) != original_stages:
        raise RuntimeError(
            "live v1447 promotion "
            "changed stages[]"
        )

    result = {
        "artifact_type":
            "signalforge_opportunity_context_scheduler_"
            "semantic_predecessor_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "opportunity_context_scheduler_binding_status":
            STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "predecessor_binding_mode":
            (
                "EXACT_ACCEPTED_V1443_RESULT_PLUS_"
                "SEMANTIC_WORKFLOW_PREDECESSOR"
            ),
        "resolved_prior_canary_workflow_key":
            prior_canary_key,
        "resolved_scheduler_result_path":
            str(
                v1443_path.resolve()
            ),
        "resolved_scheduler_result_sha256":
            sha256_file(
                v1443_path
            ),
        "resolved_scheduler_decision":
            v1443.get(
                "decision"
            ),
        "v1444_v1446_accepted_result_required":
            False,
        "partial_v1444_v1446_promotion_detected":
            False,
        "selected_symbol":
            v1443.get(
                "selected_symbol"
            ),
        "opportunity_population_row_count":
            v1443.get(
                "opportunity_population_row_count"
            ),
        "opportunity_population_symbol_count":
            v1443.get(
                "opportunity_population_symbol_count"
            ),
        "opportunity_horizons":
            v1443.get(
                "opportunity_horizons"
            ),
        "opportunity_role":
            v1443.get(
                "opportunity_role"
            ),
        "scheduler_role":
            v1443.get(
                "scheduler_role"
            ),
        "opportunity_consumed_by_generator":
            True,
        "operator_membership_preserved":
            True,
        "conditioned_operator_coverage_count":
            EXPECTED_OPERATOR_COUNT,
        "baseline_candidate_count":
            512,
        "conditioned_candidate_count":
            512,
        "candidate_set_removed_count":
            evidence.get(
                "candidate_set_removed_count"
            ),
        "candidate_set_added_count":
            evidence.get(
                "candidate_set_added_count"
            ),
        "conditioned_deterministic_replay":
            True,
        "conditioned_duplicate_candidate_key_count":
            0,
        "conditioned_equal_strike_diagonal_count":
            0,
        "frozen_validation_result_count":
            512,
        "frozen_validation_exception_count":
            0,
        "frozen_valid_count":
            512,
        "frozen_invalid_count":
            0,
        "frozen_parity_fraction":
            1.0,
        "scheduler_core_path":
            evidence.get(
                "scheduler_core_path"
            ),
        "scheduler_core_sha256":
            evidence.get(
                "scheduler_core_sha256"
            ),
        "bounded_generator_path":
            evidence.get(
                "bounded_generator_path"
            ),
        "bounded_generator_sha256":
            evidence.get(
                "bounded_generator_sha256"
            ),
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_search_input":
            False,
        "old_stage04_strategy_mapping_used":
            False,
        "full_cartesian_materialization":
            False,
        "hard_cap_mutation":
            False,
        "population_wide_193_request_generation_authorized":
            False,
        "forecast_conditioned_valuation_authorized":
            False,
        "construction_layer_close_authorized":
            False,
        "execution_fill_advance_authorized":
            False,
        "existing_stage_records_mutated":
            False,
        "existing_stage_statuses_preserved":
            True,
        "source_mutation":
            False,
        "workflow_mutation":
            True,
        "workflow_mutation_mode":
            (
                "STAGED_VALIDATED_ATOMIC_PROMOTION_"
                "WITH_ROLLBACK"
            ),
        "workflow_files_updated":
            len(
                promotion_order
            ),
        "closure_document":
            str(
                closure_live.resolve()
            ),
        "workflow_authority_sha256":
            promoted_hashes,
        "blocker_count":
            0,
        "blockers":
            [],
        "opportunity_context_scheduler_downstream_advance_authorized":
            True,
        "next_gate":
            NEXT_GATE,
    }

    result_path = (
        out_dir
        / "opportunity_context_scheduler_semantic_predecessor_closure_result_v1447.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Opportunity characterization context scheduler "
        "semantic-predecessor closure v1.0.447 ---"
    )
    print(
        "is_ready:                         True"
    )
    print(
        f"decision:                         "
        f"{DECISION}"
    )
    print(
        "opportunity_context_scheduler_binding_status:"
        "COMPLETE_ACCEPTED"
    )
    print(
        "construction_search_rebuild_overall_status:"
        "ACTIVE_UPDATE"
    )
    print(
        "predecessor_binding_mode:         "
        "EXACT_ACCEPTED_V1443_RESULT_PLUS_"
        "SEMANTIC_WORKFLOW_PREDECESSOR"
    )
    print(
        f"resolved_prior_canary_workflow_key:"
        f"{prior_canary_key}"
    )
    print(
        f"resolved_scheduler_result_path:   "
        f"{v1443_path}"
    )
    print(
        f"resolved_scheduler_decision:      "
        f"{v1443.get('decision')}"
    )
    print(
        "v1444_v1446_accepted_result_required:False"
    )
    print(
        "partial_v1444_v1446_promotion_detected:False"
    )
    print(
        f"selected_symbol:                  "
        f"{v1443.get('selected_symbol')}"
    )
    print(
        "opportunity_population_row_count:965"
    )
    print(
        "opportunity_population_symbol_count:193"
    )
    print(
        f"opportunity_horizons:             "
        f"{list(EXPECTED_HORIZONS)}"
    )
    print(
        "opportunity_role:                 "
        "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY"
    )
    print(
        "scheduler_role:                   "
        "DETERMINISTIC_TIEBREAK_ONLY"
    )
    print(
        "opportunity_consumed_by_generator:True"
    )
    print(
        "operator_membership_preserved:    True"
    )
    print(
        "conditioned_operator_coverage_count:16"
    )
    print(
        "baseline_candidate_count:         512"
    )
    print(
        "conditioned_candidate_count:      512"
    )
    print(
        f"candidate_set_removed_count:      "
        f"{evidence.get('candidate_set_removed_count')}"
    )
    print(
        f"candidate_set_added_count:        "
        f"{evidence.get('candidate_set_added_count')}"
    )
    print(
        "conditioned_deterministic_replay: True"
    )
    print(
        "conditioned_duplicate_candidate_key_count:0"
    )
    print(
        "conditioned_equal_strike_diagonal_count:0"
    )
    print(
        "frozen_validation_result_count:   512"
    )
    print(
        "frozen_validation_exception_count:0"
    )
    print(
        "frozen_valid_count:               512"
    )
    print(
        "frozen_invalid_count:             0"
    )
    print(
        "frozen_parity_fraction:           1.000000"
    )
    print(
        "strategy_family_eligibility_authority:False"
    )
    print(
        "historical_expectancy_search_input:False"
    )
    print(
        "old_stage04_strategy_mapping_used:False"
    )
    print(
        "full_cartesian_materialization:   False"
    )
    print(
        "hard_cap_mutation:                False"
    )
    print(
        "population_wide_193_request_generation_authorized:False"
    )
    print(
        "forecast_conditioned_valuation_authorized:False"
    )
    print(
        "construction_layer_close_authorized:False"
    )
    print(
        "execution_fill_advance_authorized:False"
    )
    print(
        "existing_stage_records_mutated:   False"
    )
    print(
        "existing_stage_statuses_preserved:True"
    )
    print(
        "source_mutation:                  False"
    )
    print(
        "workflow_mutation:                True"
    )
    print(
        "workflow_mutation_mode:           "
        "STAGED_VALIDATED_ATOMIC_PROMOTION_WITH_ROLLBACK"
    )
    print(
        f"workflow_files_updated:           "
        f"{len(promotion_order)}"
    )
    print(
        f"closure_document:                 "
        f"{closure_live}"
    )
    print(
        "blocker_count:                     0"
    )
    print(
        "opportunity_context_scheduler_downstream_advance_authorized:True"
    )
    print(
        f"next_gate:                         "
        f"{NEXT_GATE}"
    )
    print(
        f"evidence:                          "
        f"{result_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
