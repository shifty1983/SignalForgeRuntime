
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

VERSION = "1.0.427"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_construction_search_hard_cap_policy_workflow_closure_v1427"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

V1425_REL = Path(
    "artifacts/current_run/"
    "06_construction_search_rebuild_foundation_closure_v1425/"
    "construction_search_rebuild_foundation_closure_result_v1425.json"
)
V1426_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_prespecified_hard_search_cap_policy_v1426/"
    "prespecified_hard_search_cap_policy_result_v1426.json"
)
V1426_POLICY_REL = Path(
    "artifacts/current_run/"
    "06_prespecified_hard_search_cap_policy_v1426/"
    "prespecified_forecast_conditioned_hard_search_cap_policy_v1426.json"
)

RECORD_KEY = "construction_search_hard_cap_policy_closure_v1427"
CLOSURE_DOC_NAME = "CONSTRUCTION_SEARCH_HARD_CAP_POLICY_CLOSURE.md"

DECISION = "CONSTRUCTION_SEARCH_HARD_CAP_POLICY_DOCUMENTED_COMPLETE_ACCEPTED"
SUBLAYER_STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"
NEXT_GATE = "DEFINE_CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_AND_BUDGET_BINDING"

EXPECTED_CAPS = {
    "max_expiry_anchors_per_horizon": 2,
    "max_unique_expiries_per_request": 10,
    "max_ordered_expiry_pairs_per_request": 10,
    "max_strikes_per_right_per_expiry": 24,
    "max_partner_strikes_per_anchor": 4,
    "max_leg_references_per_request": 480,
    "max_candidates_per_operator_per_request": 64,
    "max_candidates_per_request": 512,
    "max_candidates_global": 98816,
}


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


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def append_markdown(path: Path, heading: str, body: str) -> None:
    text = path.read_text(encoding="utf-8-sig")
    marker = f"## {heading}"

    if marker in text:
        raise RuntimeError(
            f"workflow documentation already contains v1427 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def stage_snapshot(doc: dict[str, Any]) -> Any:
    return copy.deepcopy(doc.get("stages"))


def validate_inputs(
    repo: Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[str]]:
    blockers = []

    v1425_path = repo / V1425_REL
    v1426_result_path = repo / V1426_RESULT_REL
    v1426_policy_path = repo / V1426_POLICY_REL

    for label, path in (
        ("v1425 foundation closure", v1425_path),
        ("v1426 cap result", v1426_result_path),
        ("v1426 cap policy", v1426_policy_path),
    ):
        if not path.is_file():
            blockers.append(f"missing_input:{label}:{path}")

    if blockers:
        return {}, {}, {}, blockers

    v1425 = read_json(v1425_path)
    v1426 = read_json(v1426_result_path)
    policy = read_json(v1426_policy_path)

    checks = [
        (
            v1425.get("is_ready") is True
            and v1425.get("decision")
            == "CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_DOCUMENTED_COMPLETE_ACCEPTED",
            "v1425_foundation_not_accepted",
        ),
        (
            v1425.get("foundation_status") == "COMPLETE_ACCEPTED"
            and v1425.get("construction_search_rebuild_overall_status")
            == "ACTIVE_UPDATE",
            "v1425_foundation_status_mismatch",
        ),
        (
            v1425.get("existing_stage_records_mutated") is False
            and v1425.get("existing_stage_statuses_preserved") is True,
            "v1425_stage_preservation_not_proven",
        ),
        (
            v1426.get("is_ready") is True
            and v1426.get("decision")
            == "PRESPECIFIED_FORECAST_CONDITIONED_HARD_SEARCH_CAP_POLICY_LOCKED_ACCEPTED",
            "v1426_cap_policy_not_accepted",
        ),
        (
            v1426.get("hard_numeric_search_caps_bound") is True
            and v1426.get("cap_policy_documented_in_workflow_current") is False,
            "v1426_cap_documentation_state_mismatch",
        ),
        (
            v1426.get("structure_enumeration") is False
            and v1426.get("candidate_generation") is False,
            "v1426_advanced_beyond_policy_lock",
        ),
        (
            policy.get("status") == "POLICY_LOCKED_ACCEPTED"
            and policy.get("decision")
            == "PRESPECIFIED_FORECAST_CONDITIONED_HARD_SEARCH_CAP_POLICY_LOCKED_ACCEPTED",
            "v1426_policy_file_not_locked_accepted",
        ),
        (
            policy.get("workflow_mutation") is False,
            "v1426_policy_unexpectedly_mutated_workflow",
        ),
    ]

    for ok, blocker in checks:
        if not ok:
            blockers.append(blocker)

    policy_caps = policy.get("hard_caps") or {}

    for key, expected in EXPECTED_CAPS.items():
        if policy_caps.get(key) != expected:
            blockers.append(
                f"v1426_cap_mismatch:{key}:"
                f"{policy_caps.get(key)}!={expected}"
            )

    if policy.get("topology_governance", {}).get(
        "operator_registry_finalized"
    ) is not False:
        blockers.append("v1426_operator_registry_unexpectedly_finalized")

    if policy.get("authority_exclusions", {}).get(
        "strategy_family_eligibility_authority"
    ) is not False:
        blockers.append("v1426_strategy_family_eligibility_authority_not_false")

    return v1425, v1426, policy, blockers


def make_record(
    v1425_path: Path,
    v1426_result_path: Path,
    v1426_policy_path: Path,
    policy: dict[str, Any],
) -> dict[str, Any]:
    return {
        "runtime_version": VERSION,
        "decision": DECISION,
        "status": SUBLAYER_STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "decision_date": "2026-08-27",
        "scope": {
            "hard_search_cap_policy": {
                "status": "COMPLETE_ACCEPTED",
                "policy_authority":
                    str(v1426_policy_path.resolve()),
                "policy_sha256":
                    sha256_file(v1426_policy_path),
            },
            "hard_caps": copy.deepcopy(
                policy.get("hard_caps") or {}
            ),
            "anti_explosion_guards": copy.deepcopy(
                policy.get("anti_explosion_guards") or {}
            ),
            "search_priority_policy": copy.deepcopy(
                policy.get("search_priority_policy") or {}
            ),
        },
        "governance": {
            "search_priority_is_final_live_ranking": False,
            "historical_expectancy_used_for_search_priority": False,
            "strategy_family_eligibility_authority": False,
            "strategy_family_selection_authority": False,
            "old_stage04_symbol_restriction_authorized": False,
            "old_104940_contract_population_authorized": False,
            "old_stage05_cartesian_workflow_authorized": False,
            "full_cartesian_structure_materialization": False,
            "generate_then_truncate_authorized": False,
            "structure_enumeration_authorized": False,
            "candidate_generation_authorized": False,
        },
        "remaining_work": {
            "topology_operator_registry_bound": False,
            "operator_count_hard_cap": None,
            "candidate_generation_started": False,
            "forecast_conditioned_candidate_valuation_started": False,
            "construction_layer_close_authorized": False,
            "execution_fill_advance_authorized": False,
        },
        "stage_model": {
            "granular_04_stage_model": True,
            "single_overall_construction_stage_exists": False,
            "existing_stage_records_mutated": False,
            "existing_stage_statuses_preserved": True,
        },
        "evidence": {
            "v1425_foundation_closure": {
                "path": str(v1425_path.resolve()),
                "sha256": sha256_file(v1425_path),
            },
            "v1426_cap_policy_result": {
                "path": str(v1426_result_path.resolve()),
                "sha256": sha256_file(v1426_result_path),
            },
            "v1426_cap_policy": {
                "path": str(v1426_policy_path.resolve()),
                "sha256": sha256_file(v1426_policy_path),
            },
        },
        "advance_control": {
            "cap_policy_downstream_advance_authorized": True,
            "construction_layer_close_authorized": False,
            "execution_fill_advance_authorized": False,
            "next_gate": NEXT_GATE,
        },
    }


def closure_markdown(record: dict[str, Any]) -> str:
    caps = record["scope"]["hard_caps"]

    return f"""# Construction/Search Hard Search-Cap Policy Closure

Status: **{SUBLAYER_STATUS}**

Decision: `{DECISION}`

Overall Construction/Search rebuild remains **{REBUILD_STATUS}**.

## Accepted hard search budgets

- Maximum expiry anchors per Forecast horizon: **{caps['max_expiry_anchors_per_horizon']}**
- Maximum unique expiries per request: **{caps['max_unique_expiries_per_request']}**
- Maximum ordered multi-time expiry pairs per request: **{caps['max_ordered_expiry_pairs_per_request']}**
- Maximum strikes per right per expiry: **{caps['max_strikes_per_right_per_expiry']}**
- Maximum partner strikes per anchor: **{caps['max_partner_strikes_per_anchor']}**
- Maximum leg references per request: **{caps['max_leg_references_per_request']}**
- Maximum candidates per operator per request: **{caps['max_candidates_per_operator_per_request']}**
- Maximum candidates per request: **{caps['max_candidates_per_request']}**
- Maximum candidates globally: **{caps['max_candidates_global']}**

## Generation governance

Generation must be lazy or streaming. Full Cartesian materialization, all-strike-pair enumeration, all-expiry-pair enumeration, and generate-everything-then-truncate are forbidden. Generation stops when a budget is exhausted.

Search priority is coverage/search scheduling only, not final economic ranking. It may use Forecast-conditioned horizon, move, ATM/delta, and topology coverage. Historical expectancy is not used for search priority. Strategy Family Eligibility has no authority.

## Stage-model preservation

The live workflow remains the granular `04a...04k` stage sequence. This closure does not mutate or reinterpret any existing stage record or stage status. The hard-cap policy is recorded as a workflow-level checkpoint for the replacement Construction/Search rebuild.

## Still not authorized

Topology/operator registry is not yet finalized. Structure enumeration, candidate generation, forecast-conditioned valuation, and advance to Execution/Fill remain unauthorized.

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

    v1425, v1426, policy, blockers = validate_inputs(repo)

    if blockers:
        raise RuntimeError(
            "v1427 evidence preflight blocked: "
            + "; ".join(blockers)
        )

    v1425_path = repo / V1425_REL
    v1426_result_path = repo / V1426_RESULT_REL
    v1426_policy_path = repo / V1426_POLICY_REL

    # Verify the v1425 workflow checkpoint is actually present live.
    live_status = read_json(
        workflow_paths["signalforge_current_stage_status.json"]
    )

    if RECORD_KEY in live_status:
        raise RuntimeError(
            "v1427 closure already present in live stage-status authority"
        )

    if "construction_search_rebuild_foundation_closure_v1425" not in live_status:
        raise RuntimeError(
            "live workflow missing v1425 rebuild-foundation closure record"
        )

    if (
        live_status["construction_search_rebuild_foundation_closure_v1425"]
        .get("status")
        != "COMPLETE_ACCEPTED"
    ):
        raise RuntimeError(
            "live v1425 foundation closure is not COMPLETE_ACCEPTED"
        )

    original_status_stages = stage_snapshot(live_status)

    # No prior partial v1427 promotion.
    new_doc_live = workflow / CLOSURE_DOC_NAME

    if new_doc_live.exists():
        raise RuntimeError(
            f"v1427 closure doc already exists: {new_doc_live}"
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
                f"partial v1427 marker already present in {name}"
            )

    record = make_record(
        v1425_path,
        v1426_result_path,
        v1426_policy_path,
        policy,
    )

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    staging = (
        out_dir
        / "workflow_current_staging"
    )
    backup = (
        out_dir
        / "workflow_current_pre_v1427_backup"
    )

    if staging.exists():
        shutil.rmtree(staging)
    if backup.exists():
        shutil.rmtree(backup)

    staging.mkdir(parents=True)
    backup.mkdir(parents=True)

    for name, source in workflow_paths.items():
        shutil.copy2(source, backup / name)
        shutil.copy2(source, staging / name)

    append_markdown(
        staging / "README.md",
        "Construction/Search hard search-cap policy closure — v1.0.427",
        (
            f"`{DECISION}`\n\n"
            "The hard search-cap policy is documented COMPLETE_ACCEPTED for the "
            "replacement Construction/Search rebuild. Existing granular `04a...04k` "
            "stage records and statuses are preserved exactly. Overall Construction/"
            "Search remains ACTIVE_UPDATE.\n\n"
            "No structure enumeration or candidate generation is authorized by "
            "this closure.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1427 — Construction/Search hard search-cap policy COMPLETE_ACCEPTED",
        (
            "- Accept hard search budgets from v1426: 10 unique expiries/request, "
            "10 ordered multi-time expiry pairs, 24 strikes/right/expiry, 4 partner "
            "strikes/anchor, 480 leg references/request, 64 candidates/operator/"
            "request, 512 candidates/request, and 98,816 globally.\n"
            "- Require lazy/streaming generation and stop when budgets are exhausted.\n"
            "- Forbid all-strike-pair, all-expiry-pair, full-Cartesian, and "
            "generate-everything-then-truncate workflows.\n"
            "- Search scheduling is not final live economic ranking.\n"
            "- Strategy Family Eligibility and historical expectancy remain excluded "
            "from live search authority.\n"
            "- Preserve all existing granular 04-stage records/statuses unchanged.\n"
            "- Next define the Construction-native topology/operator registry; do not "
            "generate candidates yet."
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
        live_obj = read_json(workflow_paths[name])

        if not isinstance(live_obj, dict):
            raise RuntimeError(
                f"workflow JSON root is not object: {name}"
            )

        if RECORD_KEY in live_obj:
            raise RuntimeError(
                f"v1427 record already present in {name}"
            )

        original_stages = copy.deepcopy(
            live_obj.get("stages")
        )

        live_obj[RECORD_KEY] = copy.deepcopy(record)

        if live_obj.get("stages") != original_stages:
            raise RuntimeError(
                f"stages mutated while staging v1427: {name}"
            )

        write_json(
            staging / name,
            live_obj,
        )

    # Bind lock last.
    lock_obj = read_json(
        workflow_paths["CURRENT_WORKFLOW.lock.json"]
    )

    if not isinstance(lock_obj, dict):
        raise RuntimeError(
            "CURRENT_WORKFLOW.lock.json root is not object"
        )

    if RECORD_KEY in lock_obj:
        raise RuntimeError(
            "v1427 record already present in workflow lock"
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

    lock_record = copy.deepcopy(record)
    lock_record["workflow_authority_sha256"] = authority_hashes
    lock_record["existing_stage_records_mutated"] = False
    lock_record["promoted_utc"] = (
        datetime.now(timezone.utc).isoformat()
    )

    lock_obj[RECORD_KEY] = lock_record

    write_json(
        staging / "CURRENT_WORKFLOW.lock.json",
        lock_obj,
    )

    # Staged semantic validation.
    staged_status = read_json(
        staging / "signalforge_current_stage_status.json"
    )

    staged_record = staged_status.get(RECORD_KEY)

    if not isinstance(staged_record, dict):
        raise RuntimeError(
            "staged v1427 record missing from stage-status authority"
        )

    if staged_record.get("status") != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1427 sublayer status is not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged Construction/Search rebuild status is not ACTIVE_UPDATE"
        )

    if staged_record.get(
        "remaining_work", {}
    ).get("topology_operator_registry_bound") is not False:
        raise RuntimeError(
            "staged v1427 unexpectedly binds topology operator registry"
        )

    if staged_record.get(
        "governance", {}
    ).get("structure_enumeration_authorized") is not False:
        raise RuntimeError(
            "staged v1427 unexpectedly authorizes structure enumeration"
        )

    if staged_record.get(
        "governance", {}
    ).get("candidate_generation_authorized") is not False:
        raise RuntimeError(
            "staged v1427 unexpectedly authorizes candidate generation"
        )

    if stage_snapshot(staged_status) != original_status_stages:
        raise RuntimeError(
            "staged v1427 changed live stages[]; forbidden"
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
            tmp = workflow / (name + ".v1427.tmp")

            shutil.copy2(src, tmp)
            os.replace(tmp, dst)

    except Exception:
        for name in REQUIRED_WORKFLOW_FILES:
            source = backup / name
            destination = workflow / name

            if source.is_file():
                tmp = workflow / (
                    name + ".v1427.rollback.tmp"
                )
                shutil.copy2(source, tmp)
                os.replace(tmp, destination)

        if new_doc_live.exists():
            new_doc_live.unlink()

        raise

    promoted_hashes = {}

    for name in promotion_order:
        live = workflow / name
        staged = staging / name

        if not live.is_file():
            raise RuntimeError(
                f"promoted workflow file missing: {live}"
            )

        live_hash = sha256_file(live)
        staged_hash = sha256_file(staged)

        if live_hash != staged_hash:
            raise RuntimeError(
                f"promoted workflow hash mismatch: {name}"
            )

        promoted_hashes[name] = live_hash

    final_status = read_json(
        workflow / "signalforge_current_stage_status.json"
    )

    if stage_snapshot(final_status) != original_status_stages:
        raise RuntimeError(
            "live v1427 promotion changed stages[]"
        )

    result = {
        "artifact_type":
            "signalforge_construction_search_hard_cap_policy_workflow_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "hard_cap_policy_status":
            SUBLAYER_STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "granular_04_stage_model":
            True,
        "existing_stage_records_mutated":
            False,
        "existing_stage_statuses_preserved":
            True,
        "hard_numeric_search_caps_bound":
            True,
        "hard_caps": copy.deepcopy(
            policy.get("hard_caps") or {}
        ),
        "anti_explosion_guards": copy.deepcopy(
            policy.get("anti_explosion_guards") or {}
        ),
        "topology_operator_registry_bound":
            False,
        "operator_count_hard_cap":
            None,
        "structure_enumeration_authorized":
            False,
        "candidate_generation_authorized":
            False,
        "forecast_conditioned_candidate_valuation_started":
            False,
        "execution_fill_advance_authorized":
            False,
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_primary_live_ranker":
            False,
        "full_cartesian_structure_materialization":
            False,
        "workflow_mutation":
            True,
        "workflow_mutation_mode":
            "STAGED_VALIDATED_ATOMIC_PROMOTION_WITH_ROLLBACK",
        "workflow_files_updated":
            len(promotion_order),
        "closure_document":
            str(new_doc_live.resolve()),
        "workflow_authority_sha256":
            promoted_hashes,
        "blocker_count":
            0,
        "blockers":
            [],
        "cap_policy_downstream_advance_authorized":
            True,
        "construction_layer_close_authorized":
            False,
        "next_gate":
            NEXT_GATE,
    }

    result_path = (
        out_dir
        / "construction_search_hard_cap_policy_workflow_closure_result_v1427.json"
    )
    write_json(result_path, result)

    print(
        "--- Construction/Search hard search-cap policy workflow closure "
        "v1.0.427 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        f"hard_cap_policy_status:           "
        f"{SUBLAYER_STATUS}"
    )
    print(
        "construction_search_rebuild_overall_status:"
        f"{REBUILD_STATUS}"
    )
    print("granular_04_stage_model:          True")
    print("existing_stage_records_mutated:   False")
    print("existing_stage_statuses_preserved:True")
    print("hard_numeric_search_caps_bound:   True")
    print("max_expiry_anchors_per_horizon:   2")
    print("max_unique_expiries_per_request:  10")
    print("max_ordered_expiry_pairs_per_request:10")
    print("max_strikes_per_right_per_expiry: 24")
    print("max_partner_strikes_per_anchor:   4")
    print("max_leg_references_per_request:   480")
    print("max_candidates_per_operator_per_request:64")
    print("max_candidates_per_request:       512")
    print("max_candidates_global:            98816")
    print("topology_operator_registry_bound: False")
    print("operator_count_hard_cap:          None")
    print("structure_enumeration_authorized: False")
    print("candidate_generation_authorized:  False")
    print(
        "forecast_conditioned_candidate_valuation_started:False"
    )
    print("execution_fill_advance_authorized:False")
    print("strategy_family_eligibility_authority:False")
    print(
        "historical_expectancy_primary_live_ranker:False"
    )
    print(
        "full_cartesian_structure_materialization:False"
    )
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
        f"{new_doc_live}"
    )
    print("blocker_count:                     0")
    print(
        "cap_policy_downstream_advance_authorized:True"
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
