
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.315"

EVIDENCE_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1314/"
    "physical_surface_semantic_closure_v1314.json"
)

WORKFLOW_DIR_REL = Path("workflow/current")

README_NAME = "README.md"
DECISIONS_NAME = "DECISIONS.md"
WORKFLOW_JSON_NAME = "signalforge_current_workflow.json"
STAGE_STATUS_NAME = "signalforge_current_stage_status.json"
PROVENANCE_NAME = "signalforge_current_provenance_manifest.json"
LOCK_NAME = "CURRENT_WORKFLOW.lock.json"

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_physical_surface_target_workflow_closure_v1315"
)

CLOSURE_DOC_NAME = "FORECAST_PHYSICAL_SURFACE_TARGET_CLOSURE.md"

BEGIN_README = "<!-- BEGIN FORECAST_PHYSICAL_SURFACE_TARGET_CLOSURE_V1315 -->"
END_README = "<!-- END FORECAST_PHYSICAL_SURFACE_TARGET_CLOSURE_V1315 -->"

BEGIN_DECISION = "<!-- BEGIN DECISION_FORECAST_PHYSICAL_SURFACE_TARGET_V1315 -->"
END_DECISION = "<!-- END DECISION_FORECAST_PHYSICAL_SURFACE_TARGET_V1315 -->"

EXPECTED_DECISION = (
    "PHYSICAL_SURFACE_SEMANTICS_AND_FULL_15_KEY_TARGETS_CLOSED"
)

