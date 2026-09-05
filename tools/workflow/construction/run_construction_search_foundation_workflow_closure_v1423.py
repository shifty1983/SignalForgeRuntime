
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

VERSION = "1.0.423"

WORKFLOW_REL = Path("workflow/current")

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
}

OUT_REL = Path(
    "artifacts/current_run/"
    "06_construction_search_foundation_workflow_closure_v1423"
)

CLOSURE_DOC_NAME = "CONSTRUCTION_SEARCH_FOUNDATION_CLOSURE.md"

DECISION = "CONSTRUCTION_SEARCH_FOUNDATION_DOCUMENTED_COMPLETE_ACCEPTED"
CONSTRUCTION_STATUS = "ACTIVE_UPDATE"
FOUNDATION_STATUS = "COMPLETE_ACCEPTED"
NEXT_GATE = "DECLARE_PRESPECIFIED_HARD_SEARCH_CAP_POLICY_FROM_V1422_DISTRIBUTIONS"

EXPECTED = {
    "request_count": 193,
    "symbol_count": 193,
    "horizon_rows": 965,
    "contract_count": 168416,
    "forecast_horizons": [5, 10, 20, 40, 60],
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
            f"workflow documentation already contains v1423 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def closure_record(evidence_records: dict[str, Any]) -> dict[str, Any]:
    return {
        "runtime_version": VERSION,
        "decision": DECISION,
        "status": FOUNDATION_STATUS,
        "construction_overall_status": CONSTRUCTION_STATUS,
        "decision_date": "2026-08-27",
        "scope": {
            "request_contract": {
                "status": "COMPLETE_ACCEPTED",
                "request_unit": "SYMBOL_DECISION_DATE",
                "request_count": 193,
                "horizons_per_request": 5,
                "horizons": [5, 10, 20, 40, 60],
            },
            "request_envelope_materialization": {
                "status": "COMPLETE_ACCEPTED",
                "request_count": 193,
                "horizon_reference_count": 965,
            },
            "option_contract_universe_binding": {
                "status": "COMPLETE_ACCEPTED",
                "authority": "v1120_current_option_chain",
                "contract_count": 168416,
                "symbol_count": 193,
                "old_104940_population_retired": True,
            },
            "forecast_conditioned_search_dimensions": {
                "status": "COMPLETE_ACCEPTED",
                "time_expiry": "BOUND",
                "strike": "BOUND",
                "right": "BOUND",
                "forecast_conditioning": "BOUND",
                "opportunity_context": "BOUND",
                "topology_operator": "DEFINED_NOT_ENUMERATED",
            },
        },
        "governance": {
            "strategy_family_eligibility_authority": False,
            "strategy_family_selection_authority": False,
            "old_stage04_symbol_restriction_authorized": False,
            "old_stage05_cartesian_workflow_authorized": False,
            "historical_expectancy_primary_live_ranker": False,
            "historical_expectancy_positive_negative_filter": False,
            "full_cartesian_structure_materialization": False,
            "hard_numeric_search_caps_bound": False,
            "structure_enumeration_authorized": False,
            "candidate_generation_authorized": False,
        },
        "evidence": evidence_records,
        "downstream_advance_authorized": True,
        "next_gate": NEXT_GATE,
    }


def find_construction_stage(stages: Any) -> tuple[Any, str] | None:
    if isinstance(stages, list):
        matches = []

        for idx, item in enumerate(stages):
            if not isinstance(item, dict):
                continue

            labels = []
            for key in ("id", "stage", "name", "stage_id", "key", "title"):
                value = item.get(key)
                if isinstance(value, str):
                    labels.append(value.lower())

            if any("construction" in label for label in labels):
                matches.append((item, f"stages[{idx}]"))

        if len(matches) == 1:
            return matches[0]

        if len(matches) > 1:
            raise RuntimeError(
                "multiple Construction stage entries found in live stage status: "
                + ", ".join(path for _, path in matches)
            )

    elif isinstance(stages, dict):
        matches = []

        for key, item in stages.items():
            if not isinstance(item, dict):
                continue

            labels = [str(key).lower()]
            for field in ("id", "stage", "name", "stage_id", "key", "title"):
                value = item.get(field)
                if isinstance(value, str):
                    labels.append(value.lower())

            if any("construction" in label for label in labels):
                matches.append((item, f"stages.{key}"))

        if len(matches) == 1:
            return matches[0]

        if len(matches) > 1:
            raise RuntimeError(
                "multiple Construction stage entries found in live stage status: "
                + ", ".join(path for _, path in matches)
            )

    return None


def update_stage_status(doc: dict[str, Any], record: dict[str, Any]) -> str:
    stages = doc.get("stages")
    found = find_construction_stage(stages)

    if found is None:
        raise RuntimeError(
            "could not uniquely locate Construction stage under root 'stages'"
        )

    stage, stage_path = found
    prior_status = stage.get("status")

    if prior_status == "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "Construction stage already COMPLETE_ACCEPTED; v1423 expected an active/incomplete layer"
        )

    stage["status"] = CONSTRUCTION_STATUS

    sublayers = stage.get("sublayers")
    if sublayers is None:
        sublayers = {}
        stage["sublayers"] = sublayers

    if not isinstance(sublayers, dict):
        raise RuntimeError(
            f"{stage_path}.sublayers exists but is not an object"
        )

    sublayers["construction_search_foundation"] = {
        "status": FOUNDATION_STATUS,
        "decision": DECISION,
        "decision_date": "2026-08-27",
        "request_count": 193,
        "contract_count": 168416,
        "hard_numeric_search_caps_bound": False,
        "structure_enumeration_authorized": False,
        "next_gate": NEXT_GATE,
    }

    stage["current_gate"] = NEXT_GATE

    return stage_path


