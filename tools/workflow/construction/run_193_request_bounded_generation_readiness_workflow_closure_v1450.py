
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

VERSION = "1.0.450"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_193_request_bounded_generation_readiness_workflow_closure_v1450"
)

V1448_REL = Path(
    "artifacts/current_run/"
    "06_193_request_bounded_generation_readiness_reconciliation_v1448/"
    "193_request_bounded_generation_readiness_reconciliation_result_v1448.json"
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
    "population_193_request_bounded_generation_readiness_closure_v1450"
)
CLOSURE_DOC_NAME = (
    "POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_CLOSURE.md"
)

DECISION = (
    "POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_"
    "DOCUMENTED_COMPLETE_ACCEPTED"
)
STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"
NEXT_GATE = (
    "RUN_POPULATION_WIDE_193_REQUEST_BOUNDED_CONSTRUCTION_GENERATION"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def stage_snapshot(doc: dict[str, Any]) -> Any:
    return copy.deepcopy(doc.get("stages"))


def append_markdown(path: Path, heading: str, body: str) -> None:
    text = path.read_text(encoding="utf-8-sig")
    marker = f"## {heading}"

    if marker in text:
        raise RuntimeError(
            f"workflow document already contains v1450 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"

    path.write_text(
        text,
        encoding="utf-8",
        newline="\n",
    )


def iter_dict_nodes(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from iter_dict_nodes(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from iter_dict_nodes(value)


def record_semantically_matches(
    record: dict[str, Any],
    required_pairs: dict[str, Any],
) -> bool:
    for key, expected in required_pairs.items():
        if record.get(key) != expected:
            return False
    return True


def find_semantic_workflow_record(
    workflow_docs: list[dict[str, Any]],
    required_pairs: dict[str, Any],
) -> bool:
    for doc in workflow_docs:
        for node in iter_dict_nodes(doc):
            if record_semantically_matches(
                node,
                required_pairs,
            ):
                return True
    return False


def normalize_int_key_dict(value: Any) -> dict[int, Any] | None:
    if not isinstance(value, dict):
        return None

    out = {}

    try:
        for key, val in value.items():
            out[int(key)] = val
    except Exception:
        return None

    return out


def flatten_v1448(result: dict[str, Any]) -> dict[str, Any]:
    """Project the accepted v1448 nested evidence contract into the exact
    closure fields used by v1450.

    v1448 intentionally grouped its evidence by semantic domain. v1450
    incorrectly treated the console labels as top-level JSON keys.
    """
    closed = result.get("closed_predecessors") or {}
    requests = result.get("request_population") or {}
    universe = result.get("option_universe") or {}
    forecast = result.get("forecast_population") or {}
    opportunity = result.get("opportunity_population") or {}
    pools = result.get("population_bounded_pool_preflight") or {}
    caps = result.get("generation_caps") or {}
    disk = result.get("disk_readiness") or {}
    core = result.get("core_binding") or {}
    governance = result.get("governance") or {}

    contract_distribution = (
        universe.get("contract_count_distribution") or {}
    )

    return {
        "is_ready":
            result.get("is_ready"),
        "decision":
            result.get("decision"),
        "decision_date":
            result.get("decision_date"),

        "closed_opportunity_scheduler_v1447":
            closed.get("opportunity_scheduler_closure_v1447"),
        "closed_one_request_canary_v1442":
            closed.get("one_request_canary_closure_v1442"),
        "closed_frozen_validator_binding_v1439":
            closed.get("frozen_validator_binding_v1439"),

        "request_count":
            requests.get("request_count"),
        "request_unique_symbol_count":
            requests.get("unique_symbol_count"),

        "universe_contract_count":
            universe.get("row_count"),
        "universe_symbol_count":
            universe.get("symbol_count"),
        "universe_right_counts":
            universe.get("right_counts"),
        "zero_contract_symbol_count":
            universe.get("zero_contract_symbol_count"),
        "one_sided_symbol_count":
            universe.get("one_sided_symbol_count"),
        "invalid_required_contract_field_symbol_count":
            universe.get(
                "invalid_required_contract_field_symbol_count"
            ),
        "contract_count_median":
            contract_distribution.get("median"),

        "forecast_row_count":
            forecast.get("row_count"),
        "forecast_symbol_count":
            forecast.get("symbol_count"),
        "forecast_horizon_counts":
            forecast.get("horizon_counts"),

        "opportunity_row_count":
            opportunity.get("row_count"),
        "opportunity_symbol_count":
            opportunity.get("symbol_count"),
        "opportunity_horizon_counts":
            opportunity.get("horizon_counts"),
        "forecast_opportunity_exact_key_join":
            opportunity.get("exact_forecast_key_join"),
        "opportunity_nonempty_characterization_context_fraction":
            opportunity.get(
                "nonempty_characterization_context_fraction"
            ),

        "bounded_pool_preflight_request_count":
            pools.get("request_count"),
        "bounded_pool_preflight_error_count":
            pools.get("request_error_count"),
        "max_selected_expiry_count":
            pools.get("max_selected_expiry_count"),
        "max_ordered_expiry_pair_count":
            pools.get("max_ordered_expiry_pair_count"),
        "max_bounded_contract_reference_count":
            pools.get("max_bounded_contract_reference_count"),
        "max_strike_pool_size":
            pools.get("max_strike_pool_size"),
        "pool_readiness":
            pools.get("detail_jsonl"),
        "pool_readiness_sha256":
            pools.get("detail_jsonl_sha256"),

        "max_candidates_per_operator_per_request":
            caps.get("max_candidates_per_operator_per_request"),
        "max_candidates_per_request":
            caps.get("max_candidates_per_request"),
        "max_candidates_global":
            caps.get("max_candidates_global"),
        "population_worst_case_candidate_count":
            caps.get("population_worst_case_candidate_count"),
        "global_cap_equals_193_times_request_cap":
            caps.get("global_cap_equals_193_times_request_cap"),

        "free_gib":
            disk.get("free_gib"),
        "post_reserve_free_gib":
            disk.get("post_reserve_free_gib"),
        "conservative_4x_run_artifact_estimate_gib":
            disk.get("conservative_4x_run_artifact_estimate_gib"),
        "post_estimated_run_free_gib":
            disk.get("post_estimated_run_free_gib"),
        "disk_headroom_ready":
            disk.get("disk_headroom_ready"),

        "opportunity_consumed_by_generator":
            core.get("opportunity_consumed_by_generator"),
        "scheduler_role":
            core.get("scheduler_role"),
        "operator_membership_preserved":
            core.get("operator_membership_preserved"),
        "hard_cap_mutation":
            core.get("hard_cap_mutation"),

        "strategy_family_eligibility_authority":
            governance.get("strategy_family_eligibility_authority"),
        "historical_expectancy_search_input":
            governance.get("historical_expectancy_search_input"),
        "old_stage04_strategy_mapping_used":
            governance.get("old_stage04_strategy_mapping_used"),
        "full_cartesian_materialization":
            governance.get("full_cartesian_materialization"),
        "population_candidate_generation_executed":
            governance.get("population_candidate_generation_executed"),
        "forecast_conditioned_valuation_started":
            governance.get("forecast_conditioned_valuation_started"),
        "construction_layer_close_authorized":
            governance.get("construction_layer_close_authorized"),
        "execution_fill_advance_authorized":
            governance.get("execution_fill_advance_authorized"),
        "source_mutation":
            governance.get("source_mutation"),
        "workflow_mutation":
            governance.get("workflow_mutation"),

        "blocker_count":
            result.get("blocker_count"),
        "population_generation_readiness_evidence_accepted":
            result.get(
                "population_generation_readiness_evidence_accepted"
            ),
        "population_wide_193_request_generation_authorized":
            result.get(
                "population_wide_193_request_generation_authorized"
            ),
        "next_gate":
            result.get("next_gate"),
    }


def validate_v1448(result: dict[str, Any]) -> list[str]:
    blockers = []
    flat = flatten_v1448(result)

    expected_exact = {
        "is_ready": True,
        "decision":
            "POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_"
            "RECONCILED_ACCEPTED",
        "decision_date": "2026-08-27",
        "closed_opportunity_scheduler_v1447": True,
        "closed_one_request_canary_v1442": True,
        "closed_frozen_validator_binding_v1439": True,
        "request_count": 193,
        "request_unique_symbol_count": 193,
        "universe_contract_count": 168416,
        "universe_symbol_count": 193,
        "forecast_row_count": 965,
        "forecast_symbol_count": 193,
        "opportunity_row_count": 965,
        "opportunity_symbol_count": 193,
        "forecast_opportunity_exact_key_join": True,
        "zero_contract_symbol_count": 0,
        "one_sided_symbol_count": 0,
        "invalid_required_contract_field_symbol_count": 0,
        "bounded_pool_preflight_request_count": 193,
        "bounded_pool_preflight_error_count": 0,
        "max_selected_expiry_count": 9,
        "max_ordered_expiry_pair_count": 10,
        "max_bounded_contract_reference_count": 432,
        "max_strike_pool_size": 24,
        "max_candidates_per_operator_per_request": 64,
        "max_candidates_per_request": 512,
        "max_candidates_global": 98816,
        "population_worst_case_candidate_count": 98816,
        "global_cap_equals_193_times_request_cap": True,
        "disk_headroom_ready": True,
        "opportunity_consumed_by_generator": True,
        "scheduler_role": "DETERMINISTIC_TIEBREAK_ONLY",
        "operator_membership_preserved": True,
        "hard_cap_mutation": False,
        "strategy_family_eligibility_authority": False,
        "historical_expectancy_search_input": False,
        "old_stage04_strategy_mapping_used": False,
        "full_cartesian_materialization": False,
        "population_candidate_generation_executed": False,
        "forecast_conditioned_valuation_started": False,
        "construction_layer_close_authorized": False,
        "execution_fill_advance_authorized": False,
        "source_mutation": False,
        "workflow_mutation": False,
        "blocker_count": 0,
        "population_generation_readiness_evidence_accepted": True,
        "population_wide_193_request_generation_authorized": False,
        "next_gate":
            "DOCUMENT_193_REQUEST_BOUNDED_GENERATION_READINESS_"
            "COMPLETE_ACCEPTED",
    }

    for key, expected in expected_exact.items():
        actual = flat.get(key)

        if actual != expected:
            blockers.append(
                f"v1448_{key}_mismatch:{actual}!={expected}"
            )

    if flat.get("universe_right_counts") != {
        "call": 84208,
        "put": 84208,
    }:
        blockers.append(
            "v1448_universe_right_counts_mismatch:"
            f"{flat.get('universe_right_counts')}"
        )

    horizon_counts = {
        5: 193,
        10: 193,
        20: 193,
        40: 193,
        60: 193,
    }

    if normalize_int_key_dict(
        flat.get("forecast_horizon_counts")
    ) != horizon_counts:
        blockers.append(
            "v1448_forecast_horizon_counts_mismatch:"
            f"{flat.get('forecast_horizon_counts')}"
        )

    if normalize_int_key_dict(
        flat.get("opportunity_horizon_counts")
    ) != horizon_counts:
        blockers.append(
            "v1448_opportunity_horizon_counts_mismatch:"
            f"{flat.get('opportunity_horizon_counts')}"
        )

    context_fraction = flat.get(
        "opportunity_nonempty_characterization_context_fraction"
    )

    try:
        context_fraction = float(context_fraction)
    except Exception:
        context_fraction = None

    if context_fraction != 1.0:
        blockers.append(
            "v1448_opportunity_context_fraction_not_1:"
            f"{context_fraction}"
        )

    contract_median = flat.get(
        "contract_count_median"
    )

    try:
        contract_median = float(contract_median)
    except Exception:
        contract_median = None

    if contract_median != 312.0:
        blockers.append(
            f"v1448_contract_count_median:{contract_median}!=312"
        )

    # Preserve exact physical evidence binding for the pool-preflight file.
    pool_path = flat.get("pool_readiness")
    pool_sha = flat.get("pool_readiness_sha256")

    if not pool_path:
        blockers.append(
            "v1448_pool_readiness_path_missing"
        )
    else:
        path = Path(str(pool_path))

        if not path.is_file():
            blockers.append(
                f"v1448_pool_readiness_path_not_found:{path}"
            )
        elif pool_sha != sha256_file(path):
            blockers.append(
                "v1448_pool_readiness_sha256_mismatch:"
                f"{pool_sha}!={sha256_file(path)}"
            )

    return blockers


def make_record(
    repo: Path,
    v1448: dict[str, Any],
) -> dict[str, Any]:
    flat = flatten_v1448(v1448)

    return {
        "runtime_version":
            VERSION,
        "decision":
            DECISION,
        "status":
            STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "decision_date":
            "2026-08-27",
        "population_binding": {
            "request_count":
                193,
            "request_unique_symbol_count":
                193,
            "forecast_row_count":
                965,
            "forecast_symbol_count":
                193,
            "opportunity_row_count":
                965,
            "opportunity_symbol_count":
                193,
            "forecast_opportunity_exact_key_join":
                True,
            "opportunity_nonempty_characterization_context_fraction":
                1.0,
            "universe_contract_count":
                168416,
            "universe_symbol_count":
                193,
            "universe_right_counts": {
                "call": 84208,
                "put": 84208,
            },
            "contract_count_median":
                312,
            "zero_contract_symbol_count":
                0,
            "one_sided_symbol_count":
                0,
            "invalid_required_contract_field_symbol_count":
                0,
        },
        "bounded_pool_readiness": {
            "preflight_request_count":
                193,
            "preflight_error_count":
                0,
            "max_selected_expiry_count":
                9,
            "max_ordered_expiry_pair_count":
                10,
            "max_bounded_contract_reference_count":
                432,
            "max_strike_pool_size":
                24,
            "detail_jsonl":
                flat.get("pool_readiness"),
            "detail_jsonl_sha256":
                flat.get("pool_readiness_sha256"),
        },
        "hard_limits": {
            "max_candidates_per_operator_per_request":
                64,
            "max_candidates_per_request":
                512,
            "max_candidates_global":
                98816,
            "population_worst_case_candidate_count":
                98816,
            "global_cap_equals_193_times_request_cap":
                True,
        },
        "opportunity_scheduler": {
            "consumed_by_generator":
                True,
            "role":
                "DETERMINISTIC_TIEBREAK_ONLY",
            "operator_membership_preserved":
                True,
            "hard_cap_mutation":
                False,
        },
        "disk_governance": {
            "free_gib":
                flat.get("free_gib"),
            "post_reserve_free_gib":
                flat.get("post_reserve_free_gib"),
            "conservative_4x_run_artifact_estimate_gib":
                flat.get(
                    "conservative_4x_run_artifact_estimate_gib"
                ),
            "post_estimated_run_free_gib":
                flat.get("post_estimated_run_free_gib"),
            "disk_headroom_ready":
                flat.get("disk_headroom_ready"),
        },
        "governance": {
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_search_input":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "full_cartesian_materialization":
                False,
            "population_candidate_generation_executed":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "construction_layer_close_authorized":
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
        "evidence": {
            "v1448_population_readiness": {
                "path":
                    str(
                        (repo / V1448_REL).resolve()
                    ),
                "sha256":
                    sha256_file(
                        repo / V1448_REL
                    ),
            },
            "pool_readiness": {
                "path":
                    flat.get("pool_readiness"),
                "sha256":
                    flat.get("pool_readiness_sha256"),
            },
        },
        "advance_control": {
            "population_generation_readiness_status":
                "COMPLETE_ACCEPTED",
            "population_wide_193_request_generation_authorized":
                True,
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


def closure_markdown(record: dict[str, Any]) -> str:
    return f"""# Population 193-Request Bounded Generation Readiness Closure

Status: **COMPLETE_ACCEPTED**

Decision: `{DECISION}`

Overall Construction/Search rebuild remains **ACTIVE_UPDATE**.

## Population authority

The accepted current-date population is fully bound at `2026-08-27`:

- **193** Construction requests / **193** unique symbols.
- **168,416** option contracts across **193** symbols.
- **84,208** calls and **84,208** puts.
- **965** Forecast rows: 193 rows at each 5/10/20/40/60-day horizon.
- **965** Opportunity rows with the same exact keys.
- Forecast → Opportunity exact key join is complete.
- Opportunity characterization context is nonempty for 100% of rows.

## Bounded-pool preflight

All **193** requests built bounded search pools successfully with zero errors.

Observed population maxima remain inside the prespecified hard policy:

- selected expiries/request: **9** ≤ 10.
- ordered expiry pairs/request: **10** ≤ 10.
- bounded contract references/request: **432** ≤ 480.
- strike pool/right/expiry: **24** ≤ 24.

## Candidate hard limits

- **64** candidates/operator/request.
- **512** candidates/request.
- **98,816** candidates globally.
- The global cap equals 193 × 512 exactly.

The population-wide run therefore remains bounded even if every request reaches its request ceiling.

## Opportunity scheduler

Opportunity is now consumed by the generator only as:

`DETERMINISTIC_TIEBREAK_ONLY`

It does not alter operator membership and does not mutate hard caps. Forecast remains the quantitative search authority.

## Authority exclusions

Strategy Family Eligibility remains disabled. Old Stage04 strategy mappings remain unused. Historical expectancy remains excluded from live search scheduling. Full Cartesian materialization remains forbidden.

## Disk governance

The v1448 readiness evidence reports sufficient disk headroom even under the conservative 4× artifact estimate.

## Stage preservation

All existing granular `04a...04k` records and statuses remain unchanged. This closure adds a workflow-level rebuild checkpoint only.

## Authorized next action

Population-wide bounded generation for exactly the accepted **193** current-date requests is now authorized.

Still not authorized:

- Forecast-conditioned economic valuation.
- Construction layer closure.
- Execution/Fill advance.

## Next gate

`{NEXT_GATE}`
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow = repo / WORKFLOW_REL
    v1448_path = repo / V1448_REL

    if not v1448_path.is_file():
        raise RuntimeError(
            f"v1448 readiness evidence missing: {v1448_path}"
        )

    workflow_paths = {
        name: workflow / name
        for name in REQUIRED_WORKFLOW_FILES
    }

    for name, path in workflow_paths.items():
        if not path.is_file():
            raise RuntimeError(
                f"workflow/current authority missing: {name}: {path}"
            )

    v1448 = read_json(
        v1448_path
    )

    blockers = validate_v1448(
        v1448
    )

    workflow_json_docs = []

    for name in (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        "CURRENT_WORKFLOW.lock.json",
    ):
        obj = read_json(
            workflow_paths[name]
        )

        if isinstance(obj, dict):
            workflow_json_docs.append(
                obj
            )

    # Semantic predecessor checks intentionally avoid brittle exact workflow
    # record-key names. v1442 already established this pattern.
    if not find_semantic_workflow_record(
        workflow_json_docs,
        {
            "one_request_current_date_canary_status":
                "COMPLETE_ACCEPTED",
        },
    ) and not find_semantic_workflow_record(
        workflow_json_docs,
        {
            "decision":
                "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_"
                "DOCUMENTED_COMPLETE_ACCEPTED",
        },
    ):
        blockers.append(
            "live_workflow_missing_closed_one_request_canary"
        )

    if not find_semantic_workflow_record(
        workflow_json_docs,
        {
            "frozen_v1546_validator_binding":
                True,
            "validator_binding_status":
                "COMPLETE_ACCEPTED",
        },
    ):
        blockers.append(
            "live_workflow_missing_closed_frozen_validator_binding"
        )

    if not find_semantic_workflow_record(
        workflow_json_docs,
        {
            "opportunity_consumed_by_generator":
                True,
            "scheduler_role":
                "DETERMINISTIC_TIEBREAK_ONLY",
        },
    ) and not find_semantic_workflow_record(
        workflow_json_docs,
        {
            "consumed_by_generator":
                True,
            "role":
                "DETERMINISTIC_TIEBREAK_ONLY",
        },
    ):
        blockers.append(
            "live_workflow_missing_closed_opportunity_scheduler_binding"
        )

    if blockers:
        raise RuntimeError(
            "v1450 workflow-closure preflight blocked: "
            + "; ".join(blockers)
        )

    live_status = read_json(
        workflow_paths[
            "signalforge_current_stage_status.json"
        ]
    )

    if not isinstance(live_status, dict):
        raise RuntimeError(
            "live stage-status root is not an object"
        )

    if RECORD_KEY in live_status:
        raise RuntimeError(
            "v1450 readiness closure already present in live stage-status"
        )

    original_stages = stage_snapshot(
        live_status
    )

    closure_live = (
        workflow
        / CLOSURE_DOC_NAME
    )

    if closure_live.exists():
        raise RuntimeError(
            f"v1450 closure document already exists: {closure_live}"
        )

    for name in (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        "CURRENT_WORKFLOW.lock.json",
    ):
        text = workflow_paths[name].read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )

        if RECORD_KEY in text:
            raise RuntimeError(
                f"partial v1450 marker already present in {name}"
            )

    record = make_record(
        repo,
        v1448,
    )

    out_dir = repo / OUT_REL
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
        / "workflow_current_pre_v1450_backup"
    )

    if staging.exists():
        shutil.rmtree(staging)

    if backup.exists():
        shutil.rmtree(backup)

    staging.mkdir(
        parents=True
    )
    backup.mkdir(
        parents=True
    )

    for name, source in workflow_paths.items():
        shutil.copy2(
            source,
            backup / name,
        )
        shutil.copy2(
            source,
            staging / name,
        )

    append_markdown(
        staging / "README.md",
        "193-request bounded generation readiness closure — v1.0.450",
        (
            f"`{DECISION}`\n\n"
            "All 193 accepted current-date Construction requests are fully "
            "reconciled against the 168,416-contract option universe, five-horizon "
            "Forecast, Opportunity characterization context, bounded pool limits, "
            "and disk governance. Opportunity remains a deterministic tiebreak "
            "only and preserves operator membership and hard caps.\n\n"
            "The population-wide bounded generation run is now authorized. "
            "Forecast-conditioned valuation and Execution/Fill remain unauthorized.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1450 — 193-request bounded generation readiness COMPLETE_ACCEPTED",
        (
            "- Accept the v1448 population readiness reconciliation for all 193 "
            "current-date Construction requests.\n"
            "- Bind the full 168,416-contract / 193-symbol universe and exact "
            "965-row Forecast + 965-row Opportunity populations.\n"
            "- Accept zero bounded-pool preflight errors across all 193 requests.\n"
            "- Preserve the hard ceilings: 64/operator/request, 512/request, "
            "98,816 globally.\n"
            "- Preserve Opportunity as `DETERMINISTIC_TIEBREAK_ONLY`; it does not "
            "change operator membership or hard caps.\n"
            "- Keep Strategy Family Eligibility, historical expectancy search "
            "input, old Stage04 mappings, and full Cartesian generation disabled.\n"
            "- Preserve all granular 04-stage records/statuses unchanged.\n"
            "- Authorize the population-wide 193-request bounded generation next; "
            "do not authorize valuation or Execution/Fill."
        ),
    )

    (staging / CLOSURE_DOC_NAME).write_text(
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
            workflow_paths[name]
        )

        if not isinstance(obj, dict):
            raise RuntimeError(
                f"workflow JSON root is not object: {name}"
            )

        prior_stages = copy.deepcopy(
            obj.get("stages")
        )

        if RECORD_KEY in obj:
            raise RuntimeError(
                f"v1450 record already present in {name}"
            )

        obj[RECORD_KEY] = copy.deepcopy(
            record
        )

        if obj.get("stages") != prior_stages:
            raise RuntimeError(
                f"stages mutated while staging v1450: {name}"
            )

        write_json(
            staging / name,
            obj,
        )

    lock_obj = read_json(
        workflow_paths[
            "CURRENT_WORKFLOW.lock.json"
        ]
    )

    if not isinstance(lock_obj, dict):
        raise RuntimeError(
            "CURRENT_WORKFLOW.lock.json root is not object"
        )

    if RECORD_KEY in lock_obj:
        raise RuntimeError(
            "v1450 record already present in workflow lock"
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
        authority_hashes[name] = sha256_file(
            staging / name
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

    lock_obj[RECORD_KEY] = lock_record

    write_json(
        staging
        / "CURRENT_WORKFLOW.lock.json",
        lock_obj,
    )

    staged_status = read_json(
        staging
        / "signalforge_current_stage_status.json"
    )

    staged_record = staged_status.get(
        RECORD_KEY
    )

    if not isinstance(staged_record, dict):
        raise RuntimeError(
            "staged v1450 readiness record missing"
        )

    if staged_record.get(
        "status"
    ) != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1450 status is not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged v1450 rebuild status is not ACTIVE_UPDATE"
        )

    if staged_record.get(
        "advance_control", {}
    ).get(
        "population_wide_193_request_generation_authorized"
    ) is not True:
        raise RuntimeError(
            "staged v1450 does not authorize 193-request generation"
        )

    if staged_record.get(
        "advance_control", {}
    ).get(
        "forecast_conditioned_valuation_authorized"
    ) is not False:
        raise RuntimeError(
            "staged v1450 unexpectedly authorizes valuation"
        )

    if stage_snapshot(
        staged_status
    ) != original_stages:
        raise RuntimeError(
            "staged v1450 changed live stages[]"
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
        for name in promotion_order:
            src = staging / name
            dst = workflow / name
            tmp = workflow / (
                name + ".v1450.tmp"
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
        for name in REQUIRED_WORKFLOW_FILES:
            source = backup / name

            if source.is_file():
                tmp = workflow / (
                    name + ".v1450.rollback.tmp"
                )
                shutil.copy2(
                    source,
                    tmp,
                )
                os.replace(
                    tmp,
                    workflow / name,
                )

        if closure_live.exists():
            closure_live.unlink()

        raise

    promoted_hashes = {}

    for name in promotion_order:
        live = workflow / name
        staged = staging / name

        if not live.is_file():
            raise RuntimeError(
                f"promoted workflow file missing: {live}"
            )

        live_hash = sha256_file(
            live
        )
        staged_hash = sha256_file(
            staged
        )

        if live_hash != staged_hash:
            raise RuntimeError(
                f"promoted workflow hash mismatch: {name}"
            )

        promoted_hashes[name] = live_hash

    final_status = read_json(
        workflow
        / "signalforge_current_stage_status.json"
    )

    if stage_snapshot(
        final_status
    ) != original_stages:
        raise RuntimeError(
            "live v1450 promotion changed stages[]"
        )

    result = {
        "artifact_type":
            "signalforge_193_request_bounded_generation_readiness_workflow_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "population_193_request_generation_readiness_status":
            "COMPLETE_ACCEPTED",
        "construction_search_rebuild_overall_status":
            "ACTIVE_UPDATE",
        "request_count":
            193,
        "request_unique_symbol_count":
            193,
        "universe_contract_count":
            168416,
        "universe_symbol_count":
            193,
        "forecast_row_count":
            965,
        "forecast_symbol_count":
            193,
        "opportunity_row_count":
            965,
        "opportunity_symbol_count":
            193,
        "forecast_opportunity_exact_key_join":
            True,
        "bounded_pool_preflight_request_count":
            193,
        "bounded_pool_preflight_error_count":
            0,
        "max_selected_expiry_count":
            9,
        "max_ordered_expiry_pair_count":
            10,
        "max_bounded_contract_reference_count":
            432,
        "max_strike_pool_size":
            24,
        "max_candidates_per_operator_per_request":
            64,
        "max_candidates_per_request":
            512,
        "max_candidates_global":
            98816,
        "population_worst_case_candidate_count":
            98816,
        "opportunity_consumed_by_generator":
            True,
        "scheduler_role":
            "DETERMINISTIC_TIEBREAK_ONLY",
        "operator_membership_preserved":
            True,
        "hard_cap_mutation":
            False,
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_search_input":
            False,
        "old_stage04_strategy_mapping_used":
            False,
        "full_cartesian_materialization":
            False,
        "population_candidate_generation_executed":
            False,
        "population_wide_193_request_generation_authorized":
            True,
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
            "STAGED_VALIDATED_ATOMIC_PROMOTION_WITH_ROLLBACK",
        "workflow_files_updated":
            len(promotion_order),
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
        "next_gate":
            NEXT_GATE,
    }

    result_path = (
        out_dir
        / "193_request_bounded_generation_readiness_workflow_closure_result_v1450.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- 193-request bounded generation readiness workflow closure "
        "v1.0.450 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        "population_193_request_generation_readiness_status:"
        "COMPLETE_ACCEPTED"
    )
    print(
        "construction_search_rebuild_overall_status:"
        "ACTIVE_UPDATE"
    )
    print("request_count:                    193")
    print("request_unique_symbol_count:      193")
    print("universe_contract_count:          168416")
    print("universe_symbol_count:            193")
    print("forecast_row_count:               965")
    print("forecast_symbol_count:            193")
    print("opportunity_row_count:            965")
    print("opportunity_symbol_count:         193")
    print("forecast_opportunity_exact_key_join:True")
    print("bounded_pool_preflight_request_count:193")
    print("bounded_pool_preflight_error_count:0")
    print("max_selected_expiry_count:        9")
    print("max_ordered_expiry_pair_count:    10")
    print("max_bounded_contract_reference_count:432")
    print("max_strike_pool_size:             24")
    print("max_candidates_per_operator_per_request:64")
    print("max_candidates_per_request:       512")
    print("max_candidates_global:            98816")
    print("population_worst_case_candidate_count:98816")
    print("opportunity_consumed_by_generator:True")
    print("scheduler_role:                   DETERMINISTIC_TIEBREAK_ONLY")
    print("operator_membership_preserved:    True")
    print("hard_cap_mutation:                False")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_search_input:False")
    print("old_stage04_strategy_mapping_used:False")
    print("full_cartesian_materialization:   False")
    print("population_candidate_generation_executed:False")
    print("population_wide_193_request_generation_authorized:True")
    print("forecast_conditioned_valuation_authorized:False")
    print("construction_layer_close_authorized:False")
    print("execution_fill_advance_authorized:False")
    print("existing_stage_records_mutated:   False")
    print("existing_stage_statuses_preserved:True")
    print("source_mutation:                  False")
    print("workflow_mutation:                True")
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
    print("blocker_count:                     0")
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
    raise SystemExit(main())
