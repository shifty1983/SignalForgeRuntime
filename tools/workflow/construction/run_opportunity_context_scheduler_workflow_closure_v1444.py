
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

VERSION = "1.0.444"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_context_scheduler_workflow_closure_v1444"
)

V1442_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_canary_workflow_closure_v1442/"
    "one_request_current_date_canary_workflow_closure_result_v1442.json"
)
V1443_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_context_bounded_search_scheduler_v1443/"
    "opportunity_context_bounded_search_scheduler_result_v1443.json"
)
SCHEDULER_CORE_REL = Path(
    "src/signalforge/engines/construction/opportunity_search_context.py"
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
    "opportunity_characterization_context_scheduler_binding_closure_v1444"
)
CLOSURE_DOC_NAME = (
    "OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_CLOSURE.md"
)

DECISION = (
    "OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_"
    "DOCUMENTED_COMPLETE_ACCEPTED"
)
SUBLAYER_STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"
NEXT_GATE = (
    "RUN_193_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_GENERATION"
)

EXPECTED_OPERATORS = (
    "bear_call_credit_spread",
    "bear_put_debit_spread",
    "bull_call_debit_spread",
    "bull_put_credit_spread",
    "call_calendar",
    "long_call",
    "long_put",
    "long_straddle",
    "long_strangle",
    "put_calendar",
    "call_diagonal",
    "iron_butterfly",
    "iron_condor",
    "long_call_butterfly",
    "long_put_butterfly",
    "put_diagonal",
)

