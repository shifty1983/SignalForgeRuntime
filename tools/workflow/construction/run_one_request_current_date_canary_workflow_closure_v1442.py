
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

VERSION = "1.0.442"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_canary_workflow_closure_v1442"
)

V1440_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_bounded_construction_canary_result_v1440.json"
)

CANDIDATES_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_candidates_v1440.jsonl"
)

VALIDATION_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_frozen_validation_v1440.jsonl"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

RECORD_KEY = "one_request_current_date_bounded_construction_canary_closure_v1442"
CLOSURE_DOC_NAME = "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_CLOSURE.md"

DECISION = (
    "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_"
    "DOCUMENTED_COMPLETE_ACCEPTED"
)
STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"

# Opportunity context is still not consumed by the bounded generator. Do not
# authorize the 193-request run yet. The next sublayer must close that exact
# integration gap before population-wide generation.
NEXT_GATE = (
    "BIND_OPPORTUNITY_CHARACTERIZATION_CONTEXT_INTO_BOUNDED_SEARCH_SCHEDULING"
)

EXPECTED_PRIOR_DECISION = (
    "DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_"
    "RECONCILED_DOCUMENTED_COMPLETE_ACCEPTED"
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


def append_markdown(path: Path, heading: str, body: str) -> None:
    text = path.read_text(encoding="utf-8-sig")
    marker = f"## {heading}"

    if marker in text:
        raise RuntimeError(
            f"workflow documentation already contains v1442 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def stage_snapshot(doc: dict[str, Any]) -> Any:
    return copy.deepcopy(doc.get("stages"))


def semantic_prior_matches(stage_status: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Find the accepted v1439 semantic predecessor without assuming its key.

    v1439 was an evidence/workflow reconciliation checkpoint and may be stored
    under a rebuild-checkpoint key that differs from the package/result version
    string. Bind by the accepted semantics, not a guessed key name.
    """
    matches = []

    for key, value in stage_status.items():
        if not isinstance(value, dict):
            continue

        if value.get("decision") != EXPECTED_PRIOR_DECISION:
            continue

        if value.get("status") != "COMPLETE_ACCEPTED":
            continue

        if value.get(
            "construction_search_rebuild_overall_status"
        ) != "ACTIVE_UPDATE":
            continue

        advance = value.get("advance_control") or {}

        # Accept either the structured workflow record fields or equivalent
        # top-level fields if an earlier closure writer flattened them.
        frozen_binding = (
            advance.get("frozen_v1546_validator_binding")
            if "frozen_v1546_validator_binding" in advance
            else value.get("frozen_v1546_validator_binding")
        )
        binding_status = (
            advance.get("validator_binding_status")
            if "validator_binding_status" in advance
            else value.get("validator_binding_status")
        )
        canary_authorized = (
            advance.get("one_request_current_date_canary_authorized")
            if "one_request_current_date_canary_authorized" in advance
            else value.get("one_request_current_date_canary_authorized")
        )
        all_193_authorized = (
            advance.get("live_193_request_generation_authorized")
            if "live_193_request_generation_authorized" in advance
            else value.get("live_193_request_generation_authorized")
        )

        if frozen_binding is not True:
            continue

        if binding_status != "COMPLETE_ACCEPTED":
            continue

        if canary_authorized is not True:
            continue

        if all_193_authorized is not False:
            continue

        matches.append((key, value))

    return matches


def validate_v1440(result: dict[str, Any]) -> list[str]:
    blockers = []

    expected = {
        "is_ready": True,
        "decision":
            "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_ACCEPTED",
        "decision_date": "2026-08-27",
        "blocker_count": 0,
    }

    for key, expected_value in expected.items():
        if result.get(key) != expected_value:
            blockers.append(
                f"v1440_{key}_mismatch:"
                f"{result.get(key)}!={expected_value}"
            )

    request = result.get("request_population") or {}
    selection = request.get("selection") or {}
    universe = result.get("option_universe") or {}
    forecast = result.get("forecast_binding") or {}
    pool = result.get("bounded_pool") or {}
    generation = result.get("candidate_generation") or {}
    frozen = result.get("frozen_validation") or {}
    governance = result.get("governance") or {}

    exact_checks = {
        "accepted_request_count":
            (request.get("accepted_request_count"), 193),
        "canary_request_count":
            (request.get("canary_request_count"), 1),
        "selection_policy":
            (
                selection.get("policy"),
                "CLOSEST_TO_MEDIAN_FULL_V1120_CONTRACT_COUNT_THEN_SYMBOL",
            ),
        "median_contract_count":
            (selection.get("median_contract_count"), 312),
        "selected_symbol":
            (selection.get("selected_symbol"), "MCHI"),
        "selected_contract_count":
            (selection.get("selected_contract_count"), 312),
        "selected_expiration_count":
            (selection.get("selected_expiration_count"), 5),
        "universe_row_count":
            (universe.get("row_count"), 168416),
        "universe_symbol_count":
            (universe.get("symbol_count"), 193),
        "forecast_row_count":
            (forecast.get("forecast_row_count"), 5),
        "selected_expiry_count":
            (pool.get("selected_expiry_count"), 3),
        "ordered_expiry_pair_count":
            (pool.get("ordered_expiry_pair_count"), 1),
        "bounded_contract_reference_count":
            (pool.get("bounded_contract_reference_count"), 144),
        "max_strike_pool_size":
            (pool.get("max_strike_pool_size"), 24),
        "candidate_count":
            (generation.get("candidate_count"), 512),
        "operator_coverage_count":
            (generation.get("operator_coverage_count"), 16),
        "max_operator_candidate_count":
            (generation.get("max_operator_candidate_count"), 34),
        "duplicate_candidate_key_count":
            (generation.get("duplicate_candidate_key_count"), 0),
        "equal_strike_diagonal_count":
            (generation.get("equal_strike_diagonal_count"), 0),
        "deterministic_replay":
            (generation.get("deterministic_replay"), True),
        "validation_result_count":
            (frozen.get("validation_result_count"), 512),
        "validation_exception_count":
            (frozen.get("validation_exception_count"), 0),
        "valid_count":
            (frozen.get("valid_count"), 512),
        "invalid_count":
            (frozen.get("invalid_count"), 0),
        "frozen_input_validator_invoked_count":
            (frozen.get("frozen_input_validator_invoked_count"), 512),
        "frozen_family_generator_invoked_count":
            (frozen.get("frozen_family_generator_invoked_count"), 512),
        "strategy_family_eligibility_authority":
            (governance.get("strategy_family_eligibility_authority"), False),
        "historical_expectancy_search_input":
            (governance.get("historical_expectancy_search_input"), False),
        "old_stage04_strategy_mapping_used":
            (governance.get("old_stage04_strategy_mapping_used"), False),
        "full_cartesian_materialization":
            (governance.get("full_cartesian_materialization"), False),
        "live_current_universe_used":
            (governance.get("live_current_universe_used"), True),
        "live_distinct_request_count_generated":
            (governance.get("live_distinct_request_count_generated"), 1),
        "live_193_request_generation":
            (governance.get("live_193_request_generation"), False),
        "opportunity_consumed_by_generator":
            (governance.get("opportunity_consumed_by_generator"), False),
        "opportunity_adapter_pending":
            (governance.get("opportunity_adapter_pending"), True),
        "final_economic_ranking":
            (governance.get("final_economic_ranking"), False),
        "forecast_conditioned_valuation_started":
            (governance.get("forecast_conditioned_valuation_started"), False),
        "execution_fill_advance":
            (governance.get("execution_fill_advance"), False),
        "source_mutation":
            (governance.get("source_mutation"), False),
        "workflow_mutation":
            (governance.get("workflow_mutation"), False),
    }

    for label, (actual, expected_value) in exact_checks.items():
        if actual != expected_value:
            blockers.append(
                f"v1440_{label}_mismatch:{actual}!={expected_value}"
            )

    if tuple(forecast.get("horizons") or ()) != (5, 10, 20, 40, 60):
        blockers.append(
            f"v1440_forecast_horizons_mismatch:{forecast.get('horizons')}"
        )

    if tuple(pool.get("selected_expiry_dtes") or ()) != (22, 50, 85):
        blockers.append(
            f"v1440_selected_expiry_dtes_mismatch:"
            f"{pool.get('selected_expiry_dtes')}"
        )

    right_counts = universe.get("selected_symbol_right_counts") or {}
    if right_counts != {"call": 156, "put": 156}:
        blockers.append(
            f"v1440_selected_symbol_right_counts_mismatch:{right_counts}"
        )

    operator_counts = generation.get("operator_candidate_counts") or {}

    if len(operator_counts) != 16:
        blockers.append(
            f"v1440_operator_count_map_size:{len(operator_counts)}!=16"
        )

    if sum(operator_counts.values()) != 512:
        blockers.append(
            f"v1440_operator_count_sum:{sum(operator_counts.values())}!=512"
        )

    if any(count > 64 for count in operator_counts.values()):
        blockers.append(
            "v1440_operator_cap_exceeded"
        )

    parity_fraction = frozen.get("parity_fraction")
    if parity_fraction != 1.0:
        blockers.append(
            f"v1440_frozen_parity_fraction:{parity_fraction}!=1.0"
        )

    return blockers


def make_record(
    repo: Path,
    v1440: dict[str, Any],
    prior_key: str,
) -> dict[str, Any]:
    request = v1440["request_population"]
    selection = request["selection"]
    universe = v1440["option_universe"]
    forecast = v1440["forecast_binding"]
    pool = v1440["bounded_pool"]
    generation = v1440["candidate_generation"]
    frozen = v1440["frozen_validation"]

    return {
        "runtime_version": VERSION,
        "decision": DECISION,
        "status": STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "decision_date": "2026-08-27",
        "predecessor_binding": {
            "mode":
                "SEMANTIC_DECISION_STATUS_AND_BINDING_FIELDS",
            "resolved_live_workflow_key":
                prior_key,
            "required_decision":
                EXPECTED_PRIOR_DECISION,
            "required_status":
                "COMPLETE_ACCEPTED",
            "frozen_v1546_validator_binding":
                True,
        },
        "canary_request": {
            "distinct_request_count":
                1,
            "selection_policy":
                selection["policy"],
            "median_contract_count":
                selection["median_contract_count"],
            "symbol":
                selection["selected_symbol"],
            "contract_count":
                selection["selected_contract_count"],
            "expiration_count":
                selection["selected_expiration_count"],
            "right_counts":
                selection["selected_right_counts"],
            "request_id":
                request.get("selected_request_id"),
        },
        "live_input_binding": {
            "request_population_count":
                request["accepted_request_count"],
            "full_v1120_contract_count":
                universe["row_count"],
            "full_v1120_symbol_count":
                universe["symbol_count"],
            "option_universe_path":
                universe["path"],
            "option_universe_sha256":
                universe["sha256"],
            "forecast_source_path":
                forecast["source_path"],
            "forecast_source_sha256":
                forecast["source_sha256"],
            "forecast_horizons":
                forecast["horizons"],
        },
        "bounded_search": {
            "selected_expiry_dtes":
                pool["selected_expiry_dtes"],
            "selected_expiry_count":
                pool["selected_expiry_count"],
            "ordered_expiry_pair_count":
                pool["ordered_expiry_pair_count"],
            "bounded_contract_reference_count":
                pool["bounded_contract_reference_count"],
            "max_strike_pool_size":
                pool["max_strike_pool_size"],
            "candidate_count":
                generation["candidate_count"],
            "operator_coverage_count":
                generation["operator_coverage_count"],
            "operator_candidate_counts":
                generation["operator_candidate_counts"],
            "max_operator_candidate_count":
                generation["max_operator_candidate_count"],
            "duplicate_candidate_key_count":
                generation["duplicate_candidate_key_count"],
            "equal_strike_diagonal_count":
                generation["equal_strike_diagonal_count"],
            "deterministic_replay":
                generation["deterministic_replay"],
        },
        "frozen_validation": {
            "status":
                "COMPLETE_ACCEPTED",
            "validation_result_count":
                frozen["validation_result_count"],
            "validation_exception_count":
                frozen["validation_exception_count"],
            "valid_count":
                frozen["valid_count"],
            "invalid_count":
                frozen["invalid_count"],
            "parity_fraction":
                frozen["parity_fraction"],
            "frozen_input_validator_invoked_count":
                frozen["frozen_input_validator_invoked_count"],
            "frozen_family_generator_invoked_count":
                frozen["frozen_family_generator_invoked_count"],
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
            "live_current_universe_used":
                True,
            "live_distinct_request_count_generated":
                1,
            "live_193_request_generation":
                False,
            "opportunity_consumed_by_generator":
                False,
            "opportunity_adapter_pending":
                True,
            "final_economic_ranking":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "execution_fill_advance":
                False,
        },
        "evidence": {
            "v1440_result": {
                "path":
                    str((repo / V1440_RESULT_REL).resolve()),
                "sha256":
                    sha256_file(repo / V1440_RESULT_REL),
            },
            "candidate_jsonl": {
                "path":
                    str((repo / CANDIDATES_REL).resolve()),
                "sha256":
                    sha256_file(repo / CANDIDATES_REL),
            },
            "frozen_validation_jsonl": {
                "path":
                    str((repo / VALIDATION_REL).resolve()),
                "sha256":
                    sha256_file(repo / VALIDATION_REL),
            },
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
            "one_request_current_date_canary_status":
                "COMPLETE_ACCEPTED",
            "opportunity_context_binding_required_before_193_request_run":
                True,
            "live_193_request_generation_authorized":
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


def closure_markdown(record: dict[str, Any]) -> str:
    canary = record["canary_request"]
    bounded = record["bounded_search"]
    frozen = record["frozen_validation"]

    return f"""# One-Request Current-Date Bounded Construction Canary Closure

Status: **{STATUS}**

Decision: `{DECISION}`

Overall Construction/Search remains **{REBUILD_STATUS}**.

## Semantic predecessor binding

The prior diagonal/frozen-validator checkpoint was located by accepted semantics rather than a hard-coded workflow key.

Resolved live workflow key:

`{record['predecessor_binding']['resolved_live_workflow_key']}`

Required predecessor decision:

`{EXPECTED_PRIOR_DECISION}`

This fixes the v1441 documentation failure without reopening or rerunning the accepted v1439 reconciliation.

## Canary selection

Selection policy:

`{canary['selection_policy']}`

Selected request:

- symbol: **{canary['symbol']}**
- decision date: **2026-08-27**
- contracts: **{canary['contract_count']}**
- expirations: **{canary['expiration_count']}**
- rights: **{canary['right_counts']}**

The population median was **{canary['median_contract_count']}** contracts, so MCHI was selected mechanically rather than cherry-picked.

## Live bounded generation acceptance

- candidate count: **{bounded['candidate_count']}**
- operator coverage: **{bounded['operator_coverage_count']} / 16**
- max candidates from one operator: **{bounded['max_operator_candidate_count']}**
- duplicate candidate keys: **{bounded['duplicate_candidate_key_count']}**
- equal-strike diagonals: **{bounded['equal_strike_diagonal_count']}**
- deterministic replay: **{bounded['deterministic_replay']}**
- selected expiry DTEs: **{bounded['selected_expiry_dtes']}**
- bounded contract references: **{bounded['bounded_contract_reference_count']}**
- max strike-pool size: **{bounded['max_strike_pool_size']}**

## Frozen v1.5.46 validation

- validation results: **{frozen['validation_result_count']}**
- valid: **{frozen['valid_count']}**
- invalid: **{frozen['invalid_count']}**
- validation exceptions: **{frozen['validation_exception_count']}**
- parity: **{frozen['parity_fraction']:.6f}**
- frozen `_validated()` invocations: **{frozen['frozen_input_validator_invoked_count']}**
- frozen `iter_family_candidates()` invocations: **{frozen['frozen_family_generator_invoked_count']}**

The one live request therefore has complete bounded-generator/frozen-grammar parity.

## Remaining integration boundary

Opportunity remains CHARACTERIZATION_CONTEXT and is present upstream, but the prospective bounded generator does not yet consume that context. This canary intentionally proved the quantitative Forecast + option-universe + topology + hard-cap + frozen-grammar path first.

The 193-request population run remains unauthorized until Opportunity characterization is explicitly bound into bounded-search scheduling/tie-breaking without becoming an eligibility gate.

Historical expectancy remains excluded from live search scheduling and primary ranking.

## Stage governance

All existing granular `04a...04k` stage records and statuses are preserved exactly.

No source code is modified by this closure.

## Next gate

`{NEXT_GATE}`
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow = repo / WORKFLOW_REL

    v1440_path = repo / V1440_RESULT_REL
    candidates_path = repo / CANDIDATES_REL
    validation_path = repo / VALIDATION_REL

    for label, path in (
        ("v1440 canary result", v1440_path),
        ("v1440 candidates", candidates_path),
        ("v1440 frozen validation", validation_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    if not workflow.is_dir():
        raise RuntimeError(
            f"workflow/current missing: {workflow}"
        )

    workflow_paths = {
        name: workflow / name
        for name in REQUIRED_WORKFLOW_FILES
    }

    for name, path in workflow_paths.items():
        if not path.is_file():
            raise RuntimeError(
                f"workflow authority missing: {name}: {path}"
            )

    v1440 = read_json(v1440_path)

    blockers = validate_v1440(v1440)

    if blockers:
        raise RuntimeError(
            "v1442 v1440-evidence preflight blocked: "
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

    prior_matches = semantic_prior_matches(
        live_status
    )

    if len(prior_matches) != 1:
        diagnostic = [
            {
                "key": key,
                "decision": (
                    value.get("decision")
                    if isinstance(value, dict)
                    else None
                ),
                "status": (
                    value.get("status")
                    if isinstance(value, dict)
                    else None
                ),
            }
            for key, value in live_status.items()
            if isinstance(value, dict)
            and (
                "diagonal" in str(key).lower()
                or value.get("decision") == EXPECTED_PRIOR_DECISION
            )
        ]

        raise RuntimeError(
            "semantic predecessor binding expected exactly one accepted "
            f"v1439 diagonal/frozen checkpoint; found {len(prior_matches)}; "
            f"diagnostic={diagnostic}"
        )

    prior_key, prior_record = prior_matches[0]

    if RECORD_KEY in live_status:
        raise RuntimeError(
            "v1442 canary closure already present in live stage status"
        )

    # Explicitly prove v1441 did not partially promote its own record/doc.
    legacy_v1441_markers = (
        "one_request_current_date_bounded_construction_canary_closure_v1441",
        "one_request_current_date_canary_workflow_closure_v1441",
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

        for marker in legacy_v1441_markers:
            if marker in text:
                raise RuntimeError(
                    f"partial v1441 workflow marker present in {name}: {marker}"
                )

        if RECORD_KEY in text:
            raise RuntimeError(
                f"partial v1442 marker already present in {name}"
            )

    closure_live = workflow / CLOSURE_DOC_NAME

    if closure_live.exists():
        raise RuntimeError(
            f"v1442 closure document already exists: {closure_live}"
        )

    original_stages = stage_snapshot(
        live_status
    )

    record = make_record(
        repo,
        v1440,
        prior_key,
    )

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    staging = out_dir / "workflow_current_staging"
    backup = out_dir / "workflow_current_pre_v1442_backup"

    if staging.exists():
        shutil.rmtree(staging)
    if backup.exists():
        shutil.rmtree(backup)

    staging.mkdir(parents=True)
    backup.mkdir(parents=True)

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
        "One-request current-date bounded Construction canary closure — v1.0.442",
        (
            f"`{DECISION}`\n\n"
            "The representative current-date MCHI canary is documented "
            "COMPLETE_ACCEPTED: 312 source contracts, 512 bounded candidates, "
            "16/16 operator coverage, deterministic replay, zero duplicate keys, "
            "zero equal-strike diagonals, and 512/512 frozen v1.5.46 parity.\n\n"
            f"The prior frozen-binding checkpoint was resolved semantically as "
            f"`{prior_key}` rather than by a hard-coded record key.\n\n"
            "Opportunity context remains pending generator consumption, so the "
            "193-request population run remains unauthorized.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1442 — one-request current-date bounded Construction canary COMPLETE_ACCEPTED",
        (
            "- Accept the deterministic median-contract-count canary selection: "
            "MCHI, 312 contracts, 5 expirations, 156 calls and 156 puts.\n"
            "- Accept 512 bounded candidates with all 16 operators represented, "
            "zero duplicate keys, and zero equal-strike diagonals.\n"
            "- Accept exact deterministic replay of the candidate-key sequence.\n"
            "- Accept 512/512 frozen v1.5.46 validation with zero exceptions.\n"
            f"- Bind the prior diagonal/frozen-validation checkpoint by semantic "
            f"decision/status fields; resolved live key `{prior_key}`.\n"
            "- Preserve Strategy Family Eligibility as non-authoritative and "
            "historical expectancy as excluded from live search scheduling.\n"
            "- Preserve all granular 04-stage records/statuses unchanged.\n"
            "- Do not authorize the 193-request run yet. First bind Opportunity "
            "CHARACTERIZATION_CONTEXT into bounded-search scheduling/tie-breaking "
            "without making it an eligibility gate."
        ),
    )

    (staging / CLOSURE_DOC_NAME).write_text(
        closure_markdown(record),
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

        old_stages = copy.deepcopy(
            obj.get("stages")
        )

        if RECORD_KEY in obj:
            raise RuntimeError(
                f"v1442 record already present in {name}"
            )

        obj[RECORD_KEY] = copy.deepcopy(
            record
        )

        if obj.get("stages") != old_stages:
            raise RuntimeError(
                f"stages mutated while staging v1442: {name}"
            )

        write_json(
            staging / name,
            obj,
        )

    lock_obj = read_json(
        workflow_paths["CURRENT_WORKFLOW.lock.json"]
    )

    if not isinstance(lock_obj, dict):
        raise RuntimeError(
            "CURRENT_WORKFLOW.lock.json root is not object"
        )

    if RECORD_KEY in lock_obj:
        raise RuntimeError(
            "v1442 record already present in workflow lock"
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
        staging / "CURRENT_WORKFLOW.lock.json",
        lock_obj,
    )

    staged_status = read_json(
        staging
        / "signalforge_current_stage_status.json"
    )

    if stage_snapshot(staged_status) != original_stages:
        raise RuntimeError(
            "staged v1442 changed live stages[]"
        )

    staged_record = staged_status.get(
        RECORD_KEY
    )

    if not isinstance(staged_record, dict):
        raise RuntimeError(
            "staged v1442 canary closure record missing"
        )

    if staged_record.get("status") != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1442 status not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged v1442 rebuild status not ACTIVE_UPDATE"
        )

    advance = staged_record.get("advance_control") or {}

    if advance.get(
        "live_193_request_generation_authorized"
    ) is not False:
        raise RuntimeError(
            "staged v1442 unexpectedly authorizes 193-request generation"
        )

    if advance.get(
        "forecast_conditioned_valuation_authorized"
    ) is not False:
        raise RuntimeError(
            "staged v1442 unexpectedly authorizes valuation"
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
                name + ".v1442.tmp"
            )

            shutil.copy2(src, tmp)
            os.replace(tmp, dst)

    except Exception:
        for name in REQUIRED_WORKFLOW_FILES:
            src = backup / name
            dst = workflow / name

            if src.is_file():
                tmp = workflow / (
                    name + ".v1442.rollback.tmp"
                )
                shutil.copy2(src, tmp)
                os.replace(tmp, dst)

        if closure_live.exists():
            closure_live.unlink()

        raise

    promoted_hashes = {}

    for name in promotion_order:
        live = workflow / name
        staged = staging / name

        live_hash = sha256_file(live)
        staged_hash = sha256_file(staged)

        if live_hash != staged_hash:
            raise RuntimeError(
                f"promoted workflow hash mismatch: {name}"
            )

        promoted_hashes[name] = live_hash

    final_status = read_json(
        workflow
        / "signalforge_current_stage_status.json"
    )

    if stage_snapshot(final_status) != original_stages:
        raise RuntimeError(
            "live v1442 promotion changed stages[]"
        )

    result = {
        "artifact_type":
            "signalforge_one_request_current_date_canary_workflow_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "one_request_current_date_canary_status":
            STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "predecessor_binding_mode":
            "SEMANTIC_DECISION_STATUS_AND_BINDING_FIELDS",
        "resolved_prior_frozen_binding_workflow_key":
            prior_key,
        "v1441_partial_promotion_detected":
            False,
        "selected_symbol":
            "MCHI",
        "selected_symbol_contract_count":
            312,
        "selected_symbol_expiration_count":
            5,
        "candidate_count":
            512,
        "operator_coverage_count":
            16,
        "max_operator_candidate_count":
            34,
        "duplicate_candidate_key_count":
            0,
        "equal_strike_diagonal_count":
            0,
        "deterministic_replay":
            True,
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
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_search_input":
            False,
        "old_stage04_strategy_mapping_used":
            False,
        "full_cartesian_materialization":
            False,
        "opportunity_consumed_by_generator":
            False,
        "opportunity_adapter_pending":
            True,
        "live_distinct_request_count_generated":
            1,
        "live_193_request_generation_authorized":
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
            "STAGED_VALIDATED_ATOMIC_PROMOTION_WITH_ROLLBACK",
        "workflow_files_updated":
            len(promotion_order),
        "closure_document":
            str(closure_live.resolve()),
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
        / "one_request_current_date_canary_workflow_closure_result_v1442.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- One-request current-date canary workflow closure "
        "v1.0.442 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        "one_request_current_date_canary_status:"
        "COMPLETE_ACCEPTED"
    )
    print(
        "construction_search_rebuild_overall_status:"
        "ACTIVE_UPDATE"
    )
    print(
        "predecessor_binding_mode:         "
        "SEMANTIC_DECISION_STATUS_AND_BINDING_FIELDS"
    )
    print(
        f"resolved_prior_frozen_binding_workflow_key:"
        f"{prior_key}"
    )
    print("v1441_partial_promotion_detected: False")
    print("selected_symbol:                  MCHI")
    print("selected_symbol_contract_count:   312")
    print("selected_symbol_expiration_count: 5")
    print("candidate_count:                  512")
    print("operator_coverage_count:          16")
    print("max_operator_candidate_count:     34")
    print("duplicate_candidate_key_count:    0")
    print("equal_strike_diagonal_count:      0")
    print("deterministic_replay:             True")
    print("frozen_validation_result_count:   512")
    print("frozen_validation_exception_count:0")
    print("frozen_valid_count:               512")
    print("frozen_invalid_count:             0")
    print("frozen_parity_fraction:           1.000000")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_search_input:False")
    print("old_stage04_strategy_mapping_used:False")
    print("full_cartesian_materialization:   False")
    print("opportunity_consumed_by_generator:False")
    print("opportunity_adapter_pending:      True")
    print("live_distinct_request_count_generated:1")
    print("live_193_request_generation_authorized:False")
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
