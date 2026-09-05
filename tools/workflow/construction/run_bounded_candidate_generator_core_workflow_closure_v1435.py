
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.435"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_bounded_candidate_generator_core_workflow_closure_v1435"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

V1433_REL = Path(
    "artifacts/current_run/"
    "06_construction_native_topology_registry_workflow_closure_v1433/"
    "construction_native_topology_registry_workflow_closure_result_v1433.json"
)
V1434_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_forecast_conditioned_bounded_candidate_generator_core_v1434/"
    "forecast_conditioned_bounded_candidate_generator_core_result_v1434.json"
)
V1434_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "06_forecast_conditioned_bounded_candidate_generator_core_v1434/"
    "forecast_conditioned_bounded_candidate_generator_core_v1434.json"
)
CORE_GENERATOR_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)

RECORD_KEY = "bounded_candidate_generator_core_closure_v1435"
CLOSURE_DOC_NAME = "BOUNDED_CANDIDATE_GENERATOR_CORE_CLOSURE.md"

DECISION = (
    "FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_"
    "DOCUMENTED_COMPLETE_ACCEPTED"
)
SUBLAYER_STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"
NEXT_GATE = (
    "BIND_BOUNDED_CANDIDATE_GENERATOR_TO_FROZEN_V1546_VALIDATORS"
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
            f"workflow documentation already contains v1435 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"

    path.write_text(
        text,
        encoding="utf-8",
        newline="\n",
    )


def stage_snapshot(doc: dict[str, Any]) -> Any:
    return copy.deepcopy(doc.get("stages"))


def import_core_generator(repo: Path, core_path: Path):
    src_root = repo / "src"
    src_text = str(src_root)

    if src_text not in sys.path:
        sys.path.insert(0, src_text)

    module_name = (
        "signalforge.engines.construction.bounded_candidate_generator"
    )

    importlib.invalidate_caches()

    if module_name in sys.modules:
        del sys.modules[module_name]

    module = importlib.import_module(module_name)

    loaded_path = Path(
        getattr(module, "__file__", "")
    ).resolve()

    if loaded_path != core_path.resolve():
        raise RuntimeError(
            "bounded candidate-generator package import resolved unexpected source: "
            f"{loaded_path} != {core_path.resolve()}"
        )

    return module


def validate_inputs(
    repo: Path,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    Any,
    list[str],
]:
    blockers = []

    v1433_path = repo / V1433_REL
    v1434_result_path = repo / V1434_RESULT_REL
    v1434_manifest_path = repo / V1434_MANIFEST_REL
    core_path = repo / CORE_GENERATOR_REL

    for label, path in (
        ("v1433 topology closure", v1433_path),
        ("v1434 generator result", v1434_result_path),
        ("v1434 generator manifest", v1434_manifest_path),
        ("prospective bounded candidate-generator core", core_path),
    ):
        if not path.is_file():
            blockers.append(f"missing_input:{label}:{path}")

    if blockers:
        return {}, {}, {}, None, blockers

    v1433 = read_json(v1433_path)
    v1434 = read_json(v1434_result_path)
    manifest = read_json(v1434_manifest_path)

    if v1433.get("is_ready") is not True:
        blockers.append("v1433_not_ready")

    if v1433.get("decision") != (
        "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_"
        "DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1433_decision_mismatch")

    if v1433.get("topology_operator_registry_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1433_topology_not_complete_accepted")

    if v1433.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        blockers.append("v1433_rebuild_not_active_update")

    if v1434.get("is_ready") is not True:
        blockers.append("v1434_not_ready")

    if v1434.get("decision") != (
        "FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_"
        "INSTALLED_SYNTHETICALLY_VALIDATED_ACCEPTED"
    ):
        blockers.append("v1434_decision_mismatch")

    exact_result_checks = {
        "operator_count": 16,
        "operator_implementation_count": 16,
        "synthetic_self_test_executed": True,
        "synthetic_live_data_used": False,
        "synthetic_candidate_count": 512,
        "synthetic_operator_coverage_count": 16,
        "synthetic_max_operator_candidate_count": 32,
        "synthetic_max_strike_pool_size": 21,
        "synthetic_expiry_count": 5,
        "synthetic_expiry_pair_count": 7,
        "synthetic_grammar_violation_count": 0,
        "synthetic_duplicate_candidate_key_count": 0,
        "round_robin_first_round_coverage_proven": True,
        "strategy_family_eligibility_authority": False,
        "old_stage04_strategy_mapping_used": False,
        "historical_expectancy_search_input": False,
        "full_cartesian_materialization": False,
        "existing_v1546_validator_binding": False,
        "live_single_request_canary_executed": False,
        "live_193_request_generation_executed": False,
        "live_candidate_generation_authorized": False,
        "workflow_mutation": False,
    }

    for key, expected in exact_result_checks.items():
        actual = v1434.get(key)
        if actual != expected:
            blockers.append(
                f"v1434_{key}_mismatch:{actual}!={expected}"
            )

    synthetic = manifest.get("synthetic_validation") or {}

    operator_counts = synthetic.get(
        "operator_candidate_counts"
    ) or {}

    if tuple(sorted(operator_counts)) != tuple(sorted(EXPECTED_OPERATORS)):
        blockers.append("v1434_operator_coverage_set_mismatch")

    for operator_id in EXPECTED_OPERATORS:
        if operator_counts.get(operator_id) != 32:
            blockers.append(
                f"v1434_{operator_id}_synthetic_count_not_32:"
                f"{operator_counts.get(operator_id)}"
            )

    first_round = tuple(
        synthetic.get("first_round_operator_ids") or ()
    )

    if (
        len(first_round) != 16
        or set(first_round) != set(EXPECTED_OPERATORS)
        or len(set(first_round)) != 16
    ):
        blockers.append("v1434_first_round_coverage_not_exact")

    governance = manifest.get("governance") or {}

    for key, expected in (
        ("opportunity_consumed_by_core", False),
        ("opportunity_adapter_pending", True),
        ("strategy_family_eligibility_authority", False),
        ("old_stage04_strategy_mapping_used", False),
        ("historical_expectancy_search_input", False),
        ("full_cartesian_materialization", False),
        ("generate_then_truncate", False),
        ("lazy_generation", True),
        ("final_economic_ranking_performed", False),
    ):
        if governance.get(key) != expected:
            blockers.append(
                f"v1434_governance_{key}_mismatch:"
                f"{governance.get(key)}!={expected}"
            )

    integration = manifest.get("integration_state") or {}

    for key, expected in (
        ("existing_v1546_validator_binding", False),
        ("live_single_request_canary_executed", False),
        ("live_193_request_generation_executed", False),
        ("live_candidate_generation_authorized", False),
        ("forecast_conditioned_valuation_started", False),
        ("execution_fill_advance_authorized", False),
        ("workflow_mutation", False),
    ):
        if integration.get(key) != expected:
            blockers.append(
                f"v1434_integration_{key}_mismatch:"
                f"{integration.get(key)}!={expected}"
            )

    module = None

    if not blockers:
        try:
            module = import_core_generator(
                repo,
                core_path,
            )
        except Exception as exc:
            blockers.append(
                "core_generator_import_failed:"
                f"{type(exc).__name__}:{exc}"
            )

    if module is not None:
        validation = tuple(
            module.validate_core_contract()
        )

        if validation:
            blockers.extend(
                "core_generator_validation:" + str(item)
                for item in validation
            )

        if tuple(module.operator_ids()) != EXPECTED_OPERATORS:
            blockers.append("core_generator_operator_ids_mismatch")

        if getattr(
            module,
            "MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST",
            None,
        ) != 64:
            blockers.append("core_generator_operator_cap_not_64")

        if getattr(
            module,
            "MAX_CANDIDATES_PER_REQUEST",
            None,
        ) != 512:
            blockers.append("core_generator_request_cap_not_512")

        if getattr(
            module,
            "MAX_CANDIDATES_GLOBAL",
            None,
        ) != 98816:
            blockers.append("core_generator_global_cap_not_98816")

        if getattr(
            module,
            "MAX_UNIQUE_EXPIRIES_PER_REQUEST",
            None,
        ) != 10:
            blockers.append("core_generator_expiry_cap_not_10")

        if getattr(
            module,
            "MAX_STRIKES_PER_RIGHT_PER_EXPIRY",
            None,
        ) != 24:
            blockers.append("core_generator_strike_cap_not_24")

    evidence_core_sha = (
        manifest.get("prospective_core", {})
        .get("sha256")
    )

    actual_core_sha = sha256_file(core_path)

    if evidence_core_sha != actual_core_sha:
        blockers.append(
            "core_generator_sha_mismatch:"
            f"{evidence_core_sha}!={actual_core_sha}"
        )

    return v1433, v1434, manifest, module, blockers


def make_record(
    repo: Path,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    core_path = repo / CORE_GENERATOR_REL
    v1433_path = repo / V1433_REL
    v1434_result_path = repo / V1434_RESULT_REL
    v1434_manifest_path = repo / V1434_MANIFEST_REL

    synthetic = manifest.get("synthetic_validation") or {}

    return {
        "runtime_version": VERSION,
        "decision": DECISION,
        "status": SUBLAYER_STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "decision_date": "2026-08-27",
        "prospective_core_authority": {
            "path": str(core_path.resolve()),
            "sha256": sha256_file(core_path),
            "module":
                "signalforge.engines.construction.bounded_candidate_generator",
            "generator_version":
                "1.0.434",
            "self_validation_blocker_count":
                0,
        },
        "core_capabilities": {
            "operator_count":
                16,
            "operator_implementation_count":
                16,
            "contract_normalization":
                True,
            "five_horizon_forecast_bundle":
                True,
            "forecast_conditioned_expiry_pool":
                True,
            "ordered_multi_time_expiry_pairs":
                True,
            "atm_move_delta_strike_pool":
                True,
            "lazy_operator_iterators":
                True,
            "round_robin_operator_coverage":
                True,
            "candidate_grammar_validation":
                True,
        },
        "hard_limits": {
            "max_expiry_anchors_per_horizon":
                2,
            "max_unique_expiries_per_request":
                10,
            "max_ordered_expiry_pairs_per_request":
                10,
            "max_strikes_per_right_per_expiry":
                24,
            "max_partner_strikes_per_anchor":
                4,
            "max_candidates_per_operator_per_request":
                64,
            "max_candidates_per_request":
                512,
            "max_candidates_global":
                98816,
        },
        "synthetic_acceptance": {
            "status":
                "COMPLETE_ACCEPTED",
            "live_current_universe_used":
                False,
            "raw_contract_count":
                synthetic.get("raw_contract_count"),
            "selected_expiry_dtes":
                synthetic.get("selected_expiry_dtes"),
            "ordered_expiry_pair_count":
                synthetic.get("ordered_expiry_pair_count"),
            "max_strike_pool_size":
                synthetic.get("max_strike_pool_size"),
            "candidate_count":
                synthetic.get("candidate_count"),
            "operator_coverage_count":
                synthetic.get("operator_coverage_count"),
            "operator_candidate_counts":
                synthetic.get("operator_candidate_counts"),
            "round_robin_first_round_coverage_proven":
                synthetic.get(
                    "round_robin_first_round_coverage_proven"
                ),
            "grammar_violation_count":
                synthetic.get("grammar_violation_count"),
            "duplicate_candidate_key_count":
                synthetic.get("duplicate_candidate_key_count"),
        },
        "governance": {
            "forecast_role":
                "QUANTITATIVE_SEARCH_AUTHORITY",
            "opportunity_adapter_pending":
                True,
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
            "generate_then_truncate":
                False,
            "lazy_generation":
                True,
            "final_economic_ranking_performed":
                False,
        },
        "remaining_work": {
            "frozen_v1546_validator_binding":
                False,
            "live_single_request_canary_executed":
                False,
            "live_193_request_generation_executed":
                False,
            "live_candidate_generation_authorized":
                False,
            "forecast_conditioned_candidate_valuation_started":
                False,
            "construction_layer_close_authorized":
                False,
            "execution_fill_advance_authorized":
                False,
        },
        "stage_model": {
            "granular_04_stage_model":
                True,
            "single_overall_construction_stage_exists":
                False,
            "existing_stage_records_mutated":
                False,
            "existing_stage_statuses_preserved":
                True,
        },
        "evidence": {
            "v1433_topology_registry_closure": {
                "path":
                    str(v1433_path.resolve()),
                "sha256":
                    sha256_file(v1433_path),
            },
            "v1434_generator_result": {
                "path":
                    str(v1434_result_path.resolve()),
                "sha256":
                    sha256_file(v1434_result_path),
            },
            "v1434_generator_manifest": {
                "path":
                    str(v1434_manifest_path.resolve()),
                "sha256":
                    sha256_file(v1434_manifest_path),
            },
            "core_bounded_candidate_generator": {
                "path":
                    str(core_path.resolve()),
                "sha256":
                    sha256_file(core_path),
            },
        },
        "advance_control": {
            "generator_core_downstream_advance_authorized":
                True,
            "live_candidate_generation_authorized":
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
    counts = (
        record["synthetic_acceptance"]
        ["operator_candidate_counts"]
        or {}
    )

    operator_lines = "\n".join(
        f"- `{operator_id}`: {counts.get(operator_id)} synthetic candidates"
        for operator_id in EXPECTED_OPERATORS
    )

    return f"""# Forecast-Conditioned Bounded Candidate-Generator Core Closure

Status: **{SUBLAYER_STATUS}**

Decision: `{DECISION}`

Overall Construction/Search rebuild remains **{REBUILD_STATUS}**.

## Prospective core authority

`src/signalforge/engines/construction/bounded_candidate_generator.py`

The installed module imports successfully and its `validate_core_contract()` returns zero blockers.

## Accepted generator capabilities

The core consumes the accepted five-horizon Forecast bundle and normalized option contracts, builds bounded actual-expiry and strike pools, and emits candidates lazily through all 16 accepted Construction-native topology operators.

Hard limits remain:
- 2 expiry anchors per Forecast horizon.
- 10 unique expiries per request.
- 10 ordered multi-time expiry pairs.
- 24 strikes per right per expiry.
- 4 partner strikes per anchor.
- 64 candidates per operator per request.
- 512 candidates per request.
- 98,816 candidates globally.

## Synthetic acceptance

Synthetic live-data usage: **False**.

The self-test emitted **512** candidates with full **16-operator** coverage, zero grammar violations, and zero duplicate candidate keys. Round-robin first-round coverage was proven.

Synthetic operator counts:

{operator_lines}

## Authority exclusions

Strategy Family Eligibility has no authority. Old Stage04 strategy mapping is not used. Historical expectancy is not a search input or primary live ranker. Full Cartesian generation and generate-then-truncate remain forbidden.

## Stage-model preservation

The granular `04a...04k` workflow records and statuses are preserved exactly. This is a workflow-level rebuild checkpoint and does not repurpose any historical stage record.

## Still not authorized

The generator is not yet bound to the frozen v1.5.46 validators. No current-date one-request canary or 193-request live generation has run. Live candidate generation remains unauthorized. Forecast-conditioned economic valuation and Execution/Fill remain downstream.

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

    missing = [
        str(path)
        for path in workflow_paths.values()
        if not path.is_file()
    ]

    if missing:
        raise RuntimeError(
            "required workflow/current authority missing: "
            + "; ".join(missing)
        )

    _, _, manifest, _, blockers = validate_inputs(
        repo
    )

    if blockers:
        raise RuntimeError(
            "v1435 evidence/core preflight blocked: "
            + "; ".join(blockers)
        )

    live_status_path = (
        workflow_paths["signalforge_current_stage_status.json"]
    )
    live_status = read_json(live_status_path)

    if not isinstance(live_status, dict):
        raise RuntimeError(
            "live stage-status root is not an object"
        )

    required_prior_key = (
        "construction_native_topology_operator_registry_closure_v1433"
    )

    if required_prior_key not in live_status:
        raise RuntimeError(
            "live workflow missing v1433 topology-registry closure record"
        )

    if (
        live_status[required_prior_key].get("status")
        != "COMPLETE_ACCEPTED"
    ):
        raise RuntimeError(
            "live v1433 topology-registry closure is not COMPLETE_ACCEPTED"
        )

    if RECORD_KEY in live_status:
        raise RuntimeError(
            "v1435 closure already present in live stage-status authority"
        )

    original_status_stages = stage_snapshot(
        live_status
    )

    closure_doc_live = (
        workflow
        / CLOSURE_DOC_NAME
    )

    if closure_doc_live.exists():
        raise RuntimeError(
            f"v1435 closure document already exists: {closure_doc_live}"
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
                f"partial v1435 marker already present in {name}"
            )

    record = make_record(
        repo,
        manifest,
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
        / "workflow_current_pre_v1435_backup"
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
        "Forecast-conditioned bounded candidate-generator core closure — v1.0.435",
        (
            f"`{DECISION}`\n\n"
            "The prospective bounded candidate-generator core is documented "
            "COMPLETE_ACCEPTED after synthetic self-validation. The installed "
            "`bounded_candidate_generator.py` is workflow-bound by hash. "
            "All granular `04a...04k` stages and statuses remain unchanged.\n\n"
            "Overall Construction/Search remains ACTIVE_UPDATE. Live candidate "
            "generation is not yet authorized.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1435 — bounded candidate-generator core COMPLETE_ACCEPTED",
        (
            "- Accept `src/signalforge/engines/construction/"
            "bounded_candidate_generator.py` as the prospective bounded "
            "Construction/Search generator core.\n"
            "- Accept synthetic validation at 512 candidates, 16/16 operator "
            "coverage, 32/operator, zero grammar violations, and zero duplicate "
            "candidate keys.\n"
            "- Preserve the hard limits: 10 expiries/request, 10 ordered "
            "multi-time pairs, 24 strikes/right/expiry, 4 partner strikes/anchor, "
            "64 candidates/operator/request, 512/request, and 98,816 globally.\n"
            "- Keep Strategy Family Eligibility, old Stage04 strategy mapping, "
            "historical expectancy search input, full Cartesian generation, and "
            "generate-then-truncate unauthorized.\n"
            "- Preserve all existing granular 04-stage records/statuses unchanged.\n"
            "- Do not authorize live candidate generation yet. Next bind the core "
            "to the frozen v1.5.46 validators."
        ),
    )

    closure_doc = staging / CLOSURE_DOC_NAME
    closure_doc.write_text(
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

        if RECORD_KEY in obj:
            raise RuntimeError(
                f"v1435 record already present in {name}"
            )

        original_stages = copy.deepcopy(
            obj.get("stages")
        )

        obj[RECORD_KEY] = copy.deepcopy(
            record
        )

        if obj.get("stages") != original_stages:
            raise RuntimeError(
                f"stages mutated while staging v1435: {name}"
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
            "v1435 record already present in workflow lock"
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
        "existing_stage_records_mutated"
    ] = False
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
        staging / "signalforge_current_stage_status.json"
    )
    staged_record = staged_status.get(
        RECORD_KEY
    )

    if not isinstance(staged_record, dict):
        raise RuntimeError(
            "staged v1435 record missing from stage-status authority"
        )

    if staged_record.get("status") != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1435 status is not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged Construction/Search rebuild status is not ACTIVE_UPDATE"
        )

    if staged_record.get(
        "remaining_work", {}
    ).get("frozen_v1546_validator_binding") is not False:
        raise RuntimeError(
            "staged v1435 unexpectedly claims validator binding"
        )

    if staged_record.get(
        "advance_control", {}
    ).get("live_candidate_generation_authorized") is not False:
        raise RuntimeError(
            "staged v1435 unexpectedly authorizes live generation"
        )

    if stage_snapshot(
        staged_status
    ) != original_status_stages:
        raise RuntimeError(
            "staged v1435 changed live stages[]; forbidden"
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
                name + ".v1435.tmp"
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
                    name + ".v1435.rollback.tmp"
                )
                shutil.copy2(
                    source,
                    tmp,
                )
                os.replace(
                    tmp,
                    destination,
                )

        if closure_doc_live.exists():
            closure_doc_live.unlink()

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
    ) != original_status_stages:
        raise RuntimeError(
            "live v1435 promotion changed stages[]"
        )

    result = {
        "artifact_type":
            "signalforge_bounded_candidate_generator_core_workflow_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "bounded_candidate_generator_core_status":
            SUBLAYER_STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "prospective_core_generator_installed":
            True,
        "prospective_core_generator_path":
            str(
                (
                    repo
                    / CORE_GENERATOR_REL
                ).resolve()
            ),
        "prospective_core_generator_sha256":
            sha256_file(
                repo
                / CORE_GENERATOR_REL
            ),
        "operator_count":
            16,
        "operator_implementation_count":
            16,
        "synthetic_validation_status":
            "COMPLETE_ACCEPTED",
        "synthetic_candidate_count":
            512,
        "synthetic_operator_coverage_count":
            16,
        "synthetic_candidates_per_operator":
            32,
        "synthetic_grammar_violation_count":
            0,
        "synthetic_duplicate_candidate_key_count":
            0,
        "round_robin_first_round_coverage_proven":
            True,
        "hard_numeric_search_caps_bound":
            True,
        "strategy_family_eligibility_authority":
            False,
        "old_stage04_strategy_mapping_used":
            False,
        "historical_expectancy_search_input":
            False,
        "full_cartesian_materialization":
            False,
        "frozen_v1546_validator_binding":
            False,
        "live_single_request_canary_executed":
            False,
        "live_193_request_generation_executed":
            False,
        "live_candidate_generation_authorized":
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
                closure_doc_live.resolve()
            ),
        "workflow_authority_sha256":
            promoted_hashes,
        "blocker_count":
            0,
        "blockers":
            [],
        "generator_core_downstream_advance_authorized":
            True,
        "construction_layer_close_authorized":
            False,
        "next_gate":
            NEXT_GATE,
    }

    result_path = (
        out_dir
        / "bounded_candidate_generator_core_workflow_closure_result_v1435.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Bounded candidate-generator core workflow closure "
        "v1.0.435 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        "bounded_candidate_generator_core_status:"
        f"{SUBLAYER_STATUS}"
    )
    print(
        "construction_search_rebuild_overall_status:"
        f"{REBUILD_STATUS}"
    )
    print("prospective_core_generator_installed:True")
    print(
        f"prospective_core_generator_path:  "
        f"{repo / CORE_GENERATOR_REL}"
    )
    print("operator_count:                   16")
    print("operator_implementation_count:    16")
    print("synthetic_validation_status:      COMPLETE_ACCEPTED")
    print("synthetic_candidate_count:        512")
    print("synthetic_operator_coverage_count:16")
    print("synthetic_candidates_per_operator:32")
    print("synthetic_grammar_violation_count:0")
    print("synthetic_duplicate_candidate_key_count:0")
    print("round_robin_first_round_coverage_proven:True")
    print("hard_numeric_search_caps_bound:   True")
    print("strategy_family_eligibility_authority:False")
    print("old_stage04_strategy_mapping_used:False")
    print("historical_expectancy_search_input:False")
    print("full_cartesian_materialization:   False")
    print("frozen_v1546_validator_binding:   False")
    print("live_single_request_canary_executed:False")
    print("live_193_request_generation_executed:False")
    print("live_candidate_generation_authorized:False")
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
        f"{closure_doc_live}"
    )
    print("blocker_count:                     0")
    print(
        "generator_core_downstream_advance_authorized:True"
    )
    print(
        "construction_layer_close_authorized:False"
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
    raise SystemExit(main())