EXPECTED_COORDINATES = {
    "atm_iv_30d": "atm_iv_change",
    "skew_25delta": "skew_25delta_iv_change",
    "atm_term_slope": "atm_term_slope_change",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(
            obj,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def replace_marked_section(
    text: str,
    begin: str,
    end: str,
    body: str,
) -> str:
    section = f"{begin}\n{body.rstrip()}\n{end}"

    if begin in text and end in text:
        pre = text.split(begin, 1)[0].rstrip()
        post = text.split(end, 1)[1].lstrip()
        if pre and post:
            return pre + "\n\n" + section + "\n\n" + post
        if pre:
            return pre + "\n\n" + section + "\n"
        if post:
            return section + "\n\n" + post
        return section + "\n"

    base = text.rstrip()
    if base:
        return base + "\n\n" + section + "\n"
    return section + "\n"


def find_forecast_nodes(
    obj: Any,
    path: tuple[Any, ...] = (),
) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
    matches = []

    if isinstance(obj, dict):
        identity_values = []

        for key in (
            "stage",
            "stage_id",
            "id",
            "name",
            "layer",
            "key",
            "stage_name",
        ):
            value = obj.get(key)
            if isinstance(value, str):
                identity_values.append(value.lower())

        path_tokens = [
            str(part).lower()
            for part in path
        ]

        identity = " ".join(
            identity_values + path_tokens[-2:]
        )

        if (
            "02_forecast" in identity
            or "forecast" in identity
        ) and not any(
            token in identity
            for token in (
                "opportunity",
                "construction",
                "execution",
                "portfolio",
            )
        ):
            matches.append((path, obj))

        for key, value in obj.items():
            matches.extend(
                find_forecast_nodes(
                    value,
                    path + (key,),
                )
            )

    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            matches.extend(
                find_forecast_nodes(
                    value,
                    path + (idx,),
                )
            )

    return matches


def add_forecast_sublayer_annotation(
    obj: Any,
    closure: dict[str, Any],
) -> dict[str, Any]:
    meta = {
        "matched_forecast_node_count": 0,
        "matched_forecast_paths": [],
        "top_level_extension_added": False,
    }

    nodes = find_forecast_nodes(obj)

    # Prefer shallow, clearly identified nodes.
    nodes.sort(
        key=lambda rec: (
            len(rec[0]),
            str(rec[0]),
        )
    )

    used = []
    seen_ids = set()

    for path, node in nodes:
        identity = id(node)
        if identity in seen_ids:
            continue
        seen_ids.add(identity)

        # Do not alter overall Forecast status. Add only the sublayer closure.
        existing = node.get("physical_surface_target")

        if not isinstance(existing, dict):
            existing = {}

        existing.update(copy.deepcopy(closure))
        node["physical_surface_target"] = existing

        used.append(path)

        # One or two direct Forecast nodes is sufficient.
        if len(used) >= 2:
            break

    meta["matched_forecast_node_count"] = len(used)
    meta["matched_forecast_paths"] = [
        [str(p) for p in path]
        for path in used
    ]

    if isinstance(obj, dict):
        obj[
            "forecast_physical_surface_target_closure_v1315"
        ] = copy.deepcopy(closure)
        meta["top_level_extension_added"] = True

    return meta


def stage_status_has_forbidden_complete(
    obj: Any,
) -> list[str]:
    problems = []

    def walk(value: Any, path: tuple[Any, ...] = ()):
        if isinstance(value, dict):
            identity = " ".join(
                str(x).lower()
                for x in (
                    list(path[-3:])
                    + [
                        value.get("stage", ""),
                        value.get("stage_id", ""),
                        value.get("id", ""),
                        value.get("name", ""),
                    ]
                )
            )

            status_values = []
            for key in (
                "status",
                "state",
                "stage_status",
                "closure_state",
            ):
                val = value.get(key)
                if isinstance(val, str):
                    status_values.append(val.lower())

            if any(
                token in identity
                for token in (
                    "03_opportunity",
                    "04_construction",
                    "construction",
                    "execution_fill",
                    "portfolio_allocation",
                )
            ):
                if any(
                    "complete" in status
                    and "pending" not in status
                    for status in status_values
                ):
                    problems.append(
                        f"{path}:{status_values}"
                    )

            for key, child in value.items():
                walk(child, path + (key,))

        elif isinstance(value, list):
            for idx, child in enumerate(value):
                walk(child, path + (idx,))

    walk(obj)
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = repo / EVIDENCE_REL
    workflow_dir = repo / WORKFLOW_DIR_REL
    out_dir = repo / OUT_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1314 closure evidence: {evidence_path}"
        )

    required_files = {
        README_NAME: workflow_dir / README_NAME,
        DECISIONS_NAME: workflow_dir / DECISIONS_NAME,
        WORKFLOW_JSON_NAME: workflow_dir / WORKFLOW_JSON_NAME,
        STAGE_STATUS_NAME: workflow_dir / STAGE_STATUS_NAME,
        PROVENANCE_NAME: workflow_dir / PROVENANCE_NAME,
        LOCK_NAME: workflow_dir / LOCK_NAME,
    }

    for label, path in required_files.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing workflow/current authority {label}: {path}"
            )

    evidence = read_json(evidence_path)

    blockers = []

    if evidence.get("is_ready") is not True:
        blockers.append("v1314_is_ready_not_true")

    if evidence.get("decision") != EXPECTED_DECISION:
        blockers.append(
            "v1314_unexpected_decision:"
            f"{evidence.get('decision')}"
        )

    if evidence.get("blocker_count") != 0:
        blockers.append(
            f"v1314_blocker_count:{evidence.get('blocker_count')}"
        )

    projection = evidence.get(
        "canonical_projection",
        {}
    )
    targets = evidence.get(
        "target_generation",
        {}
    )
    governance = evidence.get(
        "governance",
        {}
    )
    semantic = evidence.get(
        "semantic_authority",
        {}
    )

    expected_projection = {
        "row_count": 250239,
        "symbol_count": 193,
        "date_count": 1317,
        "first_date": "2021-06-01",
        "last_date": "2026-08-27",
        "july10_rows": 193,
        "aug27_rows": 193,
    }

    for key, expected in expected_projection.items():
        actual = projection.get(key)
        if actual != expected:
            blockers.append(
                f"projection_{key}:{actual}!={expected}"
            )

    if targets.get("target_root_key_count") != 15:
        blockers.append(
            "target_root_key_count:"
            f"{targets.get('target_root_key_count')}!=15"
        )

    if targets.get("blocker_count") != 0:
        blockers.append(
            "target_generation_blocker_count:"
            f"{targets.get('blocker_count')}"
        )

    contract = (
        semantic
        .get("v1220_contract", {})
        .get("coordinates")
    )

    if contract != EXPECTED_COORDINATES:
        blockers.append(
            f"v1220_coordinate_contract:{contract}"
        )

    if governance.get(
        "greek_partition_reread"
    ) is not False:
        blockers.append(
            "unexpected_greek_partition_reread"
        )

    if governance.get(
        "v220_numeric_parity_required"
    ) is not False:
        blockers.append(
            "unexpected_v220_numeric_parity_requirement"
        )

    if blockers:
        raise RuntimeError(
            "v1314 closure evidence is not acceptable for documentation: "
            + "; ".join(blockers)
        )

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    before_dir = out_dir / "workflow_current_before"
    if before_dir.exists():
        shutil.rmtree(before_dir)
    before_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    before_hashes = {}

    for name, path in required_files.items():
        backup = before_dir / name
        shutil.copy2(path, backup)
        before_hashes[name] = sha256_file(path)

    evidence_sha = sha256_file(evidence_path)

    projected_panel = projection.get("panel")
    target_artifact = targets.get("targets")

    closure_record = {
        "status": "COMPLETE_ACCEPTED",
        "layer": "02_forecast",
        "sublayer": "physical_surface_target",
        "decision":
            "PHYSICAL_SURFACE_SEMANTICS_AND_FULL_15_KEY_TARGETS_CLOSED",
        "documented_by": "v1.0.315",
        "accepted_evidence": str(evidence_path),
        "accepted_evidence_sha256": evidence_sha,
        "canonical_panel": projected_panel,
        "forward_targets": target_artifact,
        "canonical_coordinates": {
            "atm_iv_30d":
                "physical ATM IV level / change target",
            "skew_25delta":
                "physical 25-delta put IV minus call IV / change target",
            "atm_term_slope":
                "annualized far-minus-near ATM IV slope / change target",
        },
        "target_horizons_calendar_days":
            [5, 10, 20, 40, 60],
        "canonical_panel_row_count": 250239,
        "canonical_symbol_count": 193,
        "canonical_date_count": 1317,
        "canonical_first_date": "2021-06-01",
        "canonical_last_date": "2026-08-27",
        "forward_target_root_key_count": 15,
        "v220_numeric_parity_required": False,
        "v220_role":
            "stale physical base; semantic/schema reference only",
        "historical_expectancy_live_authority": False,
        "forecast_overall_status": "ACTIVE_UPDATE",
        "downstream_advance_authorized": False,
        "next_forecast_sublayer":
            "historical_v148_replay_performance_and_materialization",
    }

    closure_doc = f"""# Forecast Physical Surface + Forward Target Closure

**Status:** COMPLETE / ACCEPTED  
**Documented by:** v1.0.315  
**Accepted evidence:** `{evidence_path}`  
**Accepted evidence SHA-256:** `{evidence_sha}`

## Closure decision

`PHYSICAL_SURFACE_SEMANTICS_AND_FULL_15_KEY_TARGETS_CLOSED`

This closes only the **Forecast physical historical surface + forward-target sublayer**. The overall Forecast stage remains **ACTIVE_UPDATE**.

## Accepted physical Forecast coordinates

| Canonical coordinate | Physical meaning |
| --- | --- |
| `atm_iv_30d` | near-30D ATM IV level; forward target is signed ATM IV-level change |
| `skew_25delta` | near-expiry 25Δ put IV minus 25Δ call IV; forward target is signed skew change |
| `atm_term_slope` | annualized far-minus-near ATM IV slope; forward target is signed term-slope change |

The existing Forecast fields `skew_forecast` and `term_structure_forecast` remain **nonphysical descriptors**. They are not direct IV coordinates and are not repurposed.

## Accepted historical physical authority

Canonical panel:

`{projected_panel}`

Accepted coverage:

- rows: **250,239**
- symbols: **193**
- dates: **1,317**
- date range: **2021-06-01 through 2026-08-27**
- 2026-07-10: **193** surface rows
- 2026-08-27: **193** surface rows
- finite canonical skew rows: **{projection.get('skew_25delta_finite')}**
- finite canonical term-slope rows: **{projection.get('atm_term_slope_finite')}**

No Greek reread was required for closure.

## Accepted semantic evidence

- v1193 physical skew orientation is put-side 25Δ IV minus call-side 25Δ IV.
- v1291 annualized term-slope identity was proven exactly across **250,231 / 250,231** finite rows with maximum absolute difference **0**.
- v1195 `surface_from_rows` remains the canonical surface semantic owner.
- v1220 `build_forward_targets(rows)` remains the canonical forward-target owner.

v1220 canonical coordinate mapping:

```text
atm_iv_30d      -> atm_iv_change
skew_25delta    -> skew_25delta_iv_change
atm_term_slope  -> atm_term_slope_change
```

## Accepted forward-target authority

Canonical forward-target artifact:

`{target_artifact}`

The target contract contains exactly **15 nested target roots**:

- 3 physical coordinates
- 5 calendar-day horizons: 5, 10, 20, 40, 60

Target generation completed with **0 blockers**.

Forward observations retain the previously accepted chronology rule: first available observation on or after the requested calendar horizon, with the accepted bounded tolerance.

## v220 and diagnostic archaeology disposition

v220 is retained only as a historical **semantic/schema reference**. Its numeric values are not required to match the current 193-symbol physical authority.

The v1302-v1312 investigations remain useful diagnostic provenance, but they are **not closure authorities** and do not supersede v1314.

## Downstream contract

Construction/Search consumes this closed physical Forecast contract. Construction must not invent or reinterpret physical Forecast semantics.

This closure does **not** authorize Opportunity, Construction/Search, Execution/Fill, or Portfolio advancement.

## Next Forecast work

The next Forecast sublayer is:

`historical_v148_replay_performance_and_materialization`

Required governance remains:

`CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE`
"""

    (workflow_dir / CLOSURE_DOC_NAME).write_text(
        closure_doc,
        encoding="utf-8",
    )

    readme_body = f"""## Forecast physical surface + targets — COMPLETE / ACCEPTED

Accepted by v1.0.315 from v1314 evidence.

- Canonical physical coordinates: `atm_iv_30d`, `skew_25delta`, `atm_term_slope`.
- Historical physical panel: 250,239 rows, 193 symbols, 1,317 dates, 2021-06-01 through 2026-08-27.
- Forward targets: exact 15-key contract = 3 coordinates x 5 horizons (5/10/20/40/60 calendar days).
- `skew_forecast` and `term_structure_forecast` remain nonphysical Forecast descriptors.
- v220 remains semantic/schema reference only; numeric parity is not required.
- v1302-v1312 are diagnostic provenance only.
- Overall `02_forecast` remains `ACTIVE_UPDATE`.
- Downstream advancement is not authorized.
- Next Forecast sublayer: historical v1.4.8 replay performance/materialization.

See `{CLOSURE_DOC_NAME}` and accepted evidence `{evidence_path}`."""

    decisions_body = f"""## Decision — Forecast physical surface/target authority accepted

**Decision ID:** `FORECAST_PHYSICAL_SURFACE_TARGET_COMPLETE_ACCEPTED_V1315`

The Forecast physical historical surface and its forward-target contract are COMPLETE / ACCEPTED.

Locked decisions:

1. Physical coordinates are `atm_iv_30d`, `skew_25delta`, and `atm_term_slope`.
2. `skew_forecast` and `term_structure_forecast` are nonphysical descriptors and are not direct IV coordinates.
3. The canonical historical physical panel is the v1314 250,239-row / 193-symbol / 1,317-date authority.
4. The forward-target owner is the accepted v1220 `build_forward_targets(rows)` contract.
5. The target universe is exactly 15 roots: 3 coordinates x horizons 5/10/20/40/60 calendar days.
6. v220 numeric parity is not a closure requirement; v220 remains semantic/schema reference only.
7. Historical expectancy is not live ranking/filter authority.
8. Construction/Search must consume, not reinterpret, the closed physical Forecast contract.
9. Overall Forecast remains ACTIVE_UPDATE; downstream advancement remains prohibited.
10. Next Forecast sublayer is historical v1.4.8 replay performance/materialization.

Evidence: `{evidence_path}`  
Evidence SHA-256: `{evidence_sha}`"""

    readme_path = required_files[README_NAME]
    decisions_path = required_files[DECISIONS_NAME]

    readme_text = readme_path.read_text(
        encoding="utf-8",
        errors="ignore",
    )
    decisions_text = decisions_path.read_text(
        encoding="utf-8",
        errors="ignore",
    )

    readme_path.write_text(
        replace_marked_section(
            readme_text,
            BEGIN_README,
            END_README,
            readme_body,
        ),
        encoding="utf-8",
    )

    decisions_path.write_text(
        replace_marked_section(
            decisions_text,
            BEGIN_DECISION,
            END_DECISION,
            decisions_body,
        ),
        encoding="utf-8",
    )

    workflow_json_path = required_files[
        WORKFLOW_JSON_NAME
    ]
    stage_status_path = required_files[
        STAGE_STATUS_NAME
    ]
    provenance_path = required_files[
        PROVENANCE_NAME
    ]
    lock_path = required_files[
        LOCK_NAME
    ]

    workflow_obj = read_json(workflow_json_path)
    stage_obj = read_json(stage_status_path)
    provenance_obj = read_json(provenance_path)
    lock_obj = read_json(lock_path)

    workflow_annotation = add_forecast_sublayer_annotation(
        workflow_obj,
        closure_record,
    )
    stage_annotation = add_forecast_sublayer_annotation(
        stage_obj,
        closure_record,
    )

    if isinstance(provenance_obj, dict):
        provenance_obj[
            "forecast_physical_surface_target_closure_v1315"
        ] = {
            "status": "COMPLETE_ACCEPTED",
            "closure_evidence": str(evidence_path),
            "closure_evidence_sha256": evidence_sha,
            "canonical_panel": projected_panel,
            "forward_targets": target_artifact,
            "semantic_owner_v1195":
                semantic.get("v1195_source"),
            "target_owner_v1220":
                semantic.get("v1220_target_builder"),
            "diagnostic_only_lineage_versions":
                ["v1302", "v1303", "v1304", "v1305",
                 "v1306", "v1307", "v1308", "v1309",
                 "v1310", "v1311", "v1312"],
            "accepted_closure_version": "v1314",
            "documented_by": "v1315",
        }
    else:
        raise RuntimeError(
            "provenance manifest root is not a JSON object"
        )

    write_json(
        workflow_json_path,
        workflow_obj,
    )
    write_json(
        stage_status_path,
        stage_obj,
    )
    write_json(
        provenance_path,
        provenance_obj,
    )

    # Lock after all non-lock authorities are written.
    tracked_files = [
        readme_path,
        decisions_path,
        workflow_json_path,
        stage_status_path,
        provenance_path,
        workflow_dir / CLOSURE_DOC_NAME,
    ]

    lock_extension = {
        "status": "COMPLETE_ACCEPTED",
        "layer": "02_forecast",
        "sublayer": "physical_surface_target",
        "documented_by": "v1.0.315",
        "closure_evidence": str(evidence_path),
        "closure_evidence_sha256": evidence_sha,
        "workflow_current_sha256": {
            path.name: sha256_file(path)
            for path in tracked_files
        },
        "forecast_overall_status": "ACTIVE_UPDATE",
        "downstream_advance_authorized": False,
    }

    if not isinstance(lock_obj, dict):
        raise RuntimeError(
            "CURRENT_WORKFLOW.lock.json root is not a JSON object"
        )

    lock_obj[
        "forecast_physical_surface_target_closure_v1315"
    ] = lock_extension

    write_json(
        lock_path,
        lock_obj,
    )

    after_hashes = {
        name: sha256_file(path)
        for name, path in required_files.items()
    }
    after_hashes[CLOSURE_DOC_NAME] = sha256_file(
        workflow_dir / CLOSURE_DOC_NAME
    )

    # Verify final authorities.
    final_stage = read_json(stage_status_path)
    final_workflow = read_json(workflow_json_path)
    final_provenance = read_json(provenance_path)
    final_lock = read_json(lock_path)

    verify_blockers = []

    if (
        not isinstance(final_stage, dict)
        or "forecast_physical_surface_target_closure_v1315"
        not in final_stage
    ):
        verify_blockers.append(
            "stage_status_missing_closure_extension"
        )

    if (
        not isinstance(final_workflow, dict)
        or "forecast_physical_surface_target_closure_v1315"
        not in final_workflow
    ):
        verify_blockers.append(
            "workflow_json_missing_closure_extension"
        )

    if (
        "forecast_physical_surface_target_closure_v1315"
        not in final_provenance
    ):
        verify_blockers.append(
            "provenance_missing_closure_extension"
        )

    if (
        "forecast_physical_surface_target_closure_v1315"
        not in final_lock
    ):
        verify_blockers.append(
            "lock_missing_closure_extension"
        )

    readme_after = readme_path.read_text(
        encoding="utf-8",
        errors="ignore",
    )
    decisions_after = decisions_path.read_text(
        encoding="utf-8",
        errors="ignore",
    )

    if (
        BEGIN_README not in readme_after
        or END_README not in readme_after
    ):
        verify_blockers.append(
            "README_closure_section_missing"
        )

    if (
        BEGIN_DECISION not in decisions_after
        or END_DECISION not in decisions_after
    ):
        verify_blockers.append(
            "DECISIONS_closure_section_missing"
        )

    if not (
        workflow_dir / CLOSURE_DOC_NAME
    ).is_file():
        verify_blockers.append(
            "closure_document_missing"
        )

    # This script never writes downstream stage objects. This scan is
    # informational only because pre-existing documented stages may have
    # legitimate statuses.
    downstream_status_observations = (
        stage_status_has_forbidden_complete(
            final_stage
        )
    )

    result = {
        "artifact_type":
            "signalforge_forecast_physical_surface_target_workflow_closure",
        "runtime_version": VERSION,
        "is_ready": not verify_blockers,
        "decision": (
            "FORECAST_PHYSICAL_SURFACE_TARGET_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED"
            if not verify_blockers
            else "FORECAST_PHYSICAL_SURFACE_TARGET_WORKFLOW_DOCUMENTATION_BLOCKED"
        ),
        "accepted_closure_evidence": str(evidence_path),
        "accepted_closure_evidence_sha256": evidence_sha,
        "workflow_current": str(workflow_dir),
        "closure_document":
            str(workflow_dir / CLOSURE_DOC_NAME),
        "workflow_json_annotation":
            workflow_annotation,
        "stage_status_annotation":
            stage_annotation,
        "before_hashes": before_hashes,
        "after_hashes": after_hashes,
        "backup_directory": str(before_dir),
        "forecast_overall_status": "ACTIVE_UPDATE",
        "closed_sublayer":
            "physical_surface_target",
        "closed_sublayer_status":
            "COMPLETE_ACCEPTED",
        "downstream_advance_authorized": False,
        "next_forecast_sublayer":
            "historical_v148_replay_performance_and_materialization",
        "downstream_status_observations":
            downstream_status_observations,
        "blocker_count": len(verify_blockers),
        "blockers": verify_blockers,
        "next_gate": (
            "BEGIN_HISTORICAL_V148_REPLAY_PERFORMANCE_PROFILE_WITHIN_FORECAST"
            if not verify_blockers
            else "RECONCILE_ONLY_REPORTED_WORKFLOW_DOCUMENTATION_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "forecast_physical_surface_target_workflow_closure_v1315.json"
    )
    write_json(
        result_path,
        result,
    )

    print("--- Forecast physical-surface/target workflow closure v1.0.315 ---")
    print(f"repository root:              {repo}")
    print(f"workflow/current:             {workflow_dir}")
    print(f"accepted evidence:            {evidence_path}")
    print(f"closure document:             {workflow_dir / CLOSURE_DOC_NAME}")
    print()
    print("--- governance result ---")
    print("closed sublayer:              physical_surface_target")
    print("sublayer status:              COMPLETE_ACCEPTED")
    print("Forecast overall status:      ACTIVE_UPDATE")
    print("downstream advance:           NO")
    print(
        "next Forecast sublayer:       "
        "historical_v148_replay_performance_and_materialization"
    )
    print()
    print("--- workflow mutations ---")
    print(
        f"workflow forecast nodes:      "
        f"{workflow_annotation['matched_forecast_node_count']}"
    )
    print(
        f"stage-status forecast nodes:  "
        f"{stage_annotation['matched_forecast_node_count']}"
    )
    print(
        "README closure section:       YES"
    )
    print(
        "DECISIONS closure section:    YES"
    )
    print(
        "provenance closure record:    YES"
    )
    print(
        "workflow lock closure record: YES"
    )
    print()
    print("--- compact result ---")
    print(
        f"is_ready:                     "
        f"{result['is_ready']}"
    )
    print(
        f"decision:                     "
        f"{result['decision']}"
    )
    print(
        "closed_sublayer_status:       "
        "COMPLETE_ACCEPTED"
    )
    print(
        "forecast_overall_status:      "
        "ACTIVE_UPDATE"
    )
    print(
        "downstream_advance_authorized:"
        " False"
    )
    print(
        f"blocker_count:                "
        f"{result['blocker_count']}"
    )
    for blocker in result["blockers"]:
        print(f"  BLOCKER: {blocker}")
    print(
        f"next_gate:                    "
        f"{result['next_gate']}"
    )
    print(f"evidence:                     {result_path}")

    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