def validate_evidence(repo: Path) -> tuple[dict[str, Any], list[str]]:
    blockers = []
    records = {}

    for key, rel in EVIDENCE.items():
        path = repo / rel

        if not path.is_file():
            blockers.append(f"missing_evidence:{key}:{path}")
            continue

        obj = read_json(path)
        records[key] = {
            "path": str(path.resolve()),
            "sha256": sha256_file(path),
            "decision": obj.get("decision"),
            "is_ready": obj.get("is_ready"),
        }

    if blockers:
        return records, blockers

    v1412 = read_json(repo / EVIDENCE["v1412_request_contract"])
    v1413 = read_json(repo / EVIDENCE["v1413_request_envelopes"])
    v1420 = read_json(repo / EVIDENCE["v1420_old_population_attribution"])
    v1421 = read_json(repo / EVIDENCE["v1421_full_universe_binding"])
    v1422 = read_json(repo / EVIDENCE["v1422_search_dimensions"])

    checks = [
        (
            v1412.get("is_ready") is True
            and v1412.get("decision")
            == "BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACTLY_REBOUND_ACCEPTED",
            "v1412_request_contract_not_accepted",
        ),
        (
            v1412.get("request_count") == 193
            and v1412.get("required_horizons") == [5, 10, 20, 40, 60],
            "v1412_request_contract_cardinality_mismatch",
        ),
        (
            v1413.get("is_ready") is True
            and v1413.get("decision")
            == "CONSTRUCTION_SEARCH_193_REQUEST_ENVELOPES_MATERIALIZED_ACCEPTED",
            "v1413_request_envelopes_not_accepted",
        ),
        (
            v1413.get("request_count") == 193
            and v1413.get("horizon_reference_count") == 965,
            "v1413_envelope_cardinality_mismatch",
        ),
        (
            v1420.get("is_ready") is True
            and v1420.get("decision")
            == "STAGE05_104940_COUNT_EXACTLY_ATTRIBUTED_TO_36_SYMBOL_STAGE04_SUBSET",
            "v1420_old_population_attribution_not_accepted",
        ),
        (
            v1420.get("stage04_36_symbol_subset_identity_proven") is True
            and v1420.get("reuse_104940_in_new_construction_authorized") is False,
            "v1420_old_population_retirement_not_proven",
        ),
        (
            v1421.get("is_ready") is True
            and v1421.get("decision")
            == "FULL_V1120_168416_CONTRACT_UNIVERSE_BOUND_TO_193_REQUESTS_ACCEPTED",
            "v1421_full_universe_not_accepted",
        ),
        (
            v1421.get("contract_rows") == 168416
            and v1421.get("unique_contract_count") == 168416
            and v1421.get("contract_symbol_count") == 193
            and v1421.get("request_symbol_coverage_count") == 193,
            "v1421_universe_cardinality_mismatch",
        ),
        (
            v1422.get("is_ready") is True
            and v1422.get("decision")
            == "FULL_V1120_PROFILED_AND_FORECAST_CONDITIONED_SEARCH_DIMENSIONS_BOUND_ACCEPTED",
            "v1422_search_dimensions_not_accepted",
        ),
        (
            v1422.get("time_expiry_dimension_bound") is True
            and v1422.get("strike_dimension_bound") is True
            and v1422.get("right_dimension_bound") is True
            and v1422.get("forecast_conditioning_dimension_bound") is True
            and v1422.get("opportunity_context_dimension_bound") is True,
            "v1422_dimension_binding_incomplete",
        ),
        (
            v1422.get("hard_numeric_caps_bound") is False
            and v1422.get("structure_enumeration") is False
            and v1422.get("candidate_generation") is False,
            "v1422_advanced_beyond_dimension_binding",
        ),
    ]

    for ok, blocker in checks:
        if not ok:
            blockers.append(blocker)

    return records, blockers


