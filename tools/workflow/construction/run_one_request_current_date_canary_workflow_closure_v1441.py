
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

VERSION = "1.0.441"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_canary_workflow_closure_v1441"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

V1439_REL = Path(
    "artifacts/current_run/"
    "06_diagonal_distinct_strike_frozen_grammar_reconciliation_v1439/"
    "diagonal_distinct_strike_frozen_grammar_reconciliation_result_v1438.json"
)
V1440_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_bounded_construction_canary_result_v1440.json"
)
V1440_CANDIDATES_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_candidates_v1440.jsonl"
)
V1440_VALIDATION_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_frozen_validation_v1440.jsonl"
)

RECORD_KEY = "one_request_current_date_bounded_construction_canary_closure_v1441"
CLOSURE_DOC_NAME = "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_CLOSURE.md"

DECISION = "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_DOCUMENTED_COMPLETE_ACCEPTED"
STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"
NEXT_GATE = "BIND_OPPORTUNITY_CONTEXT_INTO_BOUNDED_SEARCH_PRIORITY_BEFORE_193_REQUEST_RUN"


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
            f"workflow documentation already contains v1441 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def stage_snapshot(doc: dict[str, Any]) -> Any:
    return copy.deepcopy(doc.get("stages"))


def jsonl_count(path: Path) -> int:
    count = 0

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line in fh:
            if line.strip():
                count += 1

    return count


