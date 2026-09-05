
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.400"

WORKFLOW_DIR_REL = Path("workflow/current")

WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

FINAL_DOC_NAME = "FORECAST_LAYER_CLOSURE.md"
FINAL_JSON_KEY = "forecast_layer_closure_v1400"

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_final_layer_workflow_closure_v1400"
)

REQUIRED_SUBLAYER_DECISIONS = (
    "FORECAST_PHYSICAL_SURFACE_TARGET_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",
    "FORECAST_HISTORICAL_V148_MATERIALIZATION_1313_DATE_SCOPE_WORKFLOW_RECLOSED_COMPLETE_ACCEPTED",
    "FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",
)

V1399_REL = Path(
    "artifacts/current_run/"
    "04_forecast_physical_calibration_workflow_closure_v1399/"
    "forecast_physical_calibration_workflow_closure_v1399.json"
)
V1398_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_output_sidecar_validation_v1398/"
    "forecast_2026_08_27_physical_output_sidecar_validation_v1398.json"
)
V1372_SEARCH_ROOT = Path(
    "artifacts/current_run"
)
V1315_SEARCH_ROOT = Path(
    "artifacts/current_run"
)

MARKER_BEGIN = "<!-- SIGNALFORGE_FORECAST_LAYER_V1400_BEGIN -->"
MARKER_END = "<!-- SIGNALFORGE_FORECAST_LAYER_V1400_END -->"

STATUS_KEYS = (
    "status",
    "stage_status",
    "overall_status",
    "forecast_status",
    "forecast_overall_status",
)
IDENTITY_KEYS = (
    "stage",
    "stage_id",
    "stage_name",
    "id",
    "name",
    "slug",
    "key",
)

FORECAST_IDENTITIES = {
    "02_forecast",
    "forecast",
}

ACTIVE_STATUS_VALUES = {
    "ACTIVE_UPDATE",
    "ACTIVE",
    "IN_PROGRESS",
}

FINAL_STATUS = "COMPLETE_ACCEPTED"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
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


def canonical_json(obj: Any) -> str:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def read_text(path: Path) -> str:
    return path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )


def append_marked_section(original: str, body: str) -> str:
    if MARKER_BEGIN in original or MARKER_END in original:
        raise RuntimeError(
            "v1400 final Forecast closure marker already present"
        )

    return (
        original.rstrip()
        + "\n\n"
        + MARKER_BEGIN
        + "\n"
        + body.rstrip()
        + "\n"
        + MARKER_END
        + "\n"
    )


def path_text(parts: tuple[Any, ...]) -> str:
    return ".".join(str(x) for x in parts)


def is_historical_closure_path(path: tuple[Any, ...]) -> bool:
    return any(
        isinstance(part, str)
        and (
            "closure_v13" in part.lower()
            or "closure_v1399" in part.lower()
            or part == FINAL_JSON_KEY
        )
        for part in path
    )