def closure_markdown(record: dict[str, Any]) -> str:
    return f"""# Construction/Search Foundation Closure

Status: **{FOUNDATION_STATUS}**

Decision: `{DECISION}`

Decision date: **2026-08-27**

Construction/Search overall remains **{CONSTRUCTION_STATUS}**. This closure accepts the foundation sublayers only; hard numeric search caps, structure enumeration, candidate generation, and valuation are not yet authorized.

## Accepted foundation

The bounded request contract is accepted at one request per symbol/decision date: **193 requests**, each carrying the ordered Forecast horizon bundle **5 / 10 / 20 / 40 / 60 days**.

The request-envelope materialization is accepted at **193 envelopes / 965 horizon references**. Source rows remain referenced rather than duplicated.

The current option-contract universe is the full v1120 authority: **168,416 unique contracts across 193 symbols**, exactly matching the 193 request symbols. The prior **104,940-contract / 36-symbol** population is retired because it is exactly the population induced by the old Stage04 symbol restriction, not a contract-quality reduction.

The search coordinate system is accepted:
- actual available **DTE / expiry** around Forecast horizon anchors;
- **strike** with spot-relative / Forecast-move-relative coordinates where supported;
- **call and put** both remain searchable;
- Forecast is **QUANTITATIVE_AUTHORITY**;
- physical IV/skew/term outputs remain a **separate additive physical surface**;
- Opportunity is **CHARACTERIZATION_CONTEXT** only;
- calendars/diagonals use ordered **front DTE < back DTE** multi-time semantics;
- topology is a **Construction-native operator dimension**, not Strategy Family Eligibility.

## Retired authorities

Strategy Family Eligibility has no live Construction/Search authority. The old Stage04 symbol restriction and old Stage05 Cartesian path are not authorized. Historical expectancy is not a primary live ranker and positive/negative expectancy is not an eligibility filter.

## Still unbound

Hard numeric search caps are not bound. No structure enumeration or candidate generation is authorized. No full Cartesian materialization is authorized.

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
        raise RuntimeError(f"workflow/current missing: {workflow}")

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
            "v1423 evidence preflight blocked: "
            + "; ".join(blockers)
        )

    originals = {
        name: snapshot(path)
        for name, path in workflow_paths.items()
    }

    json_docs = {}

    for name in (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        "CURRENT_WORKFLOW.lock.json",
    ):
        obj = read_json(workflow_paths[name])

        if not isinstance(obj, dict):
            raise RuntimeError(
                f"workflow JSON root is not an object: {workflow_paths[name]}"
            )

        if "construction_search_foundation_closure_v1423" in obj:
            raise RuntimeError(
                f"v1423 closure already present in {workflow_paths[name]}"
            )

        json_docs[name] = obj

    record = closure_record(evidence_records)

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    staging = out_dir / "workflow_current_staging"
    backup = out_dir / "workflow_current_pre_v1423_backup"

    if staging.exists():
        shutil.rmtree(staging)
    if backup.exists():
        shutil.rmtree(backup)

    staging.mkdir(parents=True)
    backup.mkdir(parents=True)

    for name, source in workflow_paths.items():
        shutil.copy2(source, backup / name)
        shutil.copy2(source, staging / name)

    # Markdown documentation.
    append_markdown(
        staging / "README.md",
        "Construction/Search foundation closure — v1.0.423",
        (
            f"`{DECISION}`\n\n"
            "Construction/Search foundation is documented COMPLETE_ACCEPTED. "
            "Overall Construction remains ACTIVE_UPDATE. "
            "The accepted foundation consists of the bounded 193-request contract, "
            "193 request envelopes, the full 168,416-contract / 193-symbol v1120 "
            "option universe, and the Forecast-conditioned search-dimension contract. "
            "Hard numeric caps and candidate generation remain unbound.\n\n"
            f"Next gate: `{NEXT_GATE}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1423 — Construction/Search foundation COMPLETE_ACCEPTED",
        (
            "- Retire the old 104,940-contract population as an artifact of the "
            "old 36-symbol Stage04 restriction.\n"
            "- Bind the full v1120 168,416-contract / 193-symbol universe to the "
            "new 193 Construction/Search requests.\n"
            "- Preserve Forecast as quantitative authority and Opportunity as "
            "characterization/context.\n"
            "- Keep calls and puts searchable; do not pre-eliminate a side from "
            "direction alone.\n"
            "- Use actual available DTE, strike/spot/move coordinates, and "
            "Construction-native topology operators.\n"
            "- Keep Strategy Family Eligibility and the old Cartesian Stage05 path retired.\n"
            "- Do not bind hard numeric search caps or enumerate candidates until "
            "the next accepted gate."
        ),
    )

    closure_doc = staging / CLOSURE_DOC_NAME
    closure_doc.write_text(
        closure_markdown(record),
        encoding="utf-8",
        newline="\n",
    )

    # JSON documentation record.
    for name in (
        "signalforge_current_workflow.json",
        "signalforge_current_provenance_manifest.json",
    ):
        obj = copy.deepcopy(json_docs[name])
        obj["construction_search_foundation_closure_v1423"] = record
        write_json(staging / name, obj)

    # Live stage status receives explicit ACTIVE_UPDATE overall +
    # COMPLETE_ACCEPTED foundation sublayer.
    stage_doc = copy.deepcopy(
        json_docs["signalforge_current_stage_status.json"]
    )
    stage_path = update_stage_status(stage_doc, record)
    stage_doc["construction_search_foundation_closure_v1423"] = record
    write_json(
        staging / "signalforge_current_stage_status.json",
        stage_doc,
    )

    # Lock file is written last conceptually and binds hashes of all other
    # staged workflow/current authorities plus the closure document.
    lock_doc = copy.deepcopy(json_docs["CURRENT_WORKFLOW.lock.json"])
    lock_record = copy.deepcopy(record)

    authority_hashes = {}

    for name in (
        "README.md",
        "DECISIONS.md",
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        CLOSURE_DOC_NAME,
    ):
        authority_hashes[name] = sha256_file(staging / name)

    lock_record["workflow_authority_sha256"] = authority_hashes
    lock_record["construction_stage_status_path"] = stage_path
    lock_record["promoted_utc"] = datetime.now(timezone.utc).isoformat()

    lock_doc["construction_search_foundation_closure_v1423"] = lock_record
    write_json(staging / "CURRENT_WORKFLOW.lock.json", lock_doc)

    # Validate staged state before promotion.
    staged_stage = read_json(
        staging / "signalforge_current_stage_status.json"
    )
    found = find_construction_stage(staged_stage.get("stages"))

    if found is None:
        raise RuntimeError(
            "staged live Construction status binding disappeared"
        )

    construction_stage, confirmed_stage_path = found

    if construction_stage.get("status") != CONSTRUCTION_STATUS:
        raise RuntimeError(
            "staged Construction overall status is not ACTIVE_UPDATE"
        )

    sublayers = construction_stage.get("sublayers") or {}
    foundation = sublayers.get("construction_search_foundation") or {}

    if foundation.get("status") != FOUNDATION_STATUS:
        raise RuntimeError(
            "staged Construction foundation sublayer is not COMPLETE_ACCEPTED"
        )

    if foundation.get("hard_numeric_search_caps_bound") is not False:
        raise RuntimeError(
            "staged foundation unexpectedly binds hard numeric search caps"
        )

    if foundation.get("structure_enumeration_authorized") is not False:
        raise RuntimeError(
            "staged foundation unexpectedly authorizes structure enumeration"
        )

    # Promote with rollback.
    promoted = []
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
            tmp = workflow / (name + ".v1423.tmp")

            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            promoted.append(name)

    except Exception:
        # Restore only pre-existing authorities. The new closure doc did not
        # exist before v1423, so remove it on rollback.
        for name in REQUIRED_WORKFLOW_FILES:
            source = backup / name
            destination = workflow / name

            if source.is_file():
                tmp = workflow / (name + ".v1423.rollback.tmp")
                shutil.copy2(source, tmp)
                os.replace(tmp, destination)

        new_doc = workflow / CLOSURE_DOC_NAME

        if new_doc.exists():
            new_doc.unlink()

        raise

    # Verify exact promoted hashes.
    promoted_hashes = {}

    for name in promotion_order:
        promoted_path = workflow / name
        staged_path = staging / name

        if not promoted_path.is_file():
            raise RuntimeError(
                f"promoted workflow file missing: {promoted_path}"
            )

        if sha256_file(promoted_path) != sha256_file(staged_path):
            raise RuntimeError(
                f"promoted workflow hash mismatch: {name}"
            )

        promoted_hashes[name] = sha256_file(promoted_path)

    result = {
        "artifact_type":
            "signalforge_construction_search_foundation_workflow_closure",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision": DECISION,
        "closed_sublayer_status": FOUNDATION_STATUS,
        "construction_overall_status": CONSTRUCTION_STATUS,
        "construction_stage_status_path": confirmed_stage_path,
        "request_contract_status": "COMPLETE_ACCEPTED",
        "request_envelope_status": "COMPLETE_ACCEPTED",
        "option_contract_universe_status": "COMPLETE_ACCEPTED",
        "search_dimension_contract_status": "COMPLETE_ACCEPTED",
        "request_count": 193,
        "horizon_reference_count": 965,
        "contract_count": 168416,
        "contract_symbol_count": 193,
        "old_104940_population_retired": True,
        "strategy_family_eligibility_authority": False,
        "historical_expectancy_primary_live_ranker": False,
        "full_cartesian_structure_materialization": False,
        "hard_numeric_search_caps_bound": False,
        "structure_enumeration_authorized": False,
        "candidate_generation_authorized": False,
        "workflow_mutation": True,
        "workflow_mutation_mode":
            "STAGED_VALIDATED_ATOMIC_PROMOTION_WITH_ROLLBACK",
        "workflow_files_updated": len(promotion_order),
        "closure_document": str(
            (workflow / CLOSURE_DOC_NAME).resolve()
        ),
        "workflow_authority_sha256": promoted_hashes,
        "backup_directory": str(backup.resolve()),
        "blocker_count": 0,
        "blockers": [],
        "downstream_advance_authorized": True,
        "next_gate": NEXT_GATE,
    }

    result_path = (
        out_dir
        / "construction_search_foundation_workflow_closure_result_v1423.json"
    )
    write_json(result_path, result)

    print(
        "--- Construction/Search foundation workflow closure v1.0.423 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        f"closed_sublayer_status:           {FOUNDATION_STATUS}"
    )
    print(
        f"construction_overall_status:      {CONSTRUCTION_STATUS}"
    )
    print(
        f"construction_stage_status_path:   {confirmed_stage_path}"
    )
    print("request_contract_status:          COMPLETE_ACCEPTED")
    print("request_envelope_status:          COMPLETE_ACCEPTED")
    print("option_contract_universe_status:  COMPLETE_ACCEPTED")
    print("search_dimension_contract_status: COMPLETE_ACCEPTED")
    print("request_count:                    193")
    print("horizon_reference_count:          965")
    print("contract_count:                   168416")
    print("contract_symbol_count:            193")
    print("old_104940_population_retired:    True")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_primary_live_ranker:False")
    print("full_cartesian_structure_materialization:False")
    print("hard_numeric_search_caps_bound:   False")
    print("structure_enumeration_authorized: False")
    print("candidate_generation_authorized:  False")
    print("workflow_mutation:                True")
    print(
        "workflow_mutation_mode:           "
        "STAGED_VALIDATED_ATOMIC_PROMOTION_WITH_ROLLBACK"
    )
    print(
        f"workflow_files_updated:           {len(promotion_order)}"
    )
    print(
        f"closure_document:                 "
        f"{workflow / CLOSURE_DOC_NAME}"
    )
    print("blocker_count:                     0")
    print("downstream_advance_authorized:     True")
    print(f"next_gate:                         {NEXT_GATE}")
    print(f"evidence:                          {result_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
