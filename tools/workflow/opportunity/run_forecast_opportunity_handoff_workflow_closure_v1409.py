
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.409"

V1408_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_revalidation_v1408/"
    "closed_forecast_existing_opportunity_handoff_revalidation_result_v1408.json"
)
V1408_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_revalidation_v1408/"
    "closed_forecast_existing_opportunity_handoff_revalidation_manifest_v1408.json"
)
V1407_REL = Path(
    "artifacts/current_run/"
    "05_opportunity_stage03_strategy_family_executable_reference_reconciliation_v1407/"
    "opportunity_stage03_strategy_family_executable_reference_reconciliation_result_v1407.json"
)
V1403_REL = Path(
    "artifacts/current_run/"
    "04_forecast_final_layer_semantic_workflow_closure_v1403/"
    "forecast_final_layer_semantic_workflow_closure_v1403.json"
)

WORKFLOW_DIR_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "05_forecast_opportunity_handoff_workflow_closure_v1409"
)

WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

CLOSURE_DOC_NAME = "FORECAST_OPPORTUNITY_HANDOFF_CLOSURE.md"
CLOSURE_JSON_KEY = "forecast_opportunity_handoff_closure_v1409"

MARKER_BEGIN = "<!-- SIGNALFORGE_FORECAST_OPPORTUNITY_HANDOFF_V1409_BEGIN -->"
MARKER_END = "<!-- SIGNALFORGE_FORECAST_OPPORTUNITY_HANDOFF_V1409_END -->"

FORECAST_STAGE_PATH = ("stages", 1, "status")
OPPORTUNITY_STAGE_PATH = ("stages", 2, "status")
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


def get_path(obj: Any, path: tuple[Any, ...]) -> Any:
    cur = obj
    for part in path:
        cur = cur[part]
    return cur