def validate_inputs(repo: Path) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    blockers = []

    v1439_path = repo / V1439_REL
    v1440_path = repo / V1440_REL
    candidates_path = repo / V1440_CANDIDATES_REL
    validation_path = repo / V1440_VALIDATION_REL

    for label, path in (
        ("v1439 validator-binding closure", v1439_path),
        ("v1440 one-request canary result", v1440_path),
        ("v1440 candidate JSONL", candidates_path),
        ("v1440 frozen validation JSONL", validation_path),
    ):
        if not path.is_file():
            blockers.append(f"missing_input:{label}:{path}")

    if blockers:
        return {}, {}, blockers

    v1439 = read_json(v1439_path)
    v1440 = read_json(v1440_path)

    expected_v1439 = {
        "is_ready": True,
        "decision":
            "DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_"
            "RECONCILED_DOCUMENTED_COMPLETE_ACCEPTED",
        "reconciliation_status": "COMPLETE_ACCEPTED",
        "construction_search_rebuild_overall_status": "ACTIVE_UPDATE",
        "post_reconciliation_candidate_count": 512,
        "post_reconciliation_valid_count": 512,
        "post_reconciliation_invalid_count": 0,
        "all_16_operators_full_frozen_parity": True,
        "generated_equal_strike_diagonal_count": 0,
        "frozen_v1546_validator_binding": True,
        "validator_binding_status": "COMPLETE_ACCEPTED",
        "one_request_current_date_canary_authorized": True,
        "live_193_request_generation_authorized": False,
        "construction_layer_close_authorized": False,
        "execution_fill_advance_authorized": False,
    }

    for key, expected in expected_v1439.items():
        actual = v1439.get(key)
        if actual != expected:
            blockers.append(
                f"v1439_{key}_mismatch:{actual}!={expected}"
            )

    expected_v1440 = {
        "is_ready": True,
        "decision":
            "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_ACCEPTED",
        "decision_date": "2026-08-27",
        "blocker_count": 0,
    }

    for key, expected in expected_v1440.items():
        actual = v1440.get(key)
        if actual != expected:
            blockers.append(
                f"v1440_{key}_mismatch:{actual}!={expected}"
            )

    request_population = v1440.get("request_population") or {}
    option_universe = v1440.get("option_universe") or {}
    forecast_binding = v1440.get("forecast_binding") or {}
    bounded_pool = v1440.get("bounded_pool") or {}
    candidate_generation = v1440.get("candidate_generation") or {}
    frozen_validation = v1440.get("frozen_validation") or {}
    governance = v1440.get("governance") or {}

    exact_checks = {
        "accepted_request_count":
            (request_population.get("accepted_request_count"), 193),
        "canary_request_count":
            (request_population.get("canary_request_count"), 1),
        "selected_symbol":
            (
                (request_population.get("selection") or {}).get("selected_symbol"),
                "MCHI",
            ),
        "median_contract_count":
            (
                (request_population.get("selection") or {}).get("median_contract_count"),
                312,
            ),
        "selected_contract_count":
            (
                (request_population.get("selection") or {}).get("selected_contract_count"),
                312,
            ),
        "full_universe_row_count":
            (option_universe.get("row_count"), 168416),
        "full_universe_symbol_count":
            (option_universe.get("symbol_count"), 193),
        "selected_symbol_contract_count":
            (option_universe.get("selected_symbol_contract_count"), 312),
        "forecast_row_count":
            (forecast_binding.get("forecast_row_count"), 5),
        "selected_expiry_count":
            (bounded_pool.get("selected_expiry_count"), 3),
        "ordered_expiry_pair_count":
            (bounded_pool.get("ordered_expiry_pair_count"), 1),
        "bounded_contract_reference_count":
            (bounded_pool.get("bounded_contract_reference_count"), 144),
        "max_strike_pool_size":
            (bounded_pool.get("max_strike_pool_size"), 24),
        "candidate_count":
            (candidate_generation.get("candidate_count"), 512),
        "operator_coverage_count":
            (candidate_generation.get("operator_coverage_count"), 16),
        "duplicate_candidate_key_count":
            (candidate_generation.get("duplicate_candidate_key_count"), 0),
        "equal_strike_diagonal_count":
            (candidate_generation.get("equal_strike_diagonal_count"), 0),
        "deterministic_replay":
            (candidate_generation.get("deterministic_replay"), True),
        "validation_result_count":
            (frozen_validation.get("validation_result_count"), 512),
        "validation_exception_count":
            (frozen_validation.get("validation_exception_count"), 0),
        "valid_count":
            (frozen_validation.get("valid_count"), 512),
        "invalid_count":
            (frozen_validation.get("invalid_count"), 0),
        "frozen_input_validator_invoked_count":
            (frozen_validation.get("frozen_input_validator_invoked_count"), 512),
        "frozen_family_generator_invoked_count":
            (frozen_validation.get("frozen_family_generator_invoked_count"), 512),
    }

    for name, (actual, expected) in exact_checks.items():
        if actual != expected:
            blockers.append(
                f"v1440_{name}_mismatch:{actual}!={expected}"
            )

    horizons = tuple(forecast_binding.get("horizons") or ())
    if horizons != (5, 10, 20, 40, 60):
        blockers.append(
            f"v1440_forecast_horizons_mismatch:{horizons}"
        )

    right_counts = option_universe.get("right_counts") or {}
    if right_counts != {"call": 84208, "put": 84208}:
        blockers.append(
            f"v1440_universe_right_counts_mismatch:{right_counts}"
        )

    selected_right_counts = option_universe.get(
        "selected_symbol_right_counts"
    ) or {}

    if selected_right_counts != {"call": 156, "put": 156}:
        blockers.append(
            "v1440_selected_symbol_right_counts_mismatch:"
            f"{selected_right_counts}"
        )

    operator_counts = candidate_generation.get(
        "operator_candidate_counts"
    ) or {}

    expected_operator_counts = {
        "bear_call_credit_spread": 34,
        "bear_put_debit_spread": 34,
        "bull_call_debit_spread": 34,
        "bull_put_credit_spread": 34,
        "call_calendar": 22,
        "call_diagonal": 33,
        "iron_butterfly": 33,
        "iron_condor": 33,
        "long_call": 34,
        "long_call_butterfly": 33,
        "long_put": 33,
        "long_put_butterfly": 33,
        "long_straddle": 33,
        "long_strangle": 33,
        "put_calendar": 23,
        "put_diagonal": 33,
    }

    if operator_counts != expected_operator_counts:
        blockers.append(
            "v1440_operator_candidate_counts_mismatch"
        )

    by_operator_invalid = frozen_validation.get(
        "by_operator_invalid"
    ) or {}

    if any(by_operator_invalid.values()):
        blockers.append(
            "v1440_nonzero_operator_invalid_count"
        )

    governance_expected = {
        "strategy_family_eligibility_authority": False,
        "historical_expectancy_search_input": False,
        "old_stage04_strategy_mapping_used": False,
        "full_cartesian_materialization": False,
        "live_current_universe_used": True,
        "live_distinct_request_count_generated": 1,
        "live_193_request_generation": False,
        "opportunity_consumed_by_generator": False,
        "opportunity_adapter_pending": True,
        "final_economic_ranking": False,
        "forecast_conditioned_valuation_started": False,
        "execution_fill_advance": False,
        "source_mutation": False,
        "workflow_mutation": False,
    }

    for key, expected in governance_expected.items():
        actual = governance.get(key)
        if actual != expected:
            blockers.append(
                f"v1440_governance_{key}_mismatch:{actual}!={expected}"
            )

    if jsonl_count(candidates_path) != 512:
        blockers.append(
            "v1440_candidate_jsonl_row_count_not_512"
        )

    if jsonl_count(validation_path) != 512:
        blockers.append(
            "v1440_validation_jsonl_row_count_not_512"
        )

    if candidate_generation.get(
        "candidate_jsonl_sha256"
    ) != sha256_file(candidates_path):
        blockers.append(
            "v1440_candidate_jsonl_sha_mismatch"
        )

    if frozen_validation.get(
        "validation_jsonl_sha256"
    ) != sha256_file(validation_path):
        blockers.append(
            "v1440_validation_jsonl_sha_mismatch"
        )

    return v1439, v1440, blockers


