
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.372"

WORKFLOW_ROOT_REL = Path("workflow/current")
JSON_FILES = [
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
]
DOC_FILES = [
    "README.md",
    "DECISIONS.md",
]
CLOSURE_MD = "FORECAST_HISTORICAL_V148_MATERIALIZATION_CLOSURE.md"

V1358_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "required_forecast_decision_dates_current_scope_v1358.json"
)
V1268_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)
V1369_REL = Path(
    "artifacts/current_run/"
    "04_v148_corrected_completion_reconciliation_v1369/"
    "v148_corrected_completion_reconciliation_v1369.json"
)
V1370_REL = Path(
    "artifacts/current_run/"
    "04_v148_old_partition_write_set_preservation_audit_v1370/"
    "v148_old_partition_write_set_preservation_audit_v1370.json"
)
V1371_REL = Path(
    "artifacts/current_run/"
    "04_v148_reconciled_historical_materialization_validation_v1371/"
    "v148_reconciled_historical_materialization_validation_v1371.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_historical_v148_atomic_workflow_reclosure_v1372"
)

EXPECTED_COUNT = 1313
EXPECTED_LAST = "2026-08-21"
PHYSICAL_LAST = "2026-08-27"
RIGHT_CENSORED = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]
EXPECTED_INSERTION = "2022-01-20"
EXPECTED_ADDITION_COUNT = 31

MARKER_BEGIN = "<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_RECLOSURE_V1372_BEGIN -->"
MARKER_END = "<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_RECLOSURE_V1372_END -->"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json_text(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + f".tmp_v1372_{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def find_date_list(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        for key in (
            "dates",
            "required_dates",
            "required_forecast_decision_dates",
            "target_dates",
        ):
            value = obj.get(key)
            if isinstance(value, list) and value and all(isinstance(x, str) for x in value):
                return value
        for value in obj.values():
            found = find_date_list(value)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = find_date_list(value)
            if found:
                return found
    return []


def must_ready(path: Path, expected_decision: str | None = None) -> dict[str, Any]:
    obj = read_json(path)
    if obj.get("is_ready") is not True:
        raise RuntimeError(f"required evidence not ready: {path}")
    if expected_decision and obj.get("decision") != expected_decision:
        raise RuntimeError(
            f"unexpected decision in {path}: {obj.get('decision')!r}"
        )
    if obj.get("blocker_count", 0) != 0:
        raise RuntimeError(f"required evidence has blockers: {path}")
    return obj


def ensure_hist_block(obj: dict[str, Any], file_name: str) -> dict[str, Any]:
    closures = obj.get("forecast_update_closures")
    if not isinstance(closures, dict):
        raise RuntimeError(
            f"{file_name}: missing dict /forecast_update_closures"
        )
    hist = closures.get("historical_v148_materialization")
    if not isinstance(hist, dict):
        raise RuntimeError(
            f"{file_name}: missing dict "
            "/forecast_update_closures/historical_v148_materialization"
        )
    material = hist.get("materialization")
    if not isinstance(material, dict):
        raise RuntimeError(
            f"{file_name}: missing dict historical_v148_materialization/materialization"
        )
    return hist


def set_if_present(d: dict[str, Any], key: str, value: Any) -> None:
    if key in d:
        d[key] = value


def append_or_replace_marker(text: str, block: str) -> str:
    if MARKER_BEGIN in text and MARKER_END in text:
        start = text.index(MARKER_BEGIN)
        end = text.index(MARKER_END) + len(MARKER_END)
        return text[:start].rstrip() + "\n\n" + block.rstrip() + "\n" + text[end:].lstrip()
    return text.rstrip() + "\n\n" + block.rstrip() + "\n"


