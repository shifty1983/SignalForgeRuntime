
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

VERSION = "1.0.425"

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_construction_search_rebuild_foundation_closure_v1425"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

EVIDENCE = {
    "v1412_request_contract": Path(
        "artifacts/current_run/"
        "06_bounded_construction_search_request_contract_exact_rebind_v1412/"
        "bounded_construction_search_request_contract_exact_rebind_v1412.json"
    ),
    "v1413_request_envelopes": Path(
        "artifacts/current_run/"
        "06_materialize_193_construction_search_request_envelopes_v1413/"
        "materialize_193_construction_search_request_envelopes_result_v1413.json"
    ),
    "v1420_old_population_attribution": Path(
        "artifacts/current_run/"
        "06_stage05_104940_symbol_subset_attribution_v1420/"
        "stage05_104940_symbol_subset_attribution_result_v1420.json"
    ),
    "v1421_full_universe_binding": Path(
        "artifacts/current_run/"
        "06_bind_full_v1120_contract_universe_to_193_requests_v1421/"
        "bind_full_v1120_contract_universe_to_193_requests_result_v1421.json"
    ),
    "v1422_search_dimensions": Path(
        "artifacts/current_run/"
        "06_profile_full_v1120_and_bind_search_dimensions_v1422/"
        "profile_full_v1120_and_bind_search_dimensions_result_v1422.json"
    ),
    "v1424_stage_model_reconciliation": Path(
        "artifacts/current_run/"
        "06_construction_stage_status_exact_binding_reconciliation_v1424/"
        "construction_stage_status_exact_binding_reconciliation_result_v1424.json"
    ),
}

DECISION = "CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_DOCUMENTED_COMPLETE_ACCEPTED"
FOUNDATION_STATUS = "COMPLETE_ACCEPTED"
CONSTRUCTION_REBUILD_STATUS = "ACTIVE_UPDATE"
NEXT_GATE = "DECLARE_PRESPECIFIED_HARD_SEARCH_CAP_POLICY_FROM_V1422_DISTRIBUTIONS"

CLOSURE_DOC_NAME = "CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_CLOSURE.md"
RECORD_KEY = "construction_search_rebuild_foundation_closure_v1425"

OLD_PATH_STAGE_IDS = {
    "04d_registry_bounded_topology",
    "04e_validator_bound_construction",
    "04g_horizon_repricing_capability",
    "04j_structure_valuation",
    "04k_candidate_retention",
}