def make_record(
    repo: Path,
    v1440: dict[str, Any],
) -> dict[str, Any]:
    request_population = v1440["request_population"]
    option_universe = v1440["option_universe"]
    forecast_binding = v1440["forecast_binding"]
    bounded_pool = v1440["bounded_pool"]
    candidate_generation = v1440["candidate_generation"]
    frozen_validation = v1440["frozen_validation"]

    return {
        "runtime_version": VERSION,
        "decision": DECISION,
        "status": STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "decision_date": "2026-08-27",
        "canary_scope": {
            "accepted_request_population":
                193,
            "distinct_request_count_generated":
                1,
            "selection_policy":
                (
                    request_population["selection"]
                    ["policy"]
                ),
            "selected_symbol":
                (
                    request_population["selection"]
                    ["selected_symbol"]
                ),
            "median_contract_count":
                (
                    request_population["selection"]
                    ["median_contract_count"]
                ),
            "selected_symbol_contract_count":
                (
                    request_population["selection"]
                    ["selected_contract_count"]
                ),
            "selected_symbol_expiration_count":
                (
                    request_population["selection"]
                    ["selected_expiration_count"]
                ),
        },
        "live_input_binding": {
            "full_v1120_universe": {
                "path":
                    option_universe["path"],
                "sha256":
                    option_universe["sha256"],
                "contract_count":
                    option_universe["row_count"],
                "symbol_count":
                    option_universe["symbol_count"],
                "right_counts":
                    option_universe["right_counts"],
            },
            "forecast": {
                "path":
                    forecast_binding["source_path"],
                "sha256":
                    forecast_binding["source_sha256"],
                "horizons":
                    forecast_binding["horizons"],
                "forecast_row_count":
                    forecast_binding["forecast_row_count"],
            },
        },
        "bounded_pool": {
            "selected_expiry_dtes":
                bounded_pool["selected_expiry_dtes"],
            "selected_expiry_count":
                bounded_pool["selected_expiry_count"],
            "ordered_expiry_pair_count":
                bounded_pool["ordered_expiry_pair_count"],
            "bounded_contract_reference_count":
                bounded_pool["bounded_contract_reference_count"],
            "max_strike_pool_size":
                bounded_pool["max_strike_pool_size"],
        },
        "candidate_generation": {
            "candidate_count":
                candidate_generation["candidate_count"],
            "operator_coverage_count":
                candidate_generation["operator_coverage_count"],
            "operator_candidate_counts":
                candidate_generation["operator_candidate_counts"],
            "max_operator_candidate_count":
                candidate_generation["max_operator_candidate_count"],
            "duplicate_candidate_key_count":
                candidate_generation["duplicate_candidate_key_count"],
            "equal_strike_diagonal_count":
                candidate_generation["equal_strike_diagonal_count"],
            "deterministic_replay":
                candidate_generation["deterministic_replay"],
            "candidate_jsonl":
                candidate_generation["candidate_jsonl"],
            "candidate_jsonl_sha256":
                candidate_generation["candidate_jsonl_sha256"],
        },
        "frozen_validation": {
            "binding":
                frozen_validation["validator_binding"],
            "validation_result_count":
                frozen_validation["validation_result_count"],
            "validation_exception_count":
                frozen_validation["validation_exception_count"],
            "valid_count":
                frozen_validation["valid_count"],
            "invalid_count":
                frozen_validation["invalid_count"],
            "parity_fraction":
                frozen_validation["parity_fraction"],
            "frozen_input_validator_invoked_count":
                frozen_validation[
                    "frozen_input_validator_invoked_count"
                ],
            "frozen_family_generator_invoked_count":
                frozen_validation[
                    "frozen_family_generator_invoked_count"
                ],
            "validation_jsonl":
                frozen_validation["validation_jsonl"],
            "validation_jsonl_sha256":
                frozen_validation["validation_jsonl_sha256"],
        },
        "governance": {
            "forecast_role":
                "QUANTITATIVE_SEARCH_AUTHORITY",
            "opportunity_consumed_by_generator":
                False,
            "opportunity_adapter_pending":
                True,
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
            "live_193_request_generation":
                False,
            "final_economic_ranking":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "execution_fill_advance":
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
        "evidence": {
            "v1439_validator_binding_closure": {
                "path":
                    str((repo / V1439_REL).resolve()),
                "sha256":
                    sha256_file(repo / V1439_REL),
            },
            "v1440_canary_result": {
                "path":
                    str((repo / V1440_REL).resolve()),
                "sha256":
                    sha256_file(repo / V1440_REL),
            },
            "v1440_candidates": {
                "path":
                    str((repo / V1440_CANDIDATES_REL).resolve()),
                "sha256":
                    sha256_file(repo / V1440_CANDIDATES_REL),
            },
            "v1440_frozen_validation": {
                "path":
                    str((repo / V1440_VALIDATION_REL).resolve()),
                "sha256":
                    sha256_file(repo / V1440_VALIDATION_REL),
            },
        },
    }


def closure_markdown(record: dict[str, Any]) -> str:
    cg = record["candidate_generation"]
    fv = record["frozen_validation"]
    cs = record["canary_scope"]

    return f"""# One-Request Current-Date Bounded Construction Canary Closure

Status: **{STATUS}**

Decision: `{DECISION}`

Overall Construction/Search remains **{REBUILD_STATUS}**.

## Canary selection

The canary was selected mechanically from all 193 accepted current-date requests using:

`CLOSEST_TO_MEDIAN_FULL_V1120_CONTRACT_COUNT_THEN_SYMBOL`

Selected symbol: **{cs['selected_symbol']}**

Median contract count across 193 requests: **{cs['median_contract_count']}**

Selected symbol contract count: **{cs['selected_symbol_contract_count']}**

This was not a cherry-picked liquidity or performance symbol.

## Live binding

The canary used the full accepted v1120 current option universe:

- 168,416 contracts.
- 193 symbols.
- 84,208 calls.
- 84,208 puts.

The selected MCHI request bound 312 contracts across 5 expirations.

The Forecast binding used the exact 5/10/20/40/60 current-date horizons.

## Bounded search result

- selected expiries: `{record['bounded_pool']['selected_expiry_dtes']}`
- bounded contract references: **{record['bounded_pool']['bounded_contract_reference_count']}**
- max strike-pool size: **{record['bounded_pool']['max_strike_pool_size']}**
- emitted candidates: **{cg['candidate_count']}**
- operator coverage: **{cg['operator_coverage_count']} / 16**
- duplicate candidate keys: **{cg['duplicate_candidate_key_count']}**
- equal-strike diagonals: **{cg['equal_strike_diagonal_count']}**
- deterministic replay: **{cg['deterministic_replay']}**

## Frozen v1.5.46 validation

Every emitted candidate was checked through the accepted frozen binding:

- validation results: **{fv['validation_result_count']}**
- valid: **{fv['valid_count']}**
- invalid: **{fv['invalid_count']}**
- validation exceptions: **{fv['validation_exception_count']}**
- parity fraction: **{fv['parity_fraction']}**

Both frozen `_validated()` and frozen `iter_family_candidates()` were invoked for every candidate.

## Remaining architectural gap

The current bounded generator consumes Forecast as quantitative search authority but does **not yet consume Opportunity context**.

Opportunity is already bound to the request layer and remains characterization/context only. It must not become a family gate. Before scaling from one live request to all 193 requests, the generator/search scheduler must consume that context in a bounded, non-authoritative way consistent with the locked architecture.

Therefore the 193-request run remains unauthorized.

## Governance

Strategy Family Eligibility remains absent from authority. Historical expectancy is not a search input or primary live ranker. Old Stage04 mappings remain retired. Full Cartesian materialization remains forbidden.

No final economic ranking or Forecast-conditioned valuation has started. Construction remains ACTIVE_UPDATE. Execution/Fill remains unauthorized.

All existing granular `04a...04k` stage records/statuses are preserved exactly.

## Next gate

`{NEXT_GATE}`
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow = repo / WORKFLOW_REL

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
                f"required workflow authority missing: {name}: {path}"
            )

    _, v1440, blockers = validate_inputs(repo)

    if blockers:
        raise RuntimeError(
            "v1441 canary-closure preflight blocked: "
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

    prior_key = (
        "diagonal_distinct_strike_frozen_grammar_reconciliation_v1438"
    )

    if prior_key not in live_status:
        raise RuntimeError(
            "live workflow missing v1439 diagonal/frozen binding record"
        )

    if (
        live_status[prior_key].get("status")
        != "COMPLETE_ACCEPTED"
    ):
        raise RuntimeError(
            "live v1439 record is not COMPLETE_ACCEPTED"
        )

    if RECORD_KEY in live_status:
        raise RuntimeError(
            "v1441 closure already present in live stage status"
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
            f"v1441 closure document already exists: {closure_live}"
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
                f"partial v1441 marker already present in {name}"
            )

    record = make_record(
        repo,
        v1440,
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
        / "workflow_current_pre_v1441_backup"
    )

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
        "One-request current-date bounded Construction canary closure — v1.0.441",
        (
            f"`{DECISION}`\n\n"
            "The mechanically selected median-sized current-date MCHI request "
            "completed bounded generation with 512 candidates across all 16 "
            "operators. Deterministic replay matched exactly and all 512 "
            "candidates passed the frozen v1.5.46 validation oracle.\n\n"
            "This closes the one-request live canary only. The 193-request run "
            "remains unauthorized because Opportunity context is not yet consumed "
            "by the bounded generator/search scheduler.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1441 — one-request current-date bounded Construction canary COMPLETE_ACCEPTED",
        (
            "- Accept the deterministic median-sized MCHI request as the one-request "
            "live Construction canary.\n"
            "- Accept full-v1120 binding at 312 MCHI contracts, 5 expirations, "
            "156 calls and 156 puts.\n"
            "- Accept 512 bounded candidates with 16/16 operator coverage, zero "
            "duplicate candidate keys, zero equal-strike diagonals, and deterministic "
            "replay.\n"
            "- Accept 512/512 frozen v1.5.46 parity with zero validation exceptions.\n"
            "- Preserve Strategy Family Eligibility as non-authoritative, historical "
            "expectancy as non-search input, old Stage04 mappings as retired, and "
            "full Cartesian generation as forbidden.\n"
            "- Do not authorize the 193-request run yet. First bind Opportunity "
            "characterization/context into bounded search priority without turning it "
            "into a family gate or final economic ranker.\n"
            "- Preserve all granular 04-stage records/statuses unchanged."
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
                f"v1441 record already present in {name}"
            )

        obj[RECORD_KEY] = copy.deepcopy(
            record
        )

        if obj.get("stages") != old_stages:
            raise RuntimeError(
                f"stages mutated while staging v1441: {name}"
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
            "v1441 record already present in workflow lock"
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
            "staged v1441 record missing"
        )

    if staged_record.get(
        "status"
    ) != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1441 status is not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged v1441 Construction/Search status is not ACTIVE_UPDATE"
        )

    if staged_record.get(
        "advance_control", {}
    ).get(
        "live_193_request_generation_authorized"
    ) is not False:
        raise RuntimeError(
            "staged v1441 unexpectedly authorizes 193-request generation"
        )

    if staged_record.get(
        "advance_control", {}
    ).get(
        "opportunity_context_binding_required_before_193_request_run"
    ) is not True:
        raise RuntimeError(
            "staged v1441 does not preserve Opportunity binding requirement"
        )

    if stage_snapshot(
        staged_status
    ) != original_stages:
        raise RuntimeError(
            "staged v1441 changed live stages[]"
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
                name + ".v1441.tmp"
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
            destination = workflow / name

            if source.is_file():
                tmp = workflow / (
                    name + ".v1441.rollback.tmp"
                )
                shutil.copy2(
                    source,
                    tmp,
                )
                os.replace(
                    tmp,
                    destination,
                )

        if closure_live.exists():
            closure_live.unlink()

        raise

    promoted_hashes = {}

    for name in promotion_order:
        live = workflow / name
        staged = staging / name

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
            "live v1441 promotion changed stages[]"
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
        "one_request_canary_status":
            STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "selected_symbol":
            "MCHI",
        "selection_policy":
            "CLOSEST_TO_MEDIAN_FULL_V1120_CONTRACT_COUNT_THEN_SYMBOL",
        "median_contract_count":
            312,
        "selected_symbol_contract_count":
            312,
        "selected_symbol_expiration_count":
            5,
        "selected_symbol_right_counts":
            {
                "call": 156,
                "put": 156,
            },
        "full_universe_contract_count":
            168416,
        "full_universe_symbol_count":
            193,
        "forecast_horizons":
            [5, 10, 20, 40, 60],
        "selected_expiry_dtes":
            [22, 50, 85],
        "ordered_expiry_pair_count":
            1,
        "bounded_contract_reference_count":
            144,
        "max_strike_pool_size":
            24,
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
        "frozen_valid_count":
            512,
        "frozen_invalid_count":
            0,
        "frozen_validation_exception_count":
            0,
        "frozen_parity_fraction":
            1.0,
        "opportunity_consumed_by_generator":
            False,
        "opportunity_adapter_pending":
            True,
        "opportunity_context_binding_required_before_193_request_run":
            True,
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
        "live_193_request_generation_authorized":
            False,
        "forecast_conditioned_valuation_started":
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
                (
                    workflow
                    / CLOSURE_DOC_NAME
                ).resolve()
            ),
        "workflow_authority_sha256":
            promoted_hashes,
        "blocker_count":
            0,
        "blockers":
            [],
        "one_request_canary_downstream_advance_authorized":
            True,
        "construction_layer_close_authorized":
            False,
        "next_gate":
            NEXT_GATE,
    }

    result_path = (
        out_dir
        / "one_request_current_date_canary_workflow_closure_result_v1441.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- One-request current-date bounded Construction canary "
        "workflow closure v1.0.441 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print("one_request_canary_status:        COMPLETE_ACCEPTED")
    print(
        "construction_search_rebuild_overall_status:"
        "ACTIVE_UPDATE"
    )
    print("selected_symbol:                  MCHI")
    print(
        "selection_policy:                 "
        "CLOSEST_TO_MEDIAN_FULL_V1120_CONTRACT_COUNT_THEN_SYMBOL"
    )
    print("median_contract_count:            312")
    print("selected_symbol_contract_count:   312")
    print("selected_symbol_expiration_count: 5")
    print(
        "selected_symbol_right_counts:     "
        "{'call': 156, 'put': 156}"
    )
    print("full_universe_contract_count:     168416")
    print("full_universe_symbol_count:       193")
    print("forecast_horizons:                [5, 10, 20, 40, 60]")
    print("selected_expiry_dtes:             [22, 50, 85]")
    print("ordered_expiry_pair_count:        1")
    print("bounded_contract_reference_count: 144")
    print("max_strike_pool_size:             24")
    print("candidate_count:                  512")
    print("operator_coverage_count:          16")
    print("max_operator_candidate_count:     34")
    print("duplicate_candidate_key_count:    0")
    print("equal_strike_diagonal_count:      0")
    print("deterministic_replay:             True")
    print("frozen_valid_count:               512")
    print("frozen_invalid_count:             0")
    print("frozen_validation_exception_count:0")
    print("frozen_parity_fraction:           1.000000")
    print("opportunity_consumed_by_generator:False")
    print("opportunity_adapter_pending:      True")
    print(
        "opportunity_context_binding_required_before_193_request_run:True"
    )
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_search_input:False")
    print("old_stage04_strategy_mapping_used:False")
    print("full_cartesian_materialization:   False")
    print("live_current_universe_used:       True")
    print("live_distinct_request_count_generated:1")
    print("live_193_request_generation:      False")
    print("live_193_request_generation_authorized:False")
    print("forecast_conditioned_valuation_started:False")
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
        f"{workflow / CLOSURE_DOC_NAME}"
    )
    print("blocker_count:                     0")
    print(
        "one_request_canary_downstream_advance_authorized:True"
    )
    print("construction_layer_close_authorized:False")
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