def closure_doc(
    authority_path: Path,
    canonical_root: Path,
    v1369_path: Path,
    v1370_path: Path,
    v1371_path: Path,
    first_added: str,
    first_added_index: int,
    last_added: str,
    last_added_index: int,
) -> str:
    return f"""# Forecast Historical v1.4.8 Materialization Closure

**Closure version:** v1.0.372  
**Status:** COMPLETE_ACCEPTED  
**Forecast overall status:** ACTIVE_UPDATE  
**Downstream advance authorized:** False

## Accepted current scope

- Required Forecast decision dates: **{EXPECTED_COUNT}**
- First required date: **2021-06-01**
- Last required/materialized date: **{EXPECTED_LAST}**
- Physical all-date/target edge: **{PHYSICAL_LAST}**
- Right-censored / zero-usable physical target dates:
  - {RIGHT_CENSORED[0]}
  - {RIGHT_CENSORED[1]}
  - {RIGHT_CENSORED[2]}
  - {RIGHT_CENSORED[3]}

## Corrected date-scope change

The previously accepted historical materialization covered 1,282 required dates
through 2026-07-10. The corrected current authority contains 1,313 required dates.

The additive change is exactly 31 dates:

- recovered historical required date: **{EXPECTED_INSERTION}**
- post-2026-07-10 required dates: **30**
- first additive date in corrected authority: **{first_added}** (index {first_added_index}/{EXPECTED_COUNT})
- last additive date in corrected authority: **{last_added}** (index {last_added_index}/{EXPECTED_COUNT})

The old 1,282-date scope is retained only as prior-scope provenance and is not
the current historical materialization authority.

## Current authority chain

- Physical surface/target authority: **v1314**
- Corrected required-date authority: `{authority_path}`
- Canonical historical v1.4.8 materialization root: `{canonical_root}`
- Corrected 1,313-date completion reconciliation: `{v1369_path}`
- Old 1,282 partition preservation proof: `{v1370_path}`
- Final reconciled historical-materialization validation: `{v1371_path}`

## Preservation statement

The interrupted v1363 wrapper did not preserve its intended byte-for-byte
snapshot evidence. Preservation is therefore accepted at the narrower and
accurate level proven by v1370:

**write_set_semantic_preservation**

The old 1,282 accepted partitions were outside the corrected resume write set.
No byte-for-byte snapshot claim is made.

## Acceptance decision

```text
FORECAST_HISTORICAL_V148_MATERIALIZATION
COMPLETE_ACCEPTED

required_date_count = 1313
last_required_date = 2026-08-21
physical_all_date_terminal = 2026-08-27
right_censored = 2026-08-24 through 2026-08-27
historical_forecast_replay_required = False
```

Forecast overall remains **ACTIVE_UPDATE** because physical calibration,
physical output lock, current-date application, and final Forecast closure are
still pending.

No advance to Opportunity/Construction is authorized by this closure.
"""


def doc_marker_block() -> str:
    return f"""{MARKER_BEGIN}
## Forecast historical v1.4.8 materialization — corrected scope reclosed

Historical v1.4.8 materialization is **COMPLETE_ACCEPTED** at the corrected
current scope:

- required Forecast decision dates: **1,313**
- last required/materialized date: **2026-08-21**
- physical all-date edge: **2026-08-27**
- right-censored physical dates: **2026-08-24 through 2026-08-27**
- corrected date authority: **v1358**
- canonical materialization root: **v1268**
- completion reconciliation: **v1369**
- old-partition write-set preservation: **v1370**
- final validation: **v1371**
- byte-for-byte snapshot claim: **False**
- preservation claim: **write_set_semantic_preservation**

The prior 1,282-date / 2026-07-10 scope is historical provenance only and is no
longer the current materialization scope.

Forecast overall remains **ACTIVE_UPDATE**. Downstream advance remains
unauthorized until Forecast calibration and final Forecast closure are accepted.
{MARKER_END}"""