def append_marked(original: str, body: str) -> str:
    if MARKER_BEGIN in original or MARKER_END in original:
        raise RuntimeError(
            "v1409 Forecast->Opportunity handoff marker already exists"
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


def closure_payload(
    *,
    v1408_path: Path,
    v1408_manifest_path: Path,
    v1407_path: Path,
    v1403_path: Path,
) -> dict[str, Any]:
    return {
        "status": FINAL_STATUS,
        "interface":
            "CLOSED_FORECAST_TO_EXISTING_OPPORTUNITY",
        "decision":
            "FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED",
        "decision_date":
            "2026-08-27",
        "forecast": {
            "status":
                FINAL_STATUS,
            "role":
                "QUANTITATIVE_AUTHORITY",
            "rows":
                965,
            "symbols":
                193,
            "horizons":
                [5, 10, 20, 40, 60],
            "physical_output_mode":
                "ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE",
        },
        "opportunity": {
            "status":
                FINAL_STATUS,
            "authority":
                "signalforge_forecast_native_opportunity_v1519.jsonl",
            "role":
                "CHARACTERIZATION_CONTEXT",
            "rows":
                965,
            "symbols":
                193,
            "horizons":
                [5, 10, 20, 40, 60],
            "rebuild_required":
                False,
        },
        "join_contract": {
            "key":
                ["symbol", "decision_date", "horizon_days"],
            "opportunity_to_forecast": {
                "matched":
                    965,
                "missing":
                    0,
                "extra":
                    0,
            },
            "opportunity_to_physical_forecast_sidecar": {
                "matched":
                    965,
                "missing":
                    0,
                "extra":
                    0,
            },
        },
        "semantic_clearance": {
            "v1404_field_name_blocker":
                "CLEARED_FALSE_POSITIVE",
            "stage03_executable_strategy_family_authority_refs":
                0,
            "core_executable_strategy_family_authority_refs":
                0,
            "strategy_family_eligibility_authority":
                False,
            "strategy_family_selection_authority":
                False,
            "construction_authority":
                False,
            "opportunity_physical_forecast_embedding":
                False,
        },
        "architecture": {
            "forecast_and_opportunity_are_separate_inputs":
                True,
            "construction_search_receives_forecast":
                True,
            "construction_search_receives_opportunity_context":
                True,
            "strategy_family_eligibility_in_live_path":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "full_cartesian_structure_materialization":
                False,
        },
        "governance": {
            "forecast_reopened":
                False,
            "opportunity_reopened":
                False,
            "forecast_mutation":
                False,
            "opportunity_mutation":
                False,
            "live_stage_status_mutation":
                False,
            "downstream_advance_authorized":
                True,
        },
        "evidence": {
            "v1408_handoff_revalidation": {
                "path": str(v1408_path.resolve()),
                "sha256": sha256_file(v1408_path),
            },
            "v1408_handoff_manifest": {
                "path": str(v1408_manifest_path.resolve()),
                "sha256": sha256_file(v1408_manifest_path),
            },
            "v1407_strategy_family_semantic_clearance": {
                "path": str(v1407_path.resolve()),
                "sha256": sha256_file(v1407_path),
            },
            "v1403_forecast_layer_closure": {
                "path": str(v1403_path.resolve()),
                "sha256": sha256_file(v1403_path),
            },
        },
        "next_gate":
            "BIND_BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT",
    }


def readme_section() -> str:
    return """## Forecast → Opportunity handoff — COMPLETE_ACCEPTED

The interface from closed Forecast to the existing Opportunity layer is closed
and accepted.

- Forecast: COMPLETE_ACCEPTED
- Opportunity: COMPLETE_ACCEPTED
- Opportunity rebuild required: false
- join key: `(symbol, decision_date, horizon_days)`
- Opportunity ↔ Forecast matched keys: 965/965
- Opportunity ↔ physical Forecast sidecar matched keys: 965/965
- Strategy Family Eligibility authority in Opportunity: false
- strategy-family selection authority in Opportunity: false
- Construction authority in Opportunity: false
- Opportunity role: CHARACTERIZATION_CONTEXT
- Forecast role: QUANTITATIVE_AUTHORITY
- Forecast mutation: none
- Opportunity mutation: none

Forecast and Opportunity remain separate inputs to bounded Construction/Search.

Next gate:
`BIND_BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT`

See `FORECAST_OPPORTUNITY_HANDOFF_CLOSURE.md`.
"""


def decisions_section() -> str:
    return """## Accepted decision — Forecast → Opportunity handoff

`FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED`

The existing v1.5.19 Opportunity artifact is retained unchanged.

It aligns exactly 965/965 with both the closed Forecast authority and the
separate physical Forecast sidecar.

The earlier `strategy_family` field-name blocker is closed as a false positive:
the two State-derived fields are null/inert across the current Opportunity
rows, provenance records `strategy_family_logic = "none"`, and AST/token
validation found zero executable Strategy Family Eligibility or selector
references in the current Opportunity producers.

Opportunity remains characterization/context. Forecast remains quantitative
authority. Neither layer owns Construction decisions.

The next layer must use bounded Forecast-conditioned Construction/Search.
The old full-Cartesian construction path is not authorized.
"""


def closure_markdown() -> str:
    return """# Forecast → Opportunity Handoff Closure

Status: **COMPLETE_ACCEPTED**

Decision:
`FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED`

## Closed interface

The accepted current interface is:

```text
Forecast
  + separate physical Forecast surface
  ↓
Opportunity characterization/context
  ↓
Forecast + Opportunity
  ↓
bounded Construction / Search request
```

Forecast remains the quantitative authority.

Opportunity remains characterization/context.

The two layers remain separate inputs to Construction/Search.

## Current-date alignment

Decision date: `2026-08-27`

Forecast:
- rows: `965`
- symbols: `193`
- horizons: `5 / 10 / 20 / 40 / 60`

Opportunity:
- rows: `965`
- symbols: `193`
- horizons: `5 / 10 / 20 / 40 / 60`

Join key:

`(symbol, decision_date, horizon_days)`

Opportunity ↔ Forecast:
- matched: `965`
- missing: `0`
- extra: `0`

Opportunity ↔ physical Forecast sidecar:
- matched: `965`
- missing: `0`
- extra: `0`

## Strategy-family semantic clearance

The earlier field-name blocker is closed as a false positive.

Current Opportunity rows show:

- `features.state.features.matrix_metadata.strategy_family`
  - non-null values: `0 / 965`
- `features.state.features.strategy_family_bias`
  - non-null values: `0 / 965`
- `provenance.strategy_family_logic`
  - `"none"`: `965 / 965`

Executable source validation shows:

- Stage 03 executable strategy-family eligibility/selector refs: `0`
- core Opportunity executable strategy-family eligibility/selector refs: `0`
- `strategy_family_logic_used = True` assignments: `0`

The two textual `STRATEGY_FAMILY_ELIGIBILITY` occurrences in the Stage 03
producer are non-executable string literals only.

Therefore:

- Strategy Family Eligibility authority: **False**
- strategy-family selection authority: **False**
- Construction authority: **False**
- Opportunity rebuild required: **False**

## Governance

Neither Forecast nor Opportunity is reopened or mutated by this closure.

Both existing live stage statuses remain `COMPLETE_ACCEPTED`.

The next layer must not revive Strategy Family Eligibility or the prior
full-Cartesian Construction materialization.

The authorized next gate is:

`BIND_BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT`

That gate should define the bounded request passed from Forecast + Opportunity
into Construction/Search before any large structure enumeration resumes.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow_dir = repo / WORKFLOW_DIR_REL

    v1408_path = repo / V1408_REL
    v1408_manifest_path = repo / V1408_MANIFEST_REL
    v1407_path = repo / V1407_REL
    v1403_path = repo / V1403_REL

    for label, path in (
        ("v1408 handoff revalidation", v1408_path),
        ("v1408 handoff manifest", v1408_manifest_path),
        ("v1407 semantic clearance", v1407_path),
        ("v1403 Forecast closure", v1403_path),
        ("workflow/current", workflow_dir),
    ):
        if not path.exists():
            raise RuntimeError(f"{label} missing: {path}")

    v1408 = read_json(v1408_path)
    v1407 = read_json(v1407_path)
    v1403 = read_json(v1403_path)

    blockers = []

    if v1408.get("is_ready") is not True:
        blockers.append("v1408_not_ready")
    if v1408.get("decision") != (
        "CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBLE_REUSE_ACCEPTED"
    ):
        blockers.append("v1408_decision_mismatch")
    if v1408.get("blocker_count") != 0:
        blockers.append("v1408_has_blockers")

    expected_v1408 = {
        "opportunity_rows": 965,
        "opportunity_symbols": 193,
        "opportunity_unique_join_keys": 965,
        "opportunity_duplicate_join_keys": 0,
        "forecast_join_matched": 965,
        "forecast_join_missing": 0,
        "forecast_join_extra": 0,
        "physical_sidecar_join_matched": 965,
        "physical_sidecar_join_missing": 0,
        "physical_sidecar_join_extra": 0,
    }

    for key, expected in expected_v1408.items():
        if v1408.get(key) != expected:
            blockers.append(
                f"v1408_{key}_mismatch:{v1408.get(key)}"
            )

    if v1408.get("opportunity_horizons") != [5, 10, 20, 40, 60]:
        blockers.append("v1408_opportunity_horizons_mismatch")

    for key in (
        "strategy_family_eligibility_authority",
        "strategy_family_selection_authority",
        "construction_authority",
    ):
        if v1408.get(key) is not False:
            blockers.append(f"v1408_{key}_not_false")

    if v1408.get("opportunity_role") != "CHARACTERIZATION_CONTEXT":
        blockers.append("v1408_opportunity_role_mismatch")
    if v1408.get("opportunity_rebuild_required") is not False:
        blockers.append("v1408_opportunity_rebuild_not_false")
    if v1408.get("forecast_mutation") is not False:
        blockers.append("v1408_forecast_mutation_not_false")
    if v1408.get("opportunity_mutation") is not False:
        blockers.append("v1408_opportunity_mutation_not_false")
    if v1408.get("workflow_mutation") is not False:
        blockers.append("v1408_workflow_mutation_not_false")

    if v1407.get("is_ready") is not True:
        blockers.append("v1407_not_ready")
    if v1407.get("blocker_count") != 0:
        blockers.append("v1407_has_blockers")
    if v1407.get("stage03_ast_executable_authority_hit_count") != 0:
        blockers.append("v1407_stage03_executable_authority_nonzero")
    if v1407.get("core_ast_executable_authority_hit_count") != 0:
        blockers.append("v1407_core_executable_authority_nonzero")

    if v1403.get("is_ready") is not True:
        blockers.append("v1403_not_ready")
    if v1403.get("forecast_overall_status") != FINAL_STATUS:
        blockers.append("v1403_forecast_not_complete_accepted")

    workflow_paths = {
        name: workflow_dir / name
        for name in WORKFLOW_FILES
    }

    for name, path in workflow_paths.items():
        if not path.is_file():
            blockers.append(
                f"workflow_authority_missing:{name}"
            )

    closure_doc_path = workflow_dir / CLOSURE_DOC_NAME
    if closure_doc_path.exists():
        blockers.append(
            "forecast_opportunity_handoff_closure_document_already_exists"
        )

    if blockers:
        out_dir = repo / OUT_REL
        out_dir.mkdir(parents=True, exist_ok=True)

        blocked_path = (
            out_dir
            / "forecast_opportunity_handoff_workflow_closure_v1409.json"
        )
        write_json(
            blocked_path,
            {
                "artifact_type":
                    "signalforge_forecast_opportunity_handoff_workflow_closure",
                "runtime_version":
                    VERSION,
                "is_ready":
                    False,
                "decision":
                    "FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTATION_BLOCKED",
                "workflow_mutation":
                    False,
                "blocker_count":
                    len(blockers),
                "blockers":
                    blockers,
                "next_gate":
                    "RECONCILE_ONLY_REPORTED_V1409_BLOCKERS",
            },
        )

        print(
            "--- Forecast -> Opportunity handoff workflow closure "
            "v1.0.409 ---"
        )
        print("is_ready:                         False")
        print(
            "decision:                         "
            "FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTATION_BLOCKED"
        )
        print("workflow_mutation:                False")
        print(f"blocker_count:                     {len(blockers)}")
        for blocker in blockers:
            print(f"  BLOCKER: {blocker}")
        print(f"evidence:                          {blocked_path}")
        return 1

    stage_status = read_json(
        workflow_paths["signalforge_current_stage_status.json"]
    )

    try:
        forecast_status = get_path(
            stage_status,
            FORECAST_STAGE_PATH,
        )
    except Exception:
        forecast_status = None

    try:
        opportunity_status = get_path(
            stage_status,
            OPPORTUNITY_STAGE_PATH,
        )
    except Exception:
        opportunity_status = None

    if forecast_status != FINAL_STATUS:
        blockers.append(
            f"live_forecast_stage_not_complete_accepted:{forecast_status}"
        )

    if opportunity_status != FINAL_STATUS:
        blockers.append(
            f"live_opportunity_stage_not_complete_accepted:{opportunity_status}"
        )

    if blockers:
        raise RuntimeError(
            "v1409 live-stage preflight blocked: "
            + "; ".join(blockers)
        )

    payload = closure_payload(
        v1408_path=v1408_path,
        v1408_manifest_path=v1408_manifest_path,
        v1407_path=v1407_path,
        v1403_path=v1403_path,
    )

    before = {
        name: snapshot(path)
        for name, path in workflow_paths.items()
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

    for name, path in workflow_paths.items():
        shutil.copy2(path, backups / name)

    # Markdown append-only documentation.
    readme_original = read_text(workflow_paths["README.md"])
    decisions_original = read_text(workflow_paths["DECISIONS.md"])

    (staging / "README.md").write_text(
        append_marked(
            readme_original,
            readme_section(),
        ),
        encoding="utf-8",
        newline="\n",
    )

    (staging / "DECISIONS.md").write_text(
        append_marked(
            decisions_original,
            decisions_section(),
        ),
        encoding="utf-8",
        newline="\n",
    )

    # JSON: additive closure record only.
    json_names = (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        "CURRENT_WORKFLOW.lock.json",
    )

    for name in json_names:
        original = read_json(workflow_paths[name])

        if not isinstance(original, dict):
            raise RuntimeError(
                f"{name} root must be JSON object"
            )

        if CLOSURE_JSON_KEY in original:
            raise RuntimeError(
                f"{name} already contains {CLOSURE_JSON_KEY}"
            )

        staged = copy.deepcopy(original)
        staged[CLOSURE_JSON_KEY] = copy.deepcopy(payload)

        write_json(staging / name, staged)

        check = read_json(staging / name)

        if check.get(CLOSURE_JSON_KEY) != payload:
            raise RuntimeError(
                f"{name} staged closure payload mismatch"
            )

        stripped = copy.deepcopy(check)
        stripped.pop(CLOSURE_JSON_KEY, None)

        if canonical_json(stripped) != canonical_json(original):
            raise RuntimeError(
                f"{name} staged edit changed preexisting JSON content"
            )

    staged_doc = staging / CLOSURE_DOC_NAME
    staged_doc.write_text(
        closure_markdown(),
        encoding="utf-8",
        newline="\n",
    )

    # Live stage statuses must remain untouched.
    staged_stage = read_json(
        staging / "signalforge_current_stage_status.json"
    )

    if get_path(staged_stage, FORECAST_STAGE_PATH) != FINAL_STATUS:
        raise RuntimeError(
            "staged Forecast stage status changed"
        )

    if get_path(staged_stage, OPPORTUNITY_STAGE_PATH) != FINAL_STATUS:
        raise RuntimeError(
            "staged Opportunity stage status changed"
        )

    staging_manifest = {
        "artifact_type":
            "signalforge_forecast_opportunity_handoff_workflow_closure_staging",
        "runtime_version":
            VERSION,
        "status":
            "VALIDATED_READY_FOR_ATOMIC_PROMOTION",
        "handoff_status":
            FINAL_STATUS,
        "forecast_stage_status":
            FINAL_STATUS,
        "opportunity_stage_status":
            FINAL_STATUS,
        "live_stage_status_mutation":
            False,
        "forecast_mutation":
            False,
        "opportunity_mutation":
            False,
        "staged_files": {
            **{
                name: snapshot(staging / name)
                for name in WORKFLOW_FILES
            },
            CLOSURE_DOC_NAME: snapshot(staged_doc),
        },
        "original_files":
            before,
        "next_gate":
            payload["next_gate"],
    }

    staging_manifest_path = (
        out_dir
        / "forecast_opportunity_handoff_workflow_closure_staging_v1409.json"
    )
    write_json(staging_manifest_path, staging_manifest)

    # Atomic promotion with rollback.
    try:
        for name in WORKFLOW_FILES:
            src = staging / name
            dst = workflow_paths[name]
            tmp = workflow_dir / f".{name}.v1409.tmp"
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)

        tmp_doc = workflow_dir / f".{CLOSURE_DOC_NAME}.v1409.tmp"
        shutil.copy2(staged_doc, tmp_doc)
        os.replace(tmp_doc, closure_doc_path)

    except Exception:
        for name in WORKFLOW_FILES:
            backup = backups / name
            if backup.is_file():
                tmp = workflow_dir / f".{name}.v1409.rollback.tmp"
                shutil.copy2(backup, tmp)
                os.replace(tmp, workflow_paths[name])

        if closure_doc_path.exists():
            closure_doc_path.unlink()

        raise

    # Post-promotion validation.
    post_blockers = []

    if not closure_doc_path.is_file():
        post_blockers.append("closure_document_missing")

    for name in ("README.md", "DECISIONS.md"):
        text = read_text(workflow_paths[name])

        if text.count(MARKER_BEGIN) != 1:
            post_blockers.append(
                f"{name}_marker_begin_count_invalid"
            )
        if text.count(MARKER_END) != 1:
            post_blockers.append(
                f"{name}_marker_end_count_invalid"
            )

    for name in json_names:
        current = read_json(workflow_paths[name])

        if current.get(CLOSURE_JSON_KEY) != payload:
            post_blockers.append(
                f"{name}_closure_payload_mismatch"
            )

        original = read_json(backups / name)
        stripped = copy.deepcopy(current)
        stripped.pop(CLOSURE_JSON_KEY, None)

        if canonical_json(stripped) != canonical_json(original):
            post_blockers.append(
                f"{name}_preexisting_json_content_changed"
            )

    final_stage = read_json(
        workflow_paths["signalforge_current_stage_status.json"]
    )

    if get_path(final_stage, FORECAST_STAGE_PATH) != FINAL_STATUS:
        post_blockers.append(
            "final_forecast_stage_status_changed"
        )

    if get_path(final_stage, OPPORTUNITY_STAGE_PATH) != FINAL_STATUS:
        post_blockers.append(
            "final_opportunity_stage_status_changed"
        )

    if post_blockers:
        for name in WORKFLOW_FILES:
            backup = backups / name
            tmp = workflow_dir / f".{name}.v1409.rollback.tmp"
            shutil.copy2(backup, tmp)
            os.replace(tmp, workflow_paths[name])

        if closure_doc_path.exists():
            closure_doc_path.unlink()

        raise RuntimeError(
            "v1409 post-promotion validation failed and was rolled back: "
            + "; ".join(post_blockers)
        )

    after = {
        name: snapshot(path)
        for name, path in workflow_paths.items()
    }

    result = {
        "artifact_type":
            "signalforge_forecast_opportunity_handoff_workflow_closure",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            "FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED",
        "handoff_status":
            FINAL_STATUS,
        "forecast_stage_status":
            FINAL_STATUS,
        "opportunity_stage_status":
            FINAL_STATUS,
        "opportunity_rebuild_required":
            False,
        "forecast_join_matched":
            965,
        "forecast_join_missing":
            0,
        "forecast_join_extra":
            0,
        "physical_sidecar_join_matched":
            965,
        "physical_sidecar_join_missing":
            0,
        "physical_sidecar_join_extra":
            0,
        "strategy_family_eligibility_authority":
            False,
        "strategy_family_selection_authority":
            False,
        "construction_authority_in_opportunity":
            False,
        "forecast_role":
            "QUANTITATIVE_AUTHORITY",
        "opportunity_role":
            "CHARACTERIZATION_CONTEXT",
        "forecast_mutation":
            False,
        "opportunity_mutation":
            False,
        "live_stage_status_mutation":
            False,
        "workflow_mutation":
            True,
        "workflow_mutation_mode":
            "STAGED_VALIDATED_ATOMIC_PROMOTION",
        "workflow_files_updated":
            list(WORKFLOW_FILES),
        "closure_document":
            str(closure_doc_path),
        "closure_document_sha256":
            sha256_file(closure_doc_path),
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
            "BIND_BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT",
    }

    result_path = (
        out_dir
        / "forecast_opportunity_handoff_workflow_closure_v1409.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast -> Opportunity handoff workflow closure "
        "v1.0.409 ---"
    )
    print("is_ready:                         True")
    print(
        "decision:                         "
        "FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED"
    )
    print("handoff_status:                   COMPLETE_ACCEPTED")
    print("forecast_stage_status:            COMPLETE_ACCEPTED")
    print("opportunity_stage_status:         COMPLETE_ACCEPTED")
    print("opportunity_rebuild_required:     False")
    print("forecast_join_matched:            965")
    print("forecast_join_missing:            0")
    print("forecast_join_extra:              0")
    print("physical_sidecar_join_matched:    965")
    print("physical_sidecar_join_missing:    0")
    print("physical_sidecar_join_extra:      0")
    print("strategy_family_eligibility_authority:False")
    print("strategy_family_selection_authority:False")
    print("construction_authority_in_opportunity:False")
    print("forecast_role:                    QUANTITATIVE_AUTHORITY")
    print("opportunity_role:                 CHARACTERIZATION_CONTEXT")
    print("forecast_mutation:                False")
    print("opportunity_mutation:             False")
    print("live_stage_status_mutation:       False")
    print("workflow_mutation:                True")
    print(
        "workflow_mutation_mode:           "
        "STAGED_VALIDATED_ATOMIC_PROMOTION"
    )
    print(f"workflow_files_updated:           {len(WORKFLOW_FILES)}")
    print(f"closure_document:                 {closure_doc_path}")
    print("blocker_count:                     0")
    print(
        "next_gate:                         "
        "BIND_BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT"
    )
    print(f"evidence:                          {result_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