def find_forecast_status_bindings(
    obj: Any,
    path: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:
    """
    Bind only canonical-looking Forecast status locations.

    Supported forms:
      {"02_forecast": "ACTIVE_UPDATE"}

      {"02_forecast": {"status": "ACTIVE_UPDATE", ...}}

      {"stage_id": "02_forecast", "status": "ACTIVE_UPDATE"}
      {"name": "forecast", "stage_status": "ACTIVE_UPDATE"}

    Historical closure blocks are intentionally excluded.
    """
    hits: list[dict[str, Any]] = []

    if isinstance(obj, dict):
        if is_historical_closure_path(path):
            return hits

        # Scalar keyed stage status.
        for key in ("02_forecast", "forecast"):
            if key in obj and isinstance(obj[key], str):
                value = obj[key]
                if value in ACTIVE_STATUS_VALUES or value == FINAL_STATUS:
                    hits.append({
                        "kind": "scalar_stage_key",
                        "path": path + (key,),
                        "current_value": value,
                    })

        # Nested keyed stage object.
        for key in ("02_forecast", "forecast"):
            value = obj.get(key)
            if isinstance(value, dict):
                for status_key in STATUS_KEYS:
                    status_value = value.get(status_key)
                    if (
                        isinstance(status_value, str)
                        and (
                            status_value in ACTIVE_STATUS_VALUES
                            or status_value == FINAL_STATUS
                        )
                    ):
                        hits.append({
                            "kind": "nested_stage_object",
                            "path": path + (key, status_key),
                            "current_value": status_value,
                        })

        # Identity-tagged stage object.
        identity_values = []
        for identity_key in IDENTITY_KEYS:
            value = obj.get(identity_key)
            if isinstance(value, str):
                identity_values.append(value.lower())

        if any(v in FORECAST_IDENTITIES for v in identity_values):
            for status_key in STATUS_KEYS:
                status_value = obj.get(status_key)
                if (
                    isinstance(status_value, str)
                    and (
                        status_value in ACTIVE_STATUS_VALUES
                        or status_value == FINAL_STATUS
                    )
                ):
                    hits.append({
                        "kind": "identity_tagged_stage_object",
                        "path": path + (status_key,),
                        "current_value": status_value,
                    })

        for key, value in obj.items():
            hits.extend(
                find_forecast_status_bindings(
                    value,
                    path + (key,),
                )
            )

    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            hits.extend(
                find_forecast_status_bindings(
                    value,
                    path + (index,),
                )
            )

    # Deduplicate exact path hits.
    dedup = {}
    for hit in hits:
        dedup[hit["path"]] = hit

    return list(dedup.values())


def set_path(obj: Any, path: tuple[Any, ...], value: Any) -> None:
    cur = obj
    for part in path[:-1]:
        cur = cur[part]
    cur[path[-1]] = value


def get_path(obj: Any, path: tuple[Any, ...]) -> Any:
    cur = obj
    for part in path:
        cur = cur[part]
    return cur


def find_decision_evidence(
    repo: Path,
    decision: str,
) -> list[dict[str, Any]]:
    hits = []

    current_run = repo / "artifacts/current_run"
    if not current_run.is_dir():
        return hits

    for path in current_run.rglob("*.json"):
        if path.stat().st_size > 8 * 1024 * 1024:
            continue

        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except Exception:
            continue

        if decision in text:
            hits.append({
                "path": str(path.resolve()),
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
            })

    return hits


def final_payload(
    *,
    sublayer_evidence: dict[str, list[dict[str, Any]]],
    v1399_path: Path,
    v1398_path: Path,
) -> dict[str, Any]:
    return {
        "status": FINAL_STATUS,
        "stage": "02_forecast",
        "decision":
            "FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED",
        "forecast_overall_status":
            FINAL_STATUS,
        "downstream_advance_authorized":
            True,
        "decision_date":
            "2026-08-27",
        "accepted_sublayers": {
            "physical_surface_target": {
                "status": FINAL_STATUS,
                "decision":
                    REQUIRED_SUBLAYER_DECISIONS[0],
            },
            "historical_v148_materialization": {
                "status": FINAL_STATUS,
                "decision":
                    REQUIRED_SUBLAYER_DECISIONS[1],
                "required_date_count":
                    1313,
                "last_required_date":
                    "2026-08-21",
                "physical_all_date_terminal":
                    "2026-08-27",
                "right_censored_dates": [
                    "2026-08-24",
                    "2026-08-25",
                    "2026-08-26",
                    "2026-08-27",
                ],
            },
            "physical_calibration": {
                "status": FINAL_STATUS,
                "decision":
                    REQUIRED_SUBLAYER_DECISIONS[2],
                "calibrated_model_cell_count":
                    0,
                "zero_change_fallback_cell_count":
                    15,
                "live_behavior":
                    "ZERO_CHANGE_FOR_ALL_15_CELLS",
            },
        },
        "current_date_contract": {
            "forecast_authority":
                "frozen_v1.4.8",
            "decision_date":
                "2026-08-27",
            "rows":
                965,
            "symbols":
                193,
            "horizons":
                [5, 10, 20, 40, 60],
            "physical_output_mode":
                "ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE",
            "physical_sidecar_join_coverage":
                "965_OF_965",
            "descriptor_fields_preserved": [
                "forecast.implied_volatility_change",
                "forecast.skew_forecast",
                "forecast.term_structure_forecast",
            ],
        },
        "governance": {
            "strategy_family_eligibility_in_live_path":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "physical_surface_target_reopened":
                False,
            "historical_materialization_reopened":
                False,
            "post_hoc_calibration_tuning":
                False,
            "frozen_v148_forecast_mutated":
                False,
        },
        "evidence": {
            "sublayer_decision_evidence":
                sublayer_evidence,
            "v1399_physical_calibration_workflow_closure": {
                "path": str(v1399_path.resolve()),
                "sha256": sha256_file(v1399_path),
            },
            "v1398_current_date_physical_sidecar_validation": {
                "path": str(v1398_path.resolve()),
                "sha256": sha256_file(v1398_path),
            },
        },
        "next_gate":
            "VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST",
    }


def final_markdown(payload: dict[str, Any]) -> str:
    return f"""# Forecast Layer Closure

Status: **COMPLETE_ACCEPTED**

Decision:
`FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED`

Downstream advance authorized: **True**

## Closed Forecast contract

The Forecast layer is closed for decision date `2026-08-27`.

Accepted sublayers:

1. Physical surface / target semantics — `COMPLETE_ACCEPTED`
2. Corrected historical v1.4.8 materialization — `COMPLETE_ACCEPTED`
3. Physical calibration — `COMPLETE_ACCEPTED`

## Historical authority

The corrected historical materialization authority contains:

- required dates: `1313`
- last required date: `2026-08-21`
- physical all-date terminal: `2026-08-27`
- right-censored physical dates:
  `2026-08-24 / 2026-08-25 / 2026-08-26 / 2026-08-27`

## Physical calibration

The corrected expanding walk-forward OOS comparison selected:

- calibrated model: `0 / 15`
- zero-change fallback: `15 / 15`

This result is accepted as evidence without post-hoc tuning.

The live physical behavior for this Forecast version is:

- `atm_iv_change = 0.0`
- `skew_25delta_iv_change = 0.0`
- `atm_term_slope_change = 0.0`

for horizons `5 / 10 / 20 / 40 / 60`.

## Current-date Forecast

- decision date: `2026-08-27`
- rows: `965`
- symbols: `193`
- horizons: `5 / 10 / 20 / 40 / 60`
- physical sidecar exact join coverage: `965 / 965`

Physical outputs are carried in an additive sidecar. The frozen v1.4.8
Forecast authority is not rewritten.

The following descriptor fields retain their frozen semantics:

- `forecast.implied_volatility_change`
- `forecast.skew_forecast`
- `forecast.term_structure_forecast`

## Governance

The closed Forecast contract does not use Strategy Family Eligibility in the
live path and does not use historical expectancy as the primary live ranker.

The physical surface/target and corrected historical materialization sublayers
remain closed and are not reopened by this closure.

## Advancement

Forecast is now `COMPLETE_ACCEPTED`.

The next gate is:

`VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST`

This authorizes leaving Forecast, but it does not itself alter Opportunity or
resume Construction.
"""


def readme_section() -> str:
    return """## Forecast layer — COMPLETE_ACCEPTED

Forecast is now fully closed and accepted.

- physical surface / target semantics: COMPLETE_ACCEPTED
- corrected historical v1.4.8 materialization: COMPLETE_ACCEPTED
- physical calibration: COMPLETE_ACCEPTED
- current decision date: 2026-08-27
- current Forecast rows: 965
- current Forecast symbols: 193
- physical calibration policy: ZERO_CHANGE_FALLBACK for all 15 cells
- physical output sidecar join coverage: 965/965
- frozen v1.4.8 Forecast mutation: none
- downstream advance authorized: true

Next gate:
`VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST`

See `FORECAST_LAYER_CLOSURE.md`.
"""


def decisions_section() -> str:
    return """## Accepted decision — Forecast layer closure

`FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED`

The Forecast layer is complete and accepted for the current workflow.

The three Forecast sublayers are all closed:
physical surface/targets, corrected historical v1.4.8 materialization, and
physical calibration.

Corrected calibration selected zero-change fallback for all 15 physical cells.
The current-date physical outputs remain a separate additive sidecar and do
not overwrite the frozen v1.4.8 Forecast descriptor fields.

Advancement out of Forecast is now authorized. The next gate is to verify the
existing Opportunity handoff against this closed Forecast contract before any
Construction work resumes.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow_dir = repo / WORKFLOW_DIR_REL

    if not workflow_dir.is_dir():
        raise RuntimeError(
            f"workflow/current missing: {workflow_dir}"
        )

    paths = {
        name: workflow_dir / name
        for name in WORKFLOW_FILES
    }

    for name, path in paths.items():
        if not path.is_file():
            raise RuntimeError(
                f"required workflow/current authority missing: {path}"
            )

    v1399_path = repo / V1399_REL
    v1398_path = repo / V1398_REL

    for label, path in (
        ("v1399 calibration workflow closure", v1399_path),
        ("v1398 sidecar validation", v1398_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1399 = read_json(v1399_path)
    v1398 = read_json(v1398_path)

    blockers = []

    if v1399.get("is_ready") is not True:
        blockers.append("v1399_not_ready")
    if v1399.get("decision") != (
        "FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1399_decision_mismatch")
    if v1399.get("closed_sublayer_status") != FINAL_STATUS:
        blockers.append("v1399_sublayer_not_complete_accepted")
    if v1399.get("forecast_overall_status") != "ACTIVE_UPDATE":
        blockers.append("v1399_prior_overall_status_not_active_update")
    if v1399.get("downstream_advance_authorized") is not False:
        blockers.append("v1399_prior_downstream_authorization_not_false")

    if v1398.get("is_ready") is not True:
        blockers.append("v1398_not_ready")
    if v1398.get("matched_join_keys") != 965:
        blockers.append("v1398_join_coverage_not_965")
    if v1398.get("missing_join_keys") != 0:
        blockers.append("v1398_missing_join_keys_nonzero")
    if v1398.get("extra_join_keys") != 0:
        blockers.append("v1398_extra_join_keys_nonzero")

    # Confirm all three sublayer closure decisions are actually documented in
    # workflow/current, not merely present in artifact history.
    workflow_text = "\n".join(
        read_text(path)
        for path in paths.values()
    )

    for decision in REQUIRED_SUBLAYER_DECISIONS:
        if decision not in workflow_text:
            blockers.append(
                f"required_sublayer_decision_not_documented:{decision}"
            )

    # Capture concrete artifact evidence for each closure decision.
    sublayer_evidence = {}
    for decision in REQUIRED_SUBLAYER_DECISIONS:
        hits = find_decision_evidence(repo, decision)
        if not hits:
            blockers.append(
                f"no_artifact_evidence_for_sublayer_decision:{decision}"
            )
        sublayer_evidence[decision] = hits

    # Bind canonical Forecast status locations before any mutation.
    json_names = (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        "CURRENT_WORKFLOW.lock.json",
    )

    original_json = {
        name: read_json(paths[name])
        for name in json_names
    }

    status_bindings = {
        name: find_forecast_status_bindings(original_json[name])
        for name in json_names
    }

    # The stage-status authority MUST contain exactly one canonical Forecast
    # status location. This prevents a "closure" that only adds metadata while
    # leaving the live stage status active.
    stage_status_hits = status_bindings[
        "signalforge_current_stage_status.json"
    ]

    if len(stage_status_hits) != 1:
        blockers.append(
            "stage_status_forecast_binding_count_not_1:"
            + str([
                {
                    "path": path_text(tuple(hit["path"])),
                    "current_value": hit["current_value"],
                    "kind": hit["kind"],
                }
                for hit in stage_status_hits
            ])
        )

    # Any bound canonical status must currently be ACTIVE_UPDATE (or already
    # COMPLETE_ACCEPTED for safe idempotence).
    for name, hits in status_bindings.items():
        for hit in hits:
            if hit["current_value"] not in (
                *ACTIVE_STATUS_VALUES,
                FINAL_STATUS,
            ):
                blockers.append(
                    f"unexpected_forecast_status:{name}:"
                    f"{path_text(tuple(hit['path']))}:"
                    f"{hit['current_value']}"
                )

    if blockers:
        out_dir = repo / OUT_REL
        out_dir.mkdir(parents=True, exist_ok=True)
        blocked_path = (
            out_dir
            / "forecast_final_layer_workflow_closure_v1400.json"
        )
        write_json(
            blocked_path,
            {
                "artifact_type":
                    "signalforge_forecast_final_layer_workflow_closure",
                "runtime_version":
                    VERSION,
                "is_ready":
                    False,
                "decision":
                    "FORECAST_FINAL_LAYER_CLOSURE_BLOCKED",
                "status_bindings": {
                    name: [
                        {
                            **hit,
                            "path": path_text(tuple(hit["path"])),
                        }
                        for hit in hits
                    ]
                    for name, hits in status_bindings.items()
                },
                "blocker_count":
                    len(blockers),
                "blockers":
                    blockers,
                "workflow_mutation":
                    False,
                "next_gate":
                    "RECONCILE_ONLY_REPORTED_V1400_CLOSURE_BLOCKERS",
            },
        )

        print(
            "--- Forecast final layer workflow closure v1.0.400 ---"
        )
        print("is_ready:                         False")
        print("decision:                         FORECAST_FINAL_LAYER_CLOSURE_BLOCKED")
        print("workflow_mutation:                False")
        print(f"blocker_count:                     {len(blockers)}")
        for blocker in blockers:
            print(f"  BLOCKER: {blocker}")
        print(f"evidence:                          {blocked_path}")
        return 1

    payload = final_payload(
        sublayer_evidence=sublayer_evidence,
        v1399_path=v1399_path,
        v1398_path=v1398_path,
    )

    before = {
        name: snapshot(path)
        for name, path in paths.items()
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    staging = out_dir / "workflow_current_staging"
    backups = out_dir / "workflow_current_before"

    if staging.exists():
        shutil.rmtree(staging)
    if backups.exists():
        shutil.rmtree(backups)

    staging.mkdir(parents=True)
    backups.mkdir(parents=True)

    for name, path in paths.items():
        shutil.copy2(path, backups / name)

    # Markdown staging.
    readme_original = read_text(paths["README.md"])
    decisions_original = read_text(paths["DECISIONS.md"])

    (staging / "README.md").write_text(
        append_marked_section(
            readme_original,
            readme_section(),
        ),
        encoding="utf-8",
        newline="\n",
    )
    (staging / "DECISIONS.md").write_text(
        append_marked_section(
            decisions_original,
            decisions_section(),
        ),
        encoding="utf-8",
        newline="\n",
    )

    # JSON staging.
    binding_update_manifest = {}

    for name in json_names:
        original_obj = original_json[name]

        if not isinstance(original_obj, dict):
            raise RuntimeError(
                f"{name} root must be JSON object"
            )

        if FINAL_JSON_KEY in original_obj:
            raise RuntimeError(
                f"{name} already contains {FINAL_JSON_KEY}"
            )

        staged_obj = copy.deepcopy(original_obj)

        updated_bindings = []

        for hit in status_bindings[name]:
            path = tuple(hit["path"])
            before_value = get_path(staged_obj, path)
            set_path(staged_obj, path, FINAL_STATUS)
            updated_bindings.append({
                "path": path_text(path),
                "before": before_value,
                "after": FINAL_STATUS,
                "kind": hit["kind"],
            })

        staged_obj[FINAL_JSON_KEY] = copy.deepcopy(payload)
        write_json(staging / name, staged_obj)

        binding_update_manifest[name] = updated_bindings

        # Validate the staged final closure block.
        check_obj = read_json(staging / name)

        if check_obj.get(FINAL_JSON_KEY) != payload:
            raise RuntimeError(
                f"{name} final closure payload mismatch"
            )

        # Validate every bound canonical status is final.
        for hit in status_bindings[name]:
            path = tuple(hit["path"])
            if get_path(check_obj, path) != FINAL_STATUS:
                raise RuntimeError(
                    f"{name} staged Forecast status not COMPLETE_ACCEPTED "
                    f"at {path_text(path)}"
                )

        # Validate no unapproved preexisting JSON changes occurred:
        # remove final closure block and revert ONLY the bound status paths,
        # then require canonical equality with the original object.
        stripped = copy.deepcopy(check_obj)
        stripped.pop(FINAL_JSON_KEY, None)

        for hit in status_bindings[name]:
            set_path(
                stripped,
                tuple(hit["path"]),
                hit["current_value"],
            )

        if canonical_json(stripped) != canonical_json(original_obj):
            raise RuntimeError(
                f"{name} staged edit changed unbound preexisting JSON content"
            )

    final_doc_path = workflow_dir / FINAL_DOC_NAME
    if final_doc_path.exists():
        raise RuntimeError(
            f"final Forecast closure document already exists: {final_doc_path}"
        )

    staged_doc = staging / FINAL_DOC_NAME
    staged_doc.write_text(
        final_markdown(payload),
        encoding="utf-8",
        newline="\n",
    )

    # Stage manifest.
    staged_files = [
        *WORKFLOW_FILES,
        FINAL_DOC_NAME,
    ]

    staging_manifest = {
        "artifact_type":
            "signalforge_forecast_final_layer_workflow_closure_staging",
        "runtime_version":
            VERSION,
        "status":
            "VALIDATED_READY_FOR_ATOMIC_PROMOTION",
        "forecast_overall_status":
            FINAL_STATUS,
        "downstream_advance_authorized":
            True,
        "forecast_status_bindings":
            {
                name: [
                    {
                        **hit,
                        "path": path_text(tuple(hit["path"])),
                    }
                    for hit in hits
                ]
                for name, hits in status_bindings.items()
            },
        "binding_updates":
            binding_update_manifest,
        "staged_files":
            {
                name: snapshot(staging / name)
                for name in staged_files
            },
        "original_files":
            before,
        "next_gate":
            payload["next_gate"],
    }

    staging_manifest_path = (
        out_dir
        / "forecast_final_layer_workflow_closure_staging_v1400.json"
    )
    write_json(staging_manifest_path, staging_manifest)

    # Atomic promotion with rollback.
    try:
        for name in WORKFLOW_FILES:
            src = staging / name
            dst = paths[name]
            tmp = workflow_dir / f".{name}.v1400.tmp"
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)

        tmp_doc = workflow_dir / f".{FINAL_DOC_NAME}.v1400.tmp"
        shutil.copy2(staged_doc, tmp_doc)
        os.replace(tmp_doc, final_doc_path)

    except Exception:
        for name in WORKFLOW_FILES:
            backup = backups / name
            if backup.is_file():
                tmp = workflow_dir / f".{name}.v1400.rollback.tmp"
                shutil.copy2(backup, tmp)
                os.replace(tmp, paths[name])

        if final_doc_path.exists():
            final_doc_path.unlink()

        raise

    # Post-promotion validation.
    post_blockers = []

    if not final_doc_path.is_file():
        post_blockers.append("final_closure_document_missing")

    for name in ("README.md", "DECISIONS.md"):
        text = read_text(paths[name])
        if text.count(MARKER_BEGIN) != 1:
            post_blockers.append(
                f"{name}_final_begin_marker_count_invalid"
            )
        if text.count(MARKER_END) != 1:
            post_blockers.append(
                f"{name}_final_end_marker_count_invalid"
            )

    for name in json_names:
        current_obj = read_json(paths[name])

        if current_obj.get(FINAL_JSON_KEY) != payload:
            post_blockers.append(
                f"{name}_final_closure_payload_mismatch"
            )

        for hit in status_bindings[name]:
            path = tuple(hit["path"])
            if get_path(current_obj, path) != FINAL_STATUS:
                post_blockers.append(
                    f"{name}_forecast_status_not_final:"
                    f"{path_text(path)}"
                )

        original_obj = read_json(backups / name)
        stripped = copy.deepcopy(current_obj)
        stripped.pop(FINAL_JSON_KEY, None)

        for hit in status_bindings[name]:
            set_path(
                stripped,
                tuple(hit["path"]),
                hit["current_value"],
            )

        if canonical_json(stripped) != canonical_json(original_obj):
            post_blockers.append(
                f"{name}_unbound_preexisting_json_changed"
            )

    # Stage-status authority must now resolve exactly once and to final.
    final_stage_status = read_json(
        paths["signalforge_current_stage_status.json"]
    )
    final_stage_hits = find_forecast_status_bindings(final_stage_status)

    if len(final_stage_hits) != 1:
        post_blockers.append(
            f"final_stage_status_binding_count_not_1:{len(final_stage_hits)}"
        )
    elif final_stage_hits[0]["current_value"] != FINAL_STATUS:
        post_blockers.append(
            "final_stage_status_not_complete_accepted"
        )

    if post_blockers:
        for name in WORKFLOW_FILES:
            backup = backups / name
            tmp = workflow_dir / f".{name}.v1400.rollback.tmp"
            shutil.copy2(backup, tmp)
            os.replace(tmp, paths[name])

        if final_doc_path.exists():
            final_doc_path.unlink()

        raise RuntimeError(
            "v1400 post-promotion validation failed and was rolled back: "
            + "; ".join(post_blockers)
        )

    after = {
        name: snapshot(path)
        for name, path in paths.items()
    }

    result = {
        "artifact_type":
            "signalforge_forecast_final_layer_workflow_closure",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            "FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED",
        "forecast_overall_status":
            FINAL_STATUS,
        "downstream_advance_authorized":
            True,
        "accepted_sublayer_count":
            3,
        "accepted_sublayers": [
            "physical_surface_target",
            "historical_v148_materialization",
            "physical_calibration",
        ],
        "current_decision_date":
            "2026-08-27",
        "current_forecast_rows":
            965,
        "current_forecast_symbols":
            193,
        "physical_calibrated_model_cell_count":
            0,
        "physical_zero_change_fallback_cell_count":
            15,
        "physical_sidecar_matched_join_keys":
            965,
        "frozen_v148_forecast_mutation":
            False,
        "workflow_mutation":
            True,
        "workflow_mutation_mode":
            "STAGED_VALIDATED_ATOMIC_PROMOTION",
        "forecast_status_bindings":
            binding_update_manifest,
        "workflow_files_updated":
            list(WORKFLOW_FILES),
        "closure_document":
            str(final_doc_path),
        "closure_document_sha256":
            sha256_file(final_doc_path),
        "before":
            before,
        "after":
            after,
        "staging_manifest":
            str(staging_manifest_path),
        "blocker_count":
            0,
        "blockers":
            [],
        "next_gate":
            payload["next_gate"],
    }

    result_path = (
        out_dir
        / "forecast_final_layer_workflow_closure_v1400.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast final layer workflow closure v1.0.400 ---"
    )
    print("is_ready:                         True")
    print(
        "decision:                         "
        "FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    )
    print("forecast_overall_status:          COMPLETE_ACCEPTED")
    print("downstream_advance_authorized:    True")
    print("accepted_sublayer_count:          3")
    print("physical_surface_target:          COMPLETE_ACCEPTED")
    print("historical_v148_materialization:  COMPLETE_ACCEPTED")
    print("physical_calibration:             COMPLETE_ACCEPTED")
    print("current_decision_date:            2026-08-27")
    print("current_forecast_rows:            965")
    print("current_forecast_symbols:         193")
    print("calibrated_model_cell_count:      0")
    print("zero_change_fallback_cell_count:  15")
    print("physical_sidecar_join_keys:       965")
    print("frozen_v148_forecast_mutation:    False")
    print("workflow_mutation:                True")
    print(
        "workflow_mutation_mode:           "
        "STAGED_VALIDATED_ATOMIC_PROMOTION"
    )
    print(f"workflow_files_updated:           {len(WORKFLOW_FILES)}")
    print(f"closure_document:                 {final_doc_path}")
    print("blocker_count:                     0")
    print(
        "next_gate:                         "
        "VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST"
    )
    print(f"evidence:                          {result_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