def validate_updated_json(
    obj: dict[str, Any],
    file_name: str,
    first_added: str,
    first_added_index: int,
    last_added: str,
    last_added_index: int,
) -> list[str]:
    errors = []
    try:
        hist = ensure_hist_block(obj, file_name)
    except Exception as exc:
        return [str(exc)]

    material = hist["materialization"]

    if hist.get("status") != "COMPLETE_ACCEPTED":
        errors.append(f"{file_name}: status not COMPLETE_ACCEPTED")
    if hist.get("is_ready") is not True:
        errors.append(f"{file_name}: is_ready not True")
    if hist.get("required_date_count") != EXPECTED_COUNT:
        errors.append(f"{file_name}: required_date_count not 1313")
    if hist.get("last_required_date") != EXPECTED_LAST:
        errors.append(f"{file_name}: last_required_date not 2026-08-21")
    if hist.get("physical_all_date_terminal") != PHYSICAL_LAST:
        errors.append(f"{file_name}: physical_all_date_terminal not 2026-08-27")
    if hist.get("right_censored_dates") != RIGHT_CENSORED:
        errors.append(f"{file_name}: right_censored_dates mismatch")
    if hist.get("downstream_advance_authorized") is not False:
        errors.append(f"{file_name}: downstream advance must remain false")

    if material.get("completed_target_dates") != EXPECTED_COUNT:
        errors.append(f"{file_name}: completed_target_dates not 1313")
    if material.get("last_decision_date") != EXPECTED_LAST:
        errors.append(f"{file_name}: last_decision_date not 2026-08-21")

    first = material.get("first_new_accepted")
    last = material.get("last_new_accepted")

    if not isinstance(first, dict):
        errors.append(f"{file_name}: first_new_accepted missing")
    else:
        if first.get("decision_date") != first_added:
            errors.append(f"{file_name}: first_new_accepted decision date mismatch")
        if first.get("index") != first_added_index:
            errors.append(f"{file_name}: first_new_accepted index mismatch")
        if first.get("total") != EXPECTED_COUNT:
            errors.append(f"{file_name}: first_new_accepted total not 1313")

    if not isinstance(last, dict):
        errors.append(f"{file_name}: last_new_accepted missing")
    else:
        if last.get("decision_date") != last_added:
            errors.append(f"{file_name}: last_new_accepted decision date mismatch")
        if last.get("index") != last_added_index:
            errors.append(f"{file_name}: last_new_accepted index mismatch")
        if last.get("completed") != EXPECTED_COUNT:
            errors.append(f"{file_name}: last_new_accepted completed not 1313")
        if last.get("total") != EXPECTED_COUNT:
            errors.append(f"{file_name}: last_new_accepted total not 1313")

    auth = hist.get("current_authorities")
    if not isinstance(auth, dict):
        errors.append(f"{file_name}: current_authorities missing")
    else:
        for key in (
            "corrected_required_date_authority_v1358",
            "canonical_materialization_root_v1268",
            "completion_reconciliation_v1369",
            "partition_preservation_v1370",
            "final_validation_v1371",
        ):
            if not auth.get(key):
                errors.append(f"{file_name}: authority missing {key}")

    prior = hist.get("superseded_prior_scope")
    if not isinstance(prior, dict):
        errors.append(f"{file_name}: superseded_prior_scope missing")
    else:
        if prior.get("required_date_count") != 1282:
            errors.append(f"{file_name}: prior scope count not 1282")
        if prior.get("last_required_date") != "2026-07-10":
            errors.append(f"{file_name}: prior terminal not 2026-07-10")
        if prior.get("status") != "SUPERSEDED_PRIOR_SCOPE_PROVENANCE":
            errors.append(f"{file_name}: prior scope status incorrect")

    return errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow_root = repo / WORKFLOW_ROOT_REL
    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    authority_path = repo / V1358_REL
    canonical_root = repo / V1268_ROOT_REL
    v1369_path = repo / V1369_REL
    v1370_path = repo / V1370_REL
    v1371_path = repo / V1371_REL

    for label, path in (
        ("v1358 authority", authority_path),
        ("v1369 completion evidence", v1369_path),
        ("v1370 preservation evidence", v1370_path),
        ("v1371 validation evidence", v1371_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    if not canonical_root.is_dir():
        raise RuntimeError(f"v1268 canonical root missing: {canonical_root}")

    must_ready(
        v1369_path,
        "V148_CORRECTED_1313_DATE_MATERIALIZATION_COMPLETION_RECONCILED",
    )
    must_ready(
        v1370_path,
        "OLD_1282_ACCEPTED_PARTITIONS_OUTSIDE_CORRECTED_RESUME_WRITE_SET",
    )
    v1371 = must_ready(
        v1371_path,
        "V148_HISTORICAL_MATERIALIZATION_1313_DATE_SCOPE_VALIDATED_READY_FOR_WORKFLOW_RECLOSURE",
    )

    if v1371.get("required_date_count") != EXPECTED_COUNT:
        raise RuntimeError("v1371 required_date_count is not 1313")
    if v1371.get("last_required_date") != EXPECTED_LAST:
        raise RuntimeError("v1371 last_required_date is not 2026-08-21")
    if v1371.get("old_partition_write_set_preservation_proven") is not True:
        raise RuntimeError("v1371 old partition preservation is not proven")

    authority = read_json(authority_path)
    dates = find_date_list(authority)
    if len(dates) != EXPECTED_COUNT or dates[-1] != EXPECTED_LAST:
        raise RuntimeError("v1358 authority scope mismatch")

    # Determine the exact corrected additive dates relative to prior 1282 authority
    original_authority = repo / (
        "artifacts/current_run/"
        "04_v148_full_history_materialization_design_wide_v1256/"
        "required_forecast_decision_dates_v1256.json"
    )
    if not original_authority.is_file():
        raise RuntimeError(f"original v1256 authority missing: {original_authority}")
    old_dates = find_date_list(read_json(original_authority))
    additions = sorted(set(dates) - set(old_dates))

    if len(additions) != EXPECTED_ADDITION_COUNT:
        raise RuntimeError("corrected additive date count is not 31")
    if additions[0] != EXPECTED_INSERTION:
        raise RuntimeError("first additive date is not 2022-01-20")

    first_added = additions[0]
    last_added = additions[-1]
    first_added_index = dates.index(first_added) + 1
    last_added_index = dates.index(last_added) + 1

    if last_added != EXPECTED_LAST or last_added_index != EXPECTED_COUNT:
        raise RuntimeError("last additive date/index mismatch")

    targets = [workflow_root / x for x in JSON_FILES + DOC_FILES]
    closure_md_path = workflow_root / CLOSURE_MD
    if closure_md_path.exists():
        targets.append(closure_md_path)

    for path in [workflow_root / x for x in JSON_FILES + DOC_FILES]:
        if not path.is_file():
            raise RuntimeError(f"workflow/current required file missing: {path}")

    # Snapshot all files before any mutation.
    originals: dict[Path, bytes] = {}
    for path in targets:
        originals[path] = path.read_bytes()

    backup_dir = out_dir / "pre_reclosure_backup"
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)

    for path, data in originals.items():
        rel = path.relative_to(workflow_root)
        dst = backup_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)

    proposed_json: dict[Path, dict[str, Any]] = {}

    for file_name in JSON_FILES:
        path = workflow_root / file_name
        obj = read_json(path)
        hist = ensure_hist_block(obj, file_name)
        old_hist = copy.deepcopy(hist)
        material = hist["materialization"]

        # Retain explicit prior-scope provenance instead of silently erasing it.
        hist["superseded_prior_scope"] = {
            "status": "SUPERSEDED_PRIOR_SCOPE_PROVENANCE",
            "required_date_count": 1282,
            "last_required_date": "2026-07-10",
            "reason": (
                "superseded by v1358 corrected required-date authority and "
                "v1371 reconciled 1313-date validation"
            ),
            "prior_materialization_snapshot": old_hist.get("materialization"),
        }

        hist["status"] = "COMPLETE_ACCEPTED"
        hist["is_ready"] = True
        hist["decision"] = (
            "FORECAST_HISTORICAL_V148_MATERIALIZATION_1313_DATE_SCOPE_COMPLETE_ACCEPTED"
        )
        hist["closure_version"] = VERSION
        hist["required_date_count"] = EXPECTED_COUNT
        hist["last_required_date"] = EXPECTED_LAST
        hist["physical_all_date_terminal"] = PHYSICAL_LAST
        hist["right_censored_dates"] = RIGHT_CENSORED
        hist["historical_recovered_date"] = EXPECTED_INSERTION
        hist["post_july10_required_addition_count"] = 30
        hist["required_date_addition_count"] = 31
        hist["preservation_claim_type"] = "write_set_semantic_preservation"
        hist["byte_for_byte_snapshot_claim"] = False
        hist["historical_forecast_replay_required"] = False
        hist["downstream_advance_authorized"] = False
        hist["forecast_overall_status"] = "ACTIVE_UPDATE"

        hist["current_authorities"] = {
            "physical_surface_target_authority_v1314": (
                "artifacts/current_run/04_physical_surface_semantic_closure_v1314"
            ),
            "corrected_required_date_authority_v1358": str(authority_path),
            "canonical_materialization_root_v1268": str(canonical_root),
            "completion_reconciliation_v1369": str(v1369_path),
            "partition_preservation_v1370": str(v1370_path),
            "final_validation_v1371": str(v1371_path),
        }

        material["completed_target_dates"] = EXPECTED_COUNT
        set_if_present(material, "remaining_target_dates", 0)
        set_if_present(material, "remaining_target_date_count", 0)
        material["last_decision_date"] = EXPECTED_LAST

        # Rebind "new accepted" semantics to the corrected-scope additive materialization,
        # deriving positions directly from the accepted v1358 authority.
        first = material.get("first_new_accepted")
        if not isinstance(first, dict):
            first = {}
            material["first_new_accepted"] = first
        first["decision_date"] = first_added
        first["index"] = first_added_index
        first["completed"] = first_added_index
        first["total"] = EXPECTED_COUNT

        last = material.get("last_new_accepted")
        if not isinstance(last, dict):
            last = {}
            material["last_new_accepted"] = last
        last["decision_date"] = last_added
        last["index"] = last_added_index
        last["completed"] = EXPECTED_COUNT
        last["total"] = EXPECTED_COUNT

        proposed_json[path] = obj

    marker = doc_marker_block()

    proposed_docs: dict[Path, str] = {}
    for file_name in DOC_FILES:
        path = workflow_root / file_name
        text = path.read_text(encoding="utf-8-sig")
        proposed_docs[path] = append_or_replace_marker(text, marker)

    proposed_closure_doc = closure_doc(
        authority_path,
        canonical_root,
        v1369_path,
        v1370_path,
        v1371_path,
        first_added,
        first_added_index,
        last_added,
        last_added_index,
    )

    # Validate in-memory proposal before writing.
    proposal_errors = []
    for path, obj in proposed_json.items():
        proposal_errors.extend(
            validate_updated_json(
                obj,
                path.name,
                first_added,
                first_added_index,
                last_added,
                last_added_index,
            )
        )

    if proposal_errors:
        raise RuntimeError(
            "in-memory workflow reclosure proposal validation failed:\n"
            + "\n".join(proposal_errors)
        )

    # Atomic per-file writes with complete rollback if any post-write validation fails.
    try:
        for path, obj in proposed_json.items():
            atomic_write(path, write_json_text(obj).encode("utf-8"))

        for path, text in proposed_docs.items():
            atomic_write(path, text.encode("utf-8"))

        atomic_write(closure_md_path, proposed_closure_doc.encode("utf-8"))

        post_errors = []

        for file_name in JSON_FILES:
            path = workflow_root / file_name
            obj = read_json(path)
            post_errors.extend(
                validate_updated_json(
                    obj,
                    file_name,
                    first_added,
                    first_added_index,
                    last_added,
                    last_added_index,
                )
            )

        for file_name in DOC_FILES:
            path = workflow_root / file_name
            text = path.read_text(encoding="utf-8-sig")
            if MARKER_BEGIN not in text or MARKER_END not in text:
                post_errors.append(f"{file_name}: reclosure marker missing")
            if "1,313" not in text or "2026-08-21" not in text:
                post_errors.append(f"{file_name}: corrected scope summary missing")
            if "ACTIVE_UPDATE" not in text:
                post_errors.append(f"{file_name}: Forecast ACTIVE_UPDATE statement missing")

        if not closure_md_path.is_file():
            post_errors.append("closure markdown missing")

        if post_errors:
            raise RuntimeError(
                "post-write workflow validation failed:\n"
                + "\n".join(post_errors)
            )

    except Exception:
        # Restore every file that existed before mutation.
        for path, data in originals.items():
            atomic_write(path, data)
        # Remove newly created closure markdown if it did not exist before.
        if closure_md_path not in originals and closure_md_path.exists():
            closure_md_path.unlink()
        raise

    post_hashes = {
        str(path.relative_to(repo)): sha256_file(path)
        for path in [workflow_root / x for x in JSON_FILES + DOC_FILES] + [closure_md_path]
    }

    pre_hashes = {
        str(path.relative_to(repo)): sha256_bytes(data)
        for path, data in originals.items()
    }

    result = {
        "artifact_type": "signalforge_forecast_historical_v148_atomic_workflow_reclosure",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision": (
            "FORECAST_HISTORICAL_V148_MATERIALIZATION_1313_DATE_SCOPE_"
            "WORKFLOW_RECLOSED_COMPLETE_ACCEPTED"
        ),
        "closed_sublayer_status": "COMPLETE_ACCEPTED",
        "forecast_overall_status": "ACTIVE_UPDATE",
        "downstream_advance_authorized": False,
        "required_date_count": EXPECTED_COUNT,
        "last_required_date": EXPECTED_LAST,
        "physical_all_date_terminal": PHYSICAL_LAST,
        "right_censored_dates": RIGHT_CENSORED,
        "historical_recovered_date": EXPECTED_INSERTION,
        "required_date_addition_count": 31,
        "post_july10_required_addition_count": 30,
        "first_corrected_additive_date": first_added,
        "first_corrected_additive_index": first_added_index,
        "last_corrected_additive_date": last_added,
        "last_corrected_additive_index": last_added_index,
        "preservation_claim_type": "write_set_semantic_preservation",
        "byte_for_byte_snapshot_claim": False,
        "authority_chain": {
            "v1358": str(authority_path),
            "v1268": str(canonical_root),
            "v1369": str(v1369_path),
            "v1370": str(v1370_path),
            "v1371": str(v1371_path),
        },
        "workflow_files_updated": JSON_FILES + DOC_FILES + [CLOSURE_MD],
        "pre_reclosure_backup": str(backup_dir),
        "pre_hashes": pre_hashes,
        "post_hashes": post_hashes,
        "canonical_mutation": False,
        "forecast_source_mutation": False,
        "historical_forecast_replay": False,
        "blocker_count": 0,
        "blockers": [],
        "next_gate": "RESUME_CORRECTED_PHYSICAL_FORECAST_CALIBRATION",
    }

    result_path = out_dir / "forecast_historical_v148_atomic_workflow_reclosure_v1372.json"
    atomic_write(result_path, write_json_text(result).encode("utf-8"))

    print("--- Forecast historical v1.4.8 atomic workflow reclosure v1.0.372 ---")
    print("is_ready:                         True")
    print(f"decision:                         {result['decision']}")
    print("closed_sublayer_status:           COMPLETE_ACCEPTED")
    print("forecast_overall_status:          ACTIVE_UPDATE")
    print("downstream_advance_authorized:    False")
    print(f"required_date_count:              {EXPECTED_COUNT}")
    print(f"last_required_date:               {EXPECTED_LAST}")
    print(f"physical_all_date_terminal:       {PHYSICAL_LAST}")
    print(f"right_censored_dates:             {RIGHT_CENSORED}")
    print(f"first_corrected_additive:         {first_added} index={first_added_index}/{EXPECTED_COUNT}")
    print(f"last_corrected_additive:          {last_added} index={last_added_index}/{EXPECTED_COUNT}")
    print("preservation_claim_type:          write_set_semantic_preservation")
    print("byte_for_byte_snapshot_claim:     False")
    print(f"workflow_files_updated:           {len(result['workflow_files_updated'])}")
    print("canonical_mutation:               False")
    print("forecast_source_mutation:         False")
    print("historical_forecast_replay:       False")
    print("blocker_count:                     0")
    print("next_gate:                         RESUME_CORRECTED_PHYSICAL_FORECAST_CALIBRATION")
    print(f"evidence:                          {result_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
