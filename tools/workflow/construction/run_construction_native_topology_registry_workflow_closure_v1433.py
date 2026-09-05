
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

VERSION = "1.0.433"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_construction_native_topology_registry_workflow_closure_v1433"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

V1427_REL = Path(
    "artifacts/current_run/"
    "06_construction_search_hard_cap_policy_workflow_closure_v1427/"
    "construction_search_hard_cap_policy_workflow_closure_result_v1427.json"
)
V1432_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_construction_native_topology_operator_registry_v1432/"
    "construction_native_topology_operator_registry_result_v1432.json"
)
V1432_REGISTRY_REL = Path(
    "artifacts/current_run/"
    "06_construction_native_topology_operator_registry_v1432/"
    "construction_native_topology_operator_registry_v1432.json"
)
CORE_REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)

RECORD_KEY = "construction_native_topology_operator_registry_closure_v1433"
CLOSURE_DOC_NAME = "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_CLOSURE.md"

DECISION = (
    "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_DOCUMENTED_COMPLETE_ACCEPTED"
)
SUBLAYER_STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"
NEXT_GATE = "BUILD_FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE"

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

EXPECTED_EXCLUSIONS = (
    "short_call",
    "short_put",
    "short_straddle",
    "short_strangle",
)

EXPECTED_MULTI_TIME = (
    "call_calendar",
    "put_calendar",
    "call_diagonal",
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
            f"workflow documentation already contains v1433 marker: {path}"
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


def import_core_registry(repo: Path, core_path: Path):
    src_root = repo / "src"
    src_text = str(src_root)

    if src_text not in sys.path:
        sys.path.insert(0, src_text)

    module_name = (
        "signalforge.engines.construction.search_topology_registry"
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
            "topology registry package import resolved unexpected source: "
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

    v1427_path = repo / V1427_REL
    v1432_result_path = repo / V1432_RESULT_REL
    v1432_registry_path = repo / V1432_REGISTRY_REL
    core_path = repo / CORE_REGISTRY_REL

    for label, path in (
        ("v1427 hard-cap closure", v1427_path),
        ("v1432 topology result", v1432_result_path),
        ("v1432 topology registry evidence", v1432_registry_path),
        ("prospective core topology registry", core_path),
    ):
        if not path.is_file():
            blockers.append(f"missing_input:{label}:{path}")

    if blockers:
        return {}, {}, {}, None, blockers

    v1427 = read_json(v1427_path)
    v1432 = read_json(v1432_result_path)
    registry = read_json(v1432_registry_path)

    if v1427.get("is_ready") is not True:
        blockers.append("v1427_not_ready")

    if v1427.get("decision") != (
        "CONSTRUCTION_SEARCH_HARD_CAP_POLICY_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1427_decision_mismatch")

    if v1427.get("hard_cap_policy_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1427_hard_cap_policy_not_complete_accepted")

    if v1427.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        blockers.append("v1427_rebuild_not_active_update")

    if v1432.get("is_ready") is not True:
        blockers.append("v1432_not_ready")

    if v1432.get("decision") != (
        "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_INSTALLED_VALIDATED_ACCEPTED"
    ):
        blockers.append("v1432_decision_mismatch")

    exact_result_checks = {
        "source_engine_family_count": 20,
        "runtime_membership_verified_count": 20,
        "bounded_operator_count": 16,
        "excluded_source_family_count": 4,
        "unknown_source_family_count": 0,
        "multi_time_operator_count": 4,
        "same_time_operator_count": 12,
        "max_candidates_per_operator_per_request": 64,
        "aggregate_operator_ceiling_before_request_cap": 1024,
        "max_candidates_per_request": 512,
        "max_candidates_global": 98816,
    }

    for key, expected in exact_result_checks.items():
        if v1432.get(key) != expected:
            blockers.append(
                f"v1432_{key}_mismatch:{v1432.get(key)}!={expected}"
            )

    if tuple(v1432.get("operator_ids") or ()) != EXPECTED_OPERATORS:
        blockers.append("v1432_operator_ids_mismatch")

    for key, expected in (
        ("old_stage04_strategy_mapping_used", False),
        ("strategy_family_eligibility_authority", False),
        ("historical_expectancy_scheduler_input", False),
        ("core_registry_installed", True),
        ("workflow_mutation", False),
        ("structure_enumeration", False),
        ("candidate_generation", False),
    ):
        if v1432.get(key) is not expected:
            blockers.append(
                f"v1432_{key}_mismatch:{v1432.get(key)}!={expected}"
            )

    operator_registry = registry.get("operator_registry") or {}
    operators = operator_registry.get("operators") or []
    exclusions = operator_registry.get("excluded_source_families") or []

    registry_ids = tuple(
        str(record.get("operator_id"))
        for record in operators
        if isinstance(record, dict)
    )

    exclusion_ids = tuple(
        str(record.get("source_family_id"))
        for record in exclusions
        if isinstance(record, dict)
    )

    if registry_ids != EXPECTED_OPERATORS:
        blockers.append("v1432_registry_operator_order_mismatch")

    if exclusion_ids != EXPECTED_EXCLUSIONS:
        blockers.append("v1432_registry_exclusion_order_mismatch")

    if operator_registry.get("unknown_source_families") not in ([], ()):
        blockers.append("v1432_registry_has_unknown_source_families")

    multi_time_ids = tuple(
        record.get("operator_id")
        for record in operators
        if isinstance(record, dict)
        and record.get("time_semantics") == "MULTI_TIME"
    )

    if multi_time_ids != EXPECTED_MULTI_TIME:
        blockers.append(
            f"v1432_multi_time_operator_ids_mismatch:{multi_time_ids}"
        )

    for record in operators:
        if not isinstance(record, dict):
            blockers.append("v1432_nonobject_operator_record")
            continue

        operator_id = str(record.get("operator_id") or "")

        if record.get("bounded_risk") is not True:
            blockers.append(f"{operator_id}:not_bounded_risk")

        if record.get("candidate_cap_per_request") != 64:
            blockers.append(f"{operator_id}:operator_cap_not_64")

        if record.get("strategy_family_eligibility_used") is not False:
            blockers.append(
                f"{operator_id}:strategy_family_eligibility_not_false"
            )

        if record.get("historical_expectancy_used") is not False:
            blockers.append(
                f"{operator_id}:historical_expectancy_not_false"
            )

        if operator_id in EXPECTED_MULTI_TIME:
            if record.get("expiry_relation") != "FRONT_DTE_LT_BACK_DTE":
                blockers.append(
                    f"{operator_id}:multi_time_expiry_relation_wrong"
                )

    module = None

    if not blockers:
        try:
            module = import_core_registry(
                repo,
                core_path,
            )
        except Exception as exc:
            blockers.append(
                "core_registry_import_failed:"
                f"{type(exc).__name__}:{exc}"
            )

    if module is not None:
        validation = tuple(
            module.validate_registry()
        )

        if validation:
            blockers.extend(
                "core_registry_validation:" + str(item)
                for item in validation
            )

        if tuple(module.operator_ids()) != EXPECTED_OPERATORS:
            blockers.append("core_registry_operator_ids_mismatch")

        if getattr(
            module,
            "MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST",
            None,
        ) != 64:
            blockers.append("core_registry_operator_cap_not_64")

        if getattr(
            module,
            "MAX_CANDIDATES_PER_REQUEST",
            None,
        ) != 512:
            blockers.append("core_registry_request_cap_not_512")

        if getattr(
            module,
            "MAX_CANDIDATES_GLOBAL",
            None,
        ) != 98816:
            blockers.append("core_registry_global_cap_not_98816")

        core_exclusions = tuple(
            str(record.get("source_family_id"))
            for record in getattr(
                module,
                "EXCLUDED_SOURCE_FAMILIES",
                (),
            )
        )

        if core_exclusions != EXPECTED_EXCLUSIONS:
            blockers.append("core_registry_exclusions_mismatch")

    evidence_core_sha = (
        registry.get("execution_state", {})
        .get("core_registry_sha256")
    )

    actual_core_sha = sha256_file(core_path)

    if evidence_core_sha != actual_core_sha:
        blockers.append(
            "core_registry_sha_mismatch:"
            f"{evidence_core_sha}!={actual_core_sha}"
        )

    return v1427, v1432, registry, module, blockers


def make_record(
    repo: Path,
    v1432: dict[str, Any],
    registry: dict[str, Any],
) -> dict[str, Any]:
    core_path = repo / CORE_REGISTRY_REL
    v1427_path = repo / V1427_REL
    v1432_result_path = repo / V1432_RESULT_REL
    v1432_registry_path = repo / V1432_REGISTRY_REL

    operators = (
        registry.get("operator_registry", {})
        .get("operators", [])
    )
    exclusions = (
        registry.get("operator_registry", {})
        .get("excluded_source_families", [])
    )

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
                "signalforge.engines.construction.search_topology_registry",
            "registry_version":
                "1.0.432",
            "self_validation_blocker_count":
                0,
        },
        "operator_registry": {
            "runtime_source_family_count":
                20,
            "bounded_operator_count":
                16,
            "excluded_unbounded_family_count":
                4,
            "unknown_source_family_count":
                0,
            "same_time_operator_count":
                12,
            "multi_time_operator_count":
                4,
            "operator_ids":
                list(EXPECTED_OPERATORS),
            "excluded_source_families":
                list(EXPECTED_EXCLUSIONS),
            "multi_time_operator_ids":
                list(EXPECTED_MULTI_TIME),
            "multi_time_expiry_relation":
                "FRONT_DTE_LT_BACK_DTE",
        },
        "budget_binding": {
            "max_candidates_per_operator_per_request":
                64,
            "aggregate_operator_ceiling_before_request_cap":
                1024,
            "max_candidates_per_request":
                512,
            "max_candidates_global":
                98816,
            "operator_count_hard_cap":
                None,
            "operator_ceiling_is_reservation":
                False,
            "scheduler":
                "ROUND_ROBIN_COVERAGE_FIRST_THEN_FORECAST_CONDITIONED_PRIORITY",
        },
        "governance": {
            "construction_native_operator_authority":
                True,
            "strategy_family_eligibility_authority":
                False,
            "strategy_family_selection_authority":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "historical_expectancy_scheduler_input":
                False,
            "full_cartesian_structure_materialization":
                False,
            "lazy_or_streaming_generation_required":
                True,
        },
        "remaining_work": {
            "bounded_candidate_generator_core_built":
                False,
            "structure_enumeration_started":
                False,
            "candidate_generation_started":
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
            "v1427_hard_cap_policy_closure": {
                "path":
                    str(v1427_path.resolve()),
                "sha256":
                    sha256_file(v1427_path),
            },
            "v1432_topology_registry_result": {
                "path":
                    str(v1432_result_path.resolve()),
                "sha256":
                    sha256_file(v1432_result_path),
            },
            "v1432_topology_registry": {
                "path":
                    str(v1432_registry_path.resolve()),
                "sha256":
                    sha256_file(v1432_registry_path),
            },
            "core_topology_registry": {
                "path":
                    str(core_path.resolve()),
                "sha256":
                    sha256_file(core_path),
            },
        },
        "advance_control": {
            "topology_registry_downstream_advance_authorized":
                True,
            "structure_enumeration_authorized":
                False,
            "candidate_generation_authorized":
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
    operators = "\n".join(
        f"- `{operator_id}`"
        for operator_id in EXPECTED_OPERATORS
    )
    exclusions = "\n".join(
        f"- `{family_id}` — unbounded risk; excluded"
        for family_id in EXPECTED_EXCLUSIONS
    )

    return f"""# Construction-Native Topology Operator Registry Closure

Status: **{SUBLAYER_STATUS}**

Decision: `{DECISION}`

Overall Construction/Search rebuild remains **{REBUILD_STATUS}**.

## Prospective core authority

`src/signalforge/engines/construction/search_topology_registry.py`

The installed core registry imports successfully and its own `validate_registry()` returns zero blockers.

## Accepted Construction-native operators

{operators}

Total bounded operators: **16**.

The four multi-time operators are `call_calendar`, `put_calendar`, `call_diagonal`, and `put_diagonal`. Their expiry relation is locked to **front DTE < back DTE**.

## Explicit exclusions

{exclusions}

No registered source family remains unknown.

## Budget binding

- **64** candidates/operator/request hard ceiling.
- **512** candidates/request hard ceiling.
- **98,816** global hard ceiling.
- The raw operator ceiling is 16 × 64 = **1,024**, so the 512 request-global budget is authoritative.
- Operator ceilings are not reservations.
- Scheduling is round-robin topology coverage first, then Forecast-conditioned search priority.

## Authority rules

Strategy Family Eligibility has no authority. Old Stage04 strategy mappings are not used. Historical expectancy is not a search scheduler or primary live ranker. Full Cartesian materialization remains forbidden.

## Stage-model preservation

The granular `04a...04k` workflow records and statuses are preserved exactly. This is a workflow-level rebuild checkpoint and does not repurpose any historical Construction stage record.

## Still not authorized

No structure enumeration or candidate generation has started. The next step is to build the prospective bounded candidate-generator core that consumes the accepted request envelopes, full v1120 universe, hard-cap policy, and this topology registry.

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

    _, v1432, registry, _, blockers = validate_inputs(
        repo
    )

    if blockers:
        raise RuntimeError(
            "v1433 evidence/core preflight blocked: "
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

    if (
        "construction_search_hard_cap_policy_closure_v1427"
        not in live_status
    ):
        raise RuntimeError(
            "live workflow missing v1427 hard-cap closure record"
        )

    if (
        live_status[
            "construction_search_hard_cap_policy_closure_v1427"
        ].get("status")
        != "COMPLETE_ACCEPTED"
    ):
        raise RuntimeError(
            "live v1427 hard-cap closure is not COMPLETE_ACCEPTED"
        )

    if RECORD_KEY in live_status:
        raise RuntimeError(
            "v1433 closure already present in live stage-status authority"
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
            f"v1433 closure document already exists: {closure_doc_live}"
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
                f"partial v1433 marker already present in {name}"
            )

    record = make_record(
        repo,
        v1432,
        registry,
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
        / "workflow_current_pre_v1433_backup"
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
        "Construction-native topology operator registry closure — v1.0.433",
        (
            f"`{DECISION}`\n\n"
            "The prospective Construction-native topology operator registry is "
            "documented COMPLETE_ACCEPTED. Sixteen bounded operators are accepted, "
            "four unbounded source families are explicitly excluded, and zero "
            "registered families remain unknown. The installed prospective core "
            "`search_topology_registry.py` is now workflow-bound by hash.\n\n"
            "Overall Construction/Search remains ACTIVE_UPDATE. Candidate generation "
            "has not started.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1433 — Construction-native topology operator registry COMPLETE_ACCEPTED",
        (
            "- Accept 16 bounded Construction-native operators from the live "
            "Construction engine runtime registry.\n"
            "- Explicitly exclude `short_call`, `short_put`, `short_straddle`, "
            "and `short_strangle` under the bounded-risk policy.\n"
            "- Lock calendars and diagonals to multi-time `front DTE < back DTE` "
            "semantics.\n"
            "- Bind the prospective core registry "
            "`src/signalforge/engines/construction/search_topology_registry.py`.\n"
            "- Preserve the 64/operator/request, 512/request, and 98,816 global "
            "candidate ceilings.\n"
            "- Keep Strategy Family Eligibility, old Stage04 strategy mapping, "
            "historical expectancy scheduling, and full Cartesian construction "
            "unauthorized.\n"
            "- Preserve all existing granular 04-stage records/statuses unchanged.\n"
            "- Do not enumerate or generate candidates yet; next build the "
            "prospective bounded candidate-generator core."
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
                f"v1433 record already present in {name}"
            )

        original_stages = copy.deepcopy(
            obj.get("stages")
        )

        obj[RECORD_KEY] = copy.deepcopy(
            record
        )

        if obj.get("stages") != original_stages:
            raise RuntimeError(
                f"stages mutated while staging v1433: {name}"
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
            "v1433 record already present in workflow lock"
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
            "staged v1433 record missing from stage-status authority"
        )

    if staged_record.get("status") != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1433 status is not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged Construction/Search rebuild status is not ACTIVE_UPDATE"
        )

    if staged_record.get(
        "remaining_work", {}
    ).get("candidate_generation_started") is not False:
        raise RuntimeError(
            "staged v1433 unexpectedly starts candidate generation"
        )

    if staged_record.get(
        "advance_control", {}
    ).get("candidate_generation_authorized") is not False:
        raise RuntimeError(
            "staged v1433 unexpectedly authorizes candidate generation"
        )

    if stage_snapshot(
        staged_status
    ) != original_status_stages:
        raise RuntimeError(
            "staged v1433 changed live stages[]; forbidden"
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
                name + ".v1433.tmp"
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
                    name + ".v1433.rollback.tmp"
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
            "live v1433 promotion changed stages[]"
        )

    result = {
        "artifact_type":
            "signalforge_construction_native_topology_operator_registry_workflow_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "topology_operator_registry_status":
            SUBLAYER_STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "prospective_core_registry_installed":
            True,
        "prospective_core_registry_path":
            str(
                (
                    repo
                    / CORE_REGISTRY_REL
                ).resolve()
            ),
        "prospective_core_registry_sha256":
            sha256_file(
                repo
                / CORE_REGISTRY_REL
            ),
        "runtime_source_family_count":
            20,
        "bounded_operator_count":
            16,
        "excluded_unbounded_family_count":
            4,
        "unknown_source_family_count":
            0,
        "multi_time_operator_count":
            4,
        "same_time_operator_count":
            12,
        "max_candidates_per_operator_per_request":
            64,
        "aggregate_operator_ceiling_before_request_cap":
            1024,
        "max_candidates_per_request":
            512,
        "max_candidates_global":
            98816,
        "strategy_family_eligibility_authority":
            False,
        "old_stage04_strategy_mapping_used":
            False,
        "historical_expectancy_scheduler_input":
            False,
        "full_cartesian_structure_materialization":
            False,
        "bounded_candidate_generator_core_built":
            False,
        "structure_enumeration_started":
            False,
        "candidate_generation_started":
            False,
        "candidate_generation_authorized":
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
        "topology_registry_downstream_advance_authorized":
            True,
        "construction_layer_close_authorized":
            False,
        "next_gate":
            NEXT_GATE,
    }

    result_path = (
        out_dir
        / "construction_native_topology_registry_workflow_closure_result_v1433.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Construction-native topology operator registry workflow closure "
        "v1.0.433 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        "topology_operator_registry_status:"
        f"{SUBLAYER_STATUS}"
    )
    print(
        "construction_search_rebuild_overall_status:"
        f"{REBUILD_STATUS}"
    )
    print("prospective_core_registry_installed:True")
    print(
        f"prospective_core_registry_path:   "
        f"{repo / CORE_REGISTRY_REL}"
    )
    print("runtime_source_family_count:      20")
    print("bounded_operator_count:           16")
    print("excluded_unbounded_family_count:  4")
    print("unknown_source_family_count:      0")
    print("multi_time_operator_count:        4")
    print("same_time_operator_count:         12")
    print(
        "max_candidates_per_operator_per_request:64"
    )
    print(
        "aggregate_operator_ceiling_before_request_cap:1024"
    )
    print("max_candidates_per_request:       512")
    print("max_candidates_global:            98816")
    print("strategy_family_eligibility_authority:False")
    print("old_stage04_strategy_mapping_used:False")
    print("historical_expectancy_scheduler_input:False")
    print(
        "full_cartesian_structure_materialization:False"
    )
    print("bounded_candidate_generator_core_built:False")
    print("structure_enumeration_started:    False")
    print("candidate_generation_started:     False")
    print("candidate_generation_authorized:  False")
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
        "topology_registry_downstream_advance_authorized:True"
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