EXPECTED_CONDITIONED_ORDER = (
    "long_straddle",
    "long_put_butterfly",
    "bull_call_debit_spread",
    "long_strangle",
    "long_call",
    "put_calendar",
    "bear_put_debit_spread",
    "long_put",
    "bull_put_credit_spread",
    "iron_butterfly",
    "call_diagonal",
    "call_calendar",
    "long_call_butterfly",
    "put_diagonal",
    "bear_call_credit_spread",
    "iron_condor",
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
            f"workflow documentation already contains v1444 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def stage_snapshot(doc: dict[str, Any]) -> Any:
    return copy.deepcopy(doc.get("stages"))


def find_prior_record(
    obj: dict[str, Any],
    *,
    decision: str,
    status: str,
) -> tuple[str, dict[str, Any]] | None:
    matches = []

    for key, value in obj.items():
        if not isinstance(value, dict):
            continue

        if value.get("decision") != decision:
            continue

        record_status = (
            value.get("status")
            or value.get("one_request_current_date_canary_status")
            or value.get("reconciliation_status")
        )

        if record_status == status:
            matches.append((key, value))

    if len(matches) == 1:
        return matches[0]

    if len(matches) > 1:
        raise RuntimeError(
            "ambiguous prior workflow binding for decision "
            f"{decision}: {[key for key, _ in matches]}"
        )

    return None


def validate_v1443(
    result: dict[str, Any],
    scheduler_core: Path,
) -> list[str]:
    blockers = []

    expected = {
        "is_ready": True,
        "decision":
            "OPPORTUNITY_CHARACTERIZATION_CONTEXT_BOUND_TO_"
            "BOUNDED_SEARCH_SCHEDULING_ACCEPTED",
        "decision_date": "2026-08-27",
        "selected_symbol": "MCHI",
        "opportunity_population_row_count": 965,
        "opportunity_population_symbol_count": 193,
        "opportunity_role":
            "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
        "included_characterization_field_path_count": 176,
        "excluded_authority_provenance_field_path_count": 26,
        "operator_membership_preserved": True,
        "scheduler_role":
            "DETERMINISTIC_TIEBREAK_ONLY",
        "family_gate": False,
        "hard_cap_mutation": False,
        "baseline_candidate_count": 512,
        "conditioned_candidate_count": 512,
        "conditioned_deterministic_replay": True,
        "conditioned_operator_coverage_count": 16,
        "conditioned_duplicate_candidate_key_count": 0,
        "conditioned_equal_strike_diagonal_count": 0,
        "baseline_conditioned_candidate_set_removed_count": 3,
        "baseline_conditioned_candidate_set_added_count": 3,
        "frozen_validation_result_count": 512,
        "frozen_validation_exception_count": 0,
        "frozen_valid_count": 512,
        "frozen_invalid_count": 0,
        "frozen_parity_fraction": 1.0,
        "forecast_role":
            "QUANTITATIVE_SEARCH_AUTHORITY",
        "opportunity_consumed_by_generator": True,
        "opportunity_adapter_pending": False,
        "strategy_family_eligibility_authority": False,
        "historical_expectancy_search_input": False,
        "old_stage04_strategy_mapping_used": False,
        "full_cartesian_materialization": False,
        "live_distinct_request_count_generated": 1,
        "live_193_request_generation": False,
        "forecast_conditioned_valuation_started": False,
        "execution_fill_advance": False,
        "source_mutation": True,
        "workflow_mutation": False,
        "blocker_count": 0,
        "next_gate":
            "DOCUMENT_OPPORTUNITY_CHARACTERIZATION_CONTEXT_"
            "SCHEDULER_BINDING_COMPLETE_ACCEPTED",
    }

    for key, expected_value in expected.items():
        actual = result.get(key)
        if actual != expected_value:
            blockers.append(
                f"v1443_{key}_mismatch:{actual}!={expected_value}"
            )

    horizons = tuple(
        result.get("opportunity_horizons") or ()
    )
    if horizons != (5, 10, 20, 40, 60):
        blockers.append(
            f"v1443_opportunity_horizons_mismatch:{horizons}"
        )

    registry_order = tuple(
        result.get("registry_operator_order") or ()
    )
    conditioned_order = tuple(
        result.get(
            "opportunity_conditioned_operator_order"
        ) or ()
    )

    if registry_order != EXPECTED_OPERATORS:
        blockers.append(
            "v1443_registry_operator_order_mismatch"
        )

    if conditioned_order != EXPECTED_CONDITIONED_ORDER:
        blockers.append(
            "v1443_conditioned_operator_order_mismatch"
        )

    if set(conditioned_order) != set(EXPECTED_OPERATORS):
        blockers.append(
            "v1443_conditioned_operator_membership_changed"
        )

    fingerprint = str(
        result.get("opportunity_context_fingerprint") or ""
    )
    if len(fingerprint) != 64:
        blockers.append(
            "v1443_opportunity_context_fingerprint_not_sha256_length"
        )

    if not scheduler_core.is_file():
        blockers.append(
            f"scheduler_core_missing:{scheduler_core}"
        )
    else:
        printed_core = result.get("scheduler_core")
        if printed_core:
            try:
                printed_path = Path(str(printed_core)).resolve()
                if printed_path != scheduler_core.resolve():
                    blockers.append(
                        "v1443_scheduler_core_path_mismatch:"
                        f"{printed_path}!={scheduler_core.resolve()}"
                    )
            except Exception:
                pass

    return blockers


def make_record(
    repo: Path,
    v1443: dict[str, Any],
    prior_key: str,
) -> dict[str, Any]:
    scheduler_core = repo / SCHEDULER_CORE_REL

    return {
        "runtime_version": VERSION,
        "decision": DECISION,
        "status": SUBLAYER_STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "decision_date": "2026-08-27",
        "predecessor_binding": {
            "workflow_key": prior_key,
            "decision":
                "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_"
                "DOCUMENTED_COMPLETE_ACCEPTED",
            "status":
                "COMPLETE_ACCEPTED",
            "binding_mode":
                "SEMANTIC_DECISION_STATUS",
        },
        "opportunity_context": {
            "population_row_count": 965,
            "population_symbol_count": 193,
            "horizons": [5, 10, 20, 40, 60],
            "role":
                "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
            "fingerprint":
                v1443["opportunity_context_fingerprint"],
            "included_characterization_field_path_count":
                176,
            "excluded_authority_provenance_field_path_count":
                26,
        },
        "prospective_scheduler_core": {
            "path": str(scheduler_core.resolve()),
            "sha256": sha256_file(scheduler_core),
            "source_mutation_in_v1443": True,
            "workflow_bound_in_v1444": True,
        },
        "scheduler_contract": {
            "scheduler_role":
                "DETERMINISTIC_TIEBREAK_ONLY",
            "operator_membership_preserved":
                True,
            "family_gate":
                False,
            "hard_cap_mutation":
                False,
            "registry_operator_order":
                list(EXPECTED_OPERATORS),
            "opportunity_conditioned_operator_order":
                list(EXPECTED_CONDITIONED_ORDER),
        },
        "one_request_live_evidence": {
            "selected_symbol":
                "MCHI",
            "baseline_candidate_count":
                512,
            "conditioned_candidate_count":
                512,
            "conditioned_deterministic_replay":
                True,
            "conditioned_operator_coverage_count":
                16,
            "conditioned_duplicate_candidate_key_count":
                0,
            "conditioned_equal_strike_diagonal_count":
                0,
            "baseline_conditioned_candidate_set_removed_count":
                3,
            "baseline_conditioned_candidate_set_added_count":
                3,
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
        },
        "governance": {
            "forecast_role":
                "QUANTITATIVE_SEARCH_AUTHORITY",
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
            "opportunity_consumed_by_generator":
                True,
            "opportunity_adapter_pending":
                False,
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_search_input":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "full_cartesian_materialization":
                False,
            "final_economic_ranking":
                False,
        },
        "remaining_work": {
            "live_193_request_generation_executed":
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
            "v1442_one_request_canary_closure": {
                "path":
                    str((repo / V1442_RESULT_REL).resolve()),
                "sha256":
                    sha256_file(repo / V1442_RESULT_REL),
            },
            "v1443_opportunity_scheduler_binding": {
                "path":
                    str((repo / V1443_RESULT_REL).resolve()),
                "sha256":
                    sha256_file(repo / V1443_RESULT_REL),
            },
            "opportunity_scheduler_core": {
                "path":
                    str(scheduler_core.resolve()),
                "sha256":
                    sha256_file(scheduler_core),
            },
        },
        "advance_control": {
            "opportunity_scheduler_binding_status":
                "COMPLETE_ACCEPTED",
            "live_193_request_generation_authorized":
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
    return f"""# Opportunity Characterization Context Scheduler Binding Closure

Status: **{SUBLAYER_STATUS}**

Decision: `{DECISION}`

Overall Construction/Search rebuild remains **{REBUILD_STATUS}**.

## Authority split

Forecast remains the **QUANTITATIVE_SEARCH_AUTHORITY**.

Opportunity is now consumed by bounded Construction/Search only as
**CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY**.

Opportunity does not gate topology membership, mutate hard caps, perform final
economic ranking, or introduce historical expectancy into live search.

## Accepted live one-request evidence

The existing MCHI current-date request was regenerated with Opportunity-aware
scheduling.

- baseline candidates: **512**
- Opportunity-conditioned candidates: **512**
- operator coverage: **16 / 16**
- deterministic replay: **True**
- duplicate candidate keys: **0**
- equal-strike diagonals: **0**
- frozen v1.5.46 valid: **512**
- frozen invalid: **0**
- frozen exceptions: **0**

The scheduling change removed 3 late-budget candidates and added 3 others while
preserving the 512 hard request cap and all 16 topology operators.

## Scheduler contract

Scheduler role: `DETERMINISTIC_TIEBREAK_ONLY`

Family gate: **False**

Hard-cap mutation: **False**

The operator set is unchanged. Opportunity may alter deterministic operator
priority when multiple bounded candidates compete for the fixed request budget.

## Prospective core

`src/signalforge/engines/construction/opportunity_search_context.py`

The exact source is workflow-bound by SHA-256 in this closure.

## Stage-model preservation

All existing granular `04a...04k` stage records and statuses are preserved
exactly. This is a rebuild checkpoint, not a relabeling of a historical stage.

## Still not authorized

Forecast-conditioned economic valuation has not started. Construction is not
closed. Execution/Fill remains unauthorized.

## Next gate

`{NEXT_GATE}`

The next gate may generate the accepted 193 current-date requests through the
bounded generator using Forecast quantitative authority plus Opportunity
characterization tiebreak context. It must remain pre-valuation.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow = repo / WORKFLOW_REL
    scheduler_core = repo / SCHEDULER_CORE_REL
    v1442_path = repo / V1442_RESULT_REL
    v1443_path = repo / V1443_RESULT_REL

    for label, path in (
        ("v1442 one-request canary closure", v1442_path),
        ("v1443 Opportunity scheduler binding", v1443_path),
        ("Opportunity scheduler core", scheduler_core),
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

    v1442 = read_json(v1442_path)
    v1443 = read_json(v1443_path)

    blockers = []

    if v1442.get("is_ready") is not True:
        blockers.append("v1442_not_ready")

    if v1442.get("decision") != (
        "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_"
        "DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1442_decision_mismatch")

    if v1442.get(
        "one_request_current_date_canary_status"
    ) != "COMPLETE_ACCEPTED":
        blockers.append(
            "v1442_canary_status_not_complete_accepted"
        )

    if v1442.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        blockers.append(
            "v1442_rebuild_not_active_update"
        )

    if v1442.get(
        "live_193_request_generation_authorized"
    ) is not False:
        blockers.append(
            "v1442_193_request_generation_already_authorized"
        )

    blockers.extend(
        validate_v1443(
            v1443,
            scheduler_core,
        )
    )

    if blockers:
        raise RuntimeError(
            "v1444 evidence preflight blocked: "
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

    prior = find_prior_record(
        live_status,
        decision=(
            "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_"
            "DOCUMENTED_COMPLETE_ACCEPTED"
        ),
        status="COMPLETE_ACCEPTED",
    )

    if prior is None:
        raise RuntimeError(
            "live workflow missing semantic v1442 one-request canary closure"
        )

    prior_key, _ = prior

    if RECORD_KEY in live_status:
        raise RuntimeError(
            "v1444 closure already present in live stage-status authority"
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
            f"v1444 closure document already exists: {closure_live}"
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
                f"partial v1444 marker already present in {name}"
            )

    record = make_record(
        repo,
        v1443,
        prior_key,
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
        / "workflow_current_pre_v1444_backup"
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
        "Opportunity characterization context scheduler binding closure — v1.0.444",
        (
            f"`{DECISION}`\n\n"
            "Opportunity characterization context is now documented "
            "COMPLETE_ACCEPTED as a deterministic bounded-search scheduling "
            "tiebreak only. Forecast remains quantitative search authority. "
            "The live MCHI canary preserved 512 candidates, all 16 operators, "
            "deterministic replay, and 512/512 frozen validation parity.\n\n"
            "Overall Construction/Search remains ACTIVE_UPDATE. Economic "
            "valuation has not started.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1444 — Opportunity characterization scheduler binding COMPLETE_ACCEPTED",
        (
            "- Keep Forecast as `QUANTITATIVE_SEARCH_AUTHORITY`.\n"
            "- Bind Opportunity as "
            "`CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY` inside bounded search "
            "scheduling.\n"
            "- Opportunity may reorder deterministic search priority but may "
            "not gate operator membership or mutate hard caps.\n"
            "- Preserve all 16 Construction-native operators and the existing "
            "64/operator/request, 512/request, and 98,816 global ceilings.\n"
            "- Accept the MCHI live conditioned canary: 512 candidates, 16/16 "
            "operator coverage, deterministic replay, zero duplicate keys, "
            "zero equal-strike diagonals, and 512/512 frozen parity.\n"
            "- Do not introduce Strategy Family Eligibility, historical "
            "expectancy search authority, old Stage04 strategy mappings, or "
            "full Cartesian construction.\n"
            "- Preserve every granular 04-stage record/status unchanged.\n"
            "- Authorize the 193-request current-date bounded generation next, "
            "but keep Forecast-conditioned valuation and Execution/Fill "
            "unauthorized."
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
                f"v1444 record already present in {name}"
            )

        obj[RECORD_KEY] = copy.deepcopy(
            record
        )

        if obj.get("stages") != old_stages:
            raise RuntimeError(
                f"stages mutated while staging v1444: {name}"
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
            "v1444 record already present in workflow lock"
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
            "staged v1444 closure record missing"
        )

    if staged_record.get("status") != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1444 status not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged v1444 rebuild status not ACTIVE_UPDATE"
        )

    if staged_record.get(
        "advance_control", {}
    ).get(
        "live_193_request_generation_authorized"
    ) is not True:
        raise RuntimeError(
            "staged v1444 did not authorize next 193-request gate"
        )

    if staged_record.get(
        "advance_control", {}
    ).get(
        "forecast_conditioned_valuation_authorized"
    ) is not False:
        raise RuntimeError(
            "staged v1444 unexpectedly authorizes valuation"
        )

    if stage_snapshot(
        staged_status
    ) != original_stages:
        raise RuntimeError(
            "staged v1444 changed live stages[]"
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
                name + ".v1444.tmp"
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
                    name + ".v1444.rollback.tmp"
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
            "live v1444 promotion changed stages[]"
        )

    result = {
        "artifact_type":
            "signalforge_opportunity_context_scheduler_workflow_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "opportunity_scheduler_binding_status":
            SUBLAYER_STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "resolved_prior_one_request_workflow_key":
            prior_key,
        "opportunity_population_row_count":
            965,
        "opportunity_population_symbol_count":
            193,
        "opportunity_horizons":
            [5, 10, 20, 40, 60],
        "opportunity_role":
            "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
        "scheduler_role":
            "DETERMINISTIC_TIEBREAK_ONLY",
        "family_gate":
            False,
        "hard_cap_mutation":
            False,
        "operator_membership_preserved":
            True,
        "conditioned_candidate_count":
            512,
        "conditioned_operator_coverage_count":
            16,
        "conditioned_deterministic_replay":
            True,
        "conditioned_duplicate_candidate_key_count":
            0,
        "conditioned_equal_strike_diagonal_count":
            0,
        "baseline_conditioned_candidate_set_removed_count":
            3,
        "baseline_conditioned_candidate_set_added_count":
            3,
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
        "forecast_role":
            "QUANTITATIVE_SEARCH_AUTHORITY",
        "opportunity_consumed_by_generator":
            True,
        "opportunity_adapter_pending":
            False,
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_search_input":
            False,
        "old_stage04_strategy_mapping_used":
            False,
        "full_cartesian_materialization":
            False,
        "scheduler_core":
            str(scheduler_core.resolve()),
        "scheduler_core_sha256":
            sha256_file(scheduler_core),
        "live_distinct_request_count_generated":
            1,
        "live_193_request_generation_executed":
            False,
        "live_193_request_generation_authorized":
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
        / "opportunity_context_scheduler_workflow_closure_result_v1444.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Opportunity characterization context scheduler workflow "
        "closure v1.0.444 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        "opportunity_scheduler_binding_status:"
        f"{SUBLAYER_STATUS}"
    )
    print(
        "construction_search_rebuild_overall_status:"
        f"{REBUILD_STATUS}"
    )
    print(
        f"resolved_prior_one_request_workflow_key:"
        f"{prior_key}"
    )
    print("opportunity_population_row_count: 965")
    print("opportunity_population_symbol_count:193")
    print("opportunity_horizons:             [5, 10, 20, 40, 60]")
    print(
        "opportunity_role:                 "
        "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY"
    )
    print(
        "scheduler_role:                   "
        "DETERMINISTIC_TIEBREAK_ONLY"
    )
    print("family_gate:                      False")
    print("hard_cap_mutation:                False")
    print("operator_membership_preserved:    True")
    print("conditioned_candidate_count:      512")
    print("conditioned_operator_coverage_count:16")
    print("conditioned_deterministic_replay: True")
    print("conditioned_duplicate_candidate_key_count:0")
    print("conditioned_equal_strike_diagonal_count:0")
    print("baseline_conditioned_candidate_set_removed_count:3")
    print("baseline_conditioned_candidate_set_added_count:3")
    print("frozen_validation_result_count:   512")
    print("frozen_validation_exception_count:0")
    print("frozen_valid_count:               512")
    print("frozen_invalid_count:             0")
    print("frozen_parity_fraction:           1.000000")
    print(
        "forecast_role:                    "
        "QUANTITATIVE_SEARCH_AUTHORITY"
    )
    print("opportunity_consumed_by_generator:True")
    print("opportunity_adapter_pending:      False")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_search_input:False")
    print("old_stage04_strategy_mapping_used:False")
    print("full_cartesian_materialization:   False")
    print(
        f"scheduler_core:                   "
        f"{scheduler_core}"
    )
    print("live_distinct_request_count_generated:1")
    print("live_193_request_generation_executed:False")
    print("live_193_request_generation_authorized:True")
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