FOUNDATION_COMPATIBLE_STAGE_IDS = {
    "04a_current_option_chain",
    "04b_structure_search_request",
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
            f"workflow documentation already contains v1425 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"

    path.write_text(
        text,
        encoding="utf-8",
        newline="\n",
    )


def stage_inventory(stage_doc: dict[str, Any]) -> list[dict[str, Any]]:
    stages = stage_doc.get("stages")
    out = []

    if isinstance(stages, list):
        for idx, item in enumerate(stages):
            if not isinstance(item, dict):
                continue

            stage_id = item.get("stage_id")
            name = item.get("name")
            status = item.get("status")
            role = item.get("runtime_role")

            if (
                isinstance(stage_id, str)
                and stage_id.startswith("04")
            ):
                out.append({
                    "path": f"stages[{idx}]",
                    "index": idx,
                    "stage_id": stage_id,
                    "name": name,
                    "status": status,
                    "runtime_role": role,
                })

    elif isinstance(stages, dict):
        for key, item in stages.items():
            if not isinstance(item, dict):
                continue

            stage_id = item.get("stage_id")
            name = item.get("name")
            status = item.get("status")
            role = item.get("runtime_role")

            if (
                isinstance(stage_id, str)
                and stage_id.startswith("04")
            ):
                out.append({
                    "path": f"stages.{key}",
                    "index": key,
                    "stage_id": stage_id,
                    "name": name,
                    "status": status,
                    "runtime_role": role,
                })

    return out


def validate_evidence(repo: Path) -> tuple[dict[str, Any], list[str]]:
    blockers = []
    records = {}
    objs = {}

    for key, rel in EVIDENCE.items():
        path = repo / rel

        if not path.is_file():
            blockers.append(
                f"missing_evidence:{key}:{path}"
            )
            continue

        obj = read_json(path)
        objs[key] = obj
        records[key] = {
            "path": str(path.resolve()),
            "sha256": sha256_file(path),
            "is_ready": obj.get("is_ready"),
            "decision": obj.get("decision"),
        }

    if blockers:
        return records, blockers

    checks = [
        (
            objs["v1412_request_contract"].get("is_ready") is True
            and objs["v1412_request_contract"].get("decision")
            == "BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACTLY_REBOUND_ACCEPTED",
            "v1412_request_contract_not_accepted",
        ),
        (
            objs["v1413_request_envelopes"].get("is_ready") is True
            and objs["v1413_request_envelopes"].get("decision")
            == "CONSTRUCTION_SEARCH_193_REQUEST_ENVELOPES_MATERIALIZED_ACCEPTED",
            "v1413_request_envelopes_not_accepted",
        ),
        (
            objs["v1420_old_population_attribution"].get("is_ready") is True
            and objs["v1420_old_population_attribution"].get("decision")
            == "STAGE05_104940_COUNT_EXACTLY_ATTRIBUTED_TO_36_SYMBOL_STAGE04_SUBSET",
            "v1420_old_population_attribution_not_accepted",
        ),
        (
            objs["v1420_old_population_attribution"].get(
                "stage04_36_symbol_subset_identity_proven"
            ) is True
            and objs["v1420_old_population_attribution"].get(
                "reuse_104940_in_new_construction_authorized"
            ) is False,
            "v1420_old_population_retirement_not_proven",
        ),
        (
            objs["v1421_full_universe_binding"].get("is_ready") is True
            and objs["v1421_full_universe_binding"].get("decision")
            == "FULL_V1120_168416_CONTRACT_UNIVERSE_BOUND_TO_193_REQUESTS_ACCEPTED",
            "v1421_full_universe_not_accepted",
        ),
        (
            objs["v1421_full_universe_binding"].get("contract_rows") == 168416
            and objs["v1421_full_universe_binding"].get("contract_symbol_count") == 193
            and objs["v1421_full_universe_binding"].get("request_symbol_coverage_count") == 193,
            "v1421_full_universe_cardinality_mismatch",
        ),
        (
            objs["v1422_search_dimensions"].get("is_ready") is True
            and objs["v1422_search_dimensions"].get("decision")
            == "FULL_V1120_PROFILED_AND_FORECAST_CONDITIONED_SEARCH_DIMENSIONS_BOUND_ACCEPTED",
            "v1422_search_dimensions_not_accepted",
        ),
        (
            objs["v1422_search_dimensions"].get("hard_numeric_caps_bound") is False
            and objs["v1422_search_dimensions"].get("structure_enumeration") is False
            and objs["v1422_search_dimensions"].get("candidate_generation") is False,
            "v1422_advanced_beyond_dimension_binding",
        ),
        (
            objs["v1424_stage_model_reconciliation"].get("is_ready") is False
            and objs["v1424_stage_model_reconciliation"].get("decision")
            == "CONSTRUCTION_STAGE_STATUS_EXACT_BINDING_RECONCILIATION_BLOCKED"
            and objs["v1424_stage_model_reconciliation"].get(
                "construction_candidate_count"
            ) == 7,
            "v1424_did_not_prove_granular_stage_model_ambiguity",
        ),
        (
            objs["v1424_stage_model_reconciliation"].get(
                "v1423_partial_promotion_detected"
            ) is False,
            "v1423_partial_promotion_detected_by_v1424",
        ),
    ]

    for ok, blocker in checks:
        if not ok:
            blockers.append(blocker)

    return records, blockers


def make_record(
    evidence_records: dict[str, Any],
    stage04_inventory: list[dict[str, Any]],
) -> dict[str, Any]:
    inventory_by_id = {
        rec["stage_id"]: rec
        for rec in stage04_inventory
    }

    old_path_present = sorted(
        stage_id
        for stage_id in OLD_PATH_STAGE_IDS
        if stage_id in inventory_by_id
    )

    compatible_present = sorted(
        stage_id
        for stage_id in FOUNDATION_COMPATIBLE_STAGE_IDS
        if stage_id in inventory_by_id
    )

    return {
        "runtime_version": VERSION,
        "decision": DECISION,
        "status": FOUNDATION_STATUS,
        "construction_search_rebuild_overall_status":
            CONSTRUCTION_REBUILD_STATUS,
        "decision_date": "2026-08-27",
        "stage_model": {
            "model":
                "GRANULAR_04A_THROUGH_04K_STAGE_SEQUENCE",
            "single_overall_construction_stage_exists":
                False,
            "existing_stage_records_mutated":
                False,
            "existing_stage_statuses_preserved":
                True,
            "stage04_inventory":
                stage04_inventory,
            "foundation_compatible_existing_stage_ids":
                compatible_present,
            "old_path_stage_records_preserved":
                old_path_present,
            "old_path_statuses_are_current_rebuild_authority":
                False,
        },
        "accepted_foundation": {
            "request_contract": {
                "status": "COMPLETE_ACCEPTED",
                "request_unit": "SYMBOL_DECISION_DATE",
                "request_count": 193,
                "horizons": [5, 10, 20, 40, 60],
            },
            "request_envelopes": {
                "status": "COMPLETE_ACCEPTED",
                "request_count": 193,
                "horizon_reference_count": 965,
            },
            "option_contract_universe": {
                "status": "COMPLETE_ACCEPTED",
                "contract_count": 168416,
                "symbol_count": 193,
                "old_104940_population_retired": True,
            },
            "forecast_conditioned_dimensions": {
                "status": "COMPLETE_ACCEPTED",
                "time_expiry": "BOUND",
                "strike": "BOUND",
                "right": "BOUND",
                "forecast_conditioning": "BOUND",
                "opportunity_context": "BOUND",
                "topology_operator": "DEFINED_NOT_ENUMERATED",
            },
        },
        "authority_rules": {
            "forecast_role": "QUANTITATIVE_AUTHORITY",
            "opportunity_role": "CHARACTERIZATION_CONTEXT",
            "strategy_family_eligibility_authority": False,
            "strategy_family_selection_authority": False,
            "old_stage04_symbol_restriction_authorized": False,
            "old_104940_contract_population_authorized": False,
            "old_stage05_cartesian_workflow_authorized": False,
            "historical_expectancy_primary_live_ranker": False,
            "historical_expectancy_positive_negative_filter": False,
            "full_cartesian_structure_materialization": False,
            "repricing_location": "INTERNAL_TO_CONSTRUCTION_SEARCH",
            "calendar_diagonal_multi_time_settlement": True,
        },
        "still_unbound": {
            "hard_numeric_search_caps": True,
            "topology_operator_budget": True,
            "per_request_candidate_budget": True,
            "global_candidate_budget": True,
            "structure_enumeration": True,
            "candidate_generation": True,
            "forecast_conditioned_candidate_valuation": True,
        },
        "advance_control": {
            "foundation_downstream_advance_authorized": True,
            "construction_layer_close_authorized": False,
            "execution_fill_advance_authorized": False,
            "next_gate": NEXT_GATE,
        },
        "evidence": evidence_records,
    }


def closure_markdown(record: dict[str, Any]) -> str:
    inventory_lines = []

    for rec in record["stage_model"]["stage04_inventory"]:
        inventory_lines.append(
            f"- `{rec['stage_id']}` — {rec.get('name')} — "
            f"existing status `{rec.get('status')}`"
        )

    inventory_text = "\n".join(inventory_lines)

    return f"""# Construction/Search Rebuild Foundation Closure

Status: **{FOUNDATION_STATUS}**

Decision: `{DECISION}`

Decision date: **2026-08-27**

The Construction/Search rebuild foundation is **COMPLETE_ACCEPTED**. Overall Construction/Search remains **{CONSTRUCTION_REBUILD_STATUS}**.

## Stage model correction

`workflow/current/signalforge_current_stage_status.json` does not contain one overall Construction record. Construction is represented by a granular `04a...04k` stage sequence. Therefore no existing stage record is relabeled or repurposed by this closure.

Existing 04-stage records are preserved exactly:

{inventory_text}

Existing status on an older Construction record does **not** make that record authoritative for the current rebuild. In particular, the old registry-bounded topology, validator-bound candidate generation, prior repricing-capability check, prior structure-valuation canary, and candidate-retention records remain historical workflow evidence while the replacement path is rebuilt.

## Accepted replacement foundation

- 193 symbol/date Construction/Search requests, each with Forecast horizons 5/10/20/40/60.
- 193 lightweight request envelopes / 965 horizon references.
- Full v1120 option universe: 168,416 unique contracts across all 193 request symbols.
- Old 104,940-contract population retired: it is exactly the population induced by the old 36-symbol Stage04 restriction.
- Search dimensions bound for actual DTE/expiry, strike, call+put right, Forecast conditioning, Opportunity context, and Construction-native topology operators.
- Forecast remains quantitative authority.
- Opportunity remains characterization/context.
- Physical IV/skew/term Forecast outputs remain separate additive physical authority.

## Explicitly not authorized

- Strategy Family Eligibility.
- Old Stage04 symbol restriction.
- Old 104,940-contract population as current authority.
- Old Stage05 Cartesian construction.
- Historical expectancy as primary live ranker or positive/negative eligibility filter.
- Hard numeric search caps.
- Structure enumeration.
- Candidate generation.
- Advance to Execution/Fill.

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

    evidence_records, blockers = validate_evidence(repo)

    if blockers:
        raise RuntimeError(
            "v1425 evidence preflight blocked: "
            + "; ".join(blockers)
        )

    stage_doc = read_json(
        workflow_paths["signalforge_current_stage_status.json"]
    )

    if not isinstance(stage_doc, dict):
        raise RuntimeError(
            "live stage-status root is not an object"
        )

    inventory = stage_inventory(stage_doc)

    if len(inventory) < 7:
        raise RuntimeError(
            "expected granular Construction stage inventory; "
            f"found only {len(inventory)} 04* stages"
        )

    stage_ids = {
        rec["stage_id"]
        for rec in inventory
    }

    required_stage_ids = (
        OLD_PATH_STAGE_IDS
        | FOUNDATION_COMPATIBLE_STAGE_IDS
    )

    missing_stage_ids = sorted(
        required_stage_ids
        - stage_ids
    )

    if missing_stage_ids:
        raise RuntimeError(
            "granular 04-stage model missing expected records: "
            + ",".join(missing_stage_ids)
        )

    # Confirm v1423 never promoted.
    failed_closure_doc = (
        workflow
        / "CONSTRUCTION_SEARCH_FOUNDATION_CLOSURE.md"
    )

    if failed_closure_doc.exists():
        raise RuntimeError(
            "unexpected v1423 closure document present; "
            "manual reconciliation required before v1425"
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

        if "construction_search_foundation_closure_v1423" in text:
            raise RuntimeError(
                f"unexpected v1423 marker promoted in {name}"
            )

    originals = {
        name: snapshot(path)
        for name, path in workflow_paths.items()
    }

    record = make_record(
        evidence_records,
        inventory,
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
        / "workflow_current_pre_v1425_backup"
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
        "Construction/Search rebuild foundation closure — v1.0.425",
        (
            f"`{DECISION}`\n\n"
            "The replacement Construction/Search foundation is documented "
            "COMPLETE_ACCEPTED. The live workflow uses a granular 04a...04k "
            "Construction stage model, so no single existing stage record is "
            "relabelled as the overall Construction layer. Existing stage statuses "
            "are preserved; old-path records are explicitly non-authoritative for "
            "the current rebuild.\n\n"
            f"Overall Construction/Search rebuild status: `{CONSTRUCTION_REBUILD_STATUS}`.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1425 — Construction/Search rebuild foundation COMPLETE_ACCEPTED",
        (
            "- Treat Construction as the existing granular `04a...04k` stage sequence; "
            "do not invent or repurpose a single overall Construction stage record.\n"
            "- Preserve all existing granular stage records and statuses.\n"
            "- Existing accepted legacy Construction records are historical evidence, "
            "not current rebuild authority unless explicitly rebound by the replacement path.\n"
            "- Accept the replacement foundation: 193 requests, 193 envelopes, "
            "168,416 contracts across 193 symbols, and Forecast-conditioned search dimensions.\n"
            "- Retire the old 104,940-contract / 36-symbol population and old Stage04 "
            "symbol restriction.\n"
            "- Keep Strategy Family Eligibility, old Cartesian Stage05, and historical "
            "expectancy live filtering/ranking unauthorized.\n"
            "- Hard numeric caps and candidate generation remain unbound."
        ),
    )

    closure_doc = (
        staging
        / CLOSURE_DOC_NAME
    )

    closure_doc.write_text(
        closure_markdown(record),
        encoding="utf-8",
        newline="\n",
    )

    # Add a top-level rebuild checkpoint to each JSON authority.
    # Existing stages[] is preserved byte-semantically except for whole-file
    # JSON formatting caused by reserialization; no stage record is modified.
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
                f"v1425 record already present in {name}"
            )

        original_stages = copy.deepcopy(
            obj.get("stages")
        )

        obj[RECORD_KEY] = copy.deepcopy(
            record
        )

        if obj.get("stages") != original_stages:
            raise RuntimeError(
                f"existing stages mutated while adding v1425 record: {name}"
            )

        write_json(
            staging / name,
            obj,
        )

    # Lock binds the staged authorities and explicitly records that stages[]
    # was not semantically changed.
    lock_obj = read_json(
        workflow_paths["CURRENT_WORKFLOW.lock.json"]
    )

    if not isinstance(lock_obj, dict):
        raise RuntimeError(
            "CURRENT_WORKFLOW.lock.json root is not object"
        )

    if RECORD_KEY in lock_obj:
        raise RuntimeError(
            "v1425 record already present in lock"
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
    lock_record["workflow_authority_sha256"] = (
        authority_hashes
    )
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

    if staged_status.get(RECORD_KEY, {}).get("status") != FOUNDATION_STATUS:
        raise RuntimeError(
            "staged v1425 foundation status is not COMPLETE_ACCEPTED"
        )

    if (
        staged_status.get(RECORD_KEY, {})
        .get("construction_search_rebuild_overall_status")
        != CONSTRUCTION_REBUILD_STATUS
    ):
        raise RuntimeError(
            "staged Construction rebuild overall status is not ACTIVE_UPDATE"
        )

    if (
        staged_status.get(RECORD_KEY, {})
        .get("advance_control", {})
        .get("execution_fill_advance_authorized")
        is not False
    ):
        raise RuntimeError(
            "staged v1425 unexpectedly authorizes Execution/Fill"
        )

    if (
        staged_status.get(RECORD_KEY, {})
        .get("still_unbound", {})
        .get("hard_numeric_search_caps")
        is not True
    ):
        raise RuntimeError(
            "staged v1425 unexpectedly binds hard search caps"
        )

    # Verify stages[] exact semantic preservation.
    original_status = read_json(
        workflow_paths["signalforge_current_stage_status.json"]
    )

    if staged_status.get("stages") != original_status.get("stages"):
        raise RuntimeError(
            "staged stage-status stages[] changed; v1425 forbids this"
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
            tmp = workflow / (name + ".v1425.tmp")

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
                    name + ".v1425.rollback.tmp"
                )
                shutil.copy2(
                    source,
                    tmp,
                )
                os.replace(
                    tmp,
                    destination,
                )

        new_doc = (
            workflow
            / CLOSURE_DOC_NAME
        )

        if new_doc.exists():
            new_doc.unlink()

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

    # Final semantic verification of stages[] after promotion.
    final_status = read_json(
        workflow
        / "signalforge_current_stage_status.json"
    )

    if final_status.get("stages") != original_status.get("stages"):
        raise RuntimeError(
            "live stage-status stages[] changed after v1425 promotion"
        )

    result = {
        "artifact_type":
            "signalforge_construction_search_rebuild_foundation_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "foundation_status":
            FOUNDATION_STATUS,
        "construction_search_rebuild_overall_status":
            CONSTRUCTION_REBUILD_STATUS,
        "granular_04_stage_model":
            True,
        "single_overall_construction_stage_exists":
            False,
        "existing_stage_record_count":
            len(inventory),
        "existing_stage_records_mutated":
            False,
        "existing_stage_statuses_preserved":
            True,
        "request_count":
            193,
        "horizon_reference_count":
            965,
        "contract_count":
            168416,
        "contract_symbol_count":
            193,
        "old_104940_population_retired":
            True,
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_primary_live_ranker":
            False,
        "full_cartesian_structure_materialization":
            False,
        "hard_numeric_search_caps_bound":
            False,
        "structure_enumeration_authorized":
            False,
        "candidate_generation_authorized":
            False,
        "execution_fill_advance_authorized":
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
        "foundation_downstream_advance_authorized":
            True,
        "construction_layer_close_authorized":
            False,
        "next_gate":
            NEXT_GATE,
    }

    result_path = (
        out_dir
        / "construction_search_rebuild_foundation_closure_result_v1425.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Construction/Search rebuild foundation closure "
        "v1.0.425 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        f"foundation_status:                "
        f"{FOUNDATION_STATUS}"
    )
    print(
        "construction_search_rebuild_overall_status:"
        f"{CONSTRUCTION_REBUILD_STATUS}"
    )
    print("granular_04_stage_model:          True")
    print(
        "single_overall_construction_stage_exists:False"
    )
    print(
        f"existing_stage_record_count:      "
        f"{len(inventory)}"
    )
    print("existing_stage_records_mutated:   False")
    print("existing_stage_statuses_preserved:True")
    print("request_count:                    193")
    print("horizon_reference_count:          965")
    print("contract_count:                   168416")
    print("contract_symbol_count:            193")
    print("old_104940_population_retired:    True")
    print(
        "strategy_family_eligibility_authority:False"
    )
    print(
        "historical_expectancy_primary_live_ranker:False"
    )
    print(
        "full_cartesian_structure_materialization:False"
    )
    print("hard_numeric_search_caps_bound:   False")
    print("structure_enumeration_authorized: False")
    print("candidate_generation_authorized:  False")
    print("execution_fill_advance_authorized:False")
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
        "foundation_downstream_advance_authorized:True"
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
