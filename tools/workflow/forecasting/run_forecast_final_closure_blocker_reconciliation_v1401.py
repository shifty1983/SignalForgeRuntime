
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.401"

V1400_REL = Path(
    "artifacts/current_run/"
    "04_forecast_final_layer_workflow_closure_v1400/"
    "forecast_final_layer_workflow_closure_v1400.json"
)

WORKFLOW_DIR_REL = Path("workflow/current")

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_final_closure_blocker_reconciliation_v1401"
)

REQUIRED_DECISIONS = (
    "FORECAST_PHYSICAL_SURFACE_TARGET_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",
    "FORECAST_HISTORICAL_V148_MATERIALIZATION_1313_DATE_SCOPE_WORKFLOW_RECLOSED_COMPLETE_ACCEPTED",
    "FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",
)

EXPECTED_V1400_BLOCKERS = {
    "required_sublayer_decision_not_documented:"
    "FORECAST_PHYSICAL_SURFACE_TARGET_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",

    "required_sublayer_decision_not_documented:"
    "FORECAST_HISTORICAL_V148_MATERIALIZATION_1313_DATE_SCOPE_WORKFLOW_RECLOSED_COMPLETE_ACCEPTED",
}

LIVE_STAGE_ID_KEYS = (
    "stage",
    "stage_id",
    "stage_name",
    "id",
    "name",
    "slug",
    "key",
)

STATUS_KEYS = (
    "status",
    "stage_status",
    "overall_status",
)

FORECAST_IDS = {
    "02_forecast",
    "forecast",
}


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


def decision_occurrences(
    workflow_dir: Path,
    decision: str,
) -> list[dict[str, Any]]:
    hits = []

    for path in sorted(workflow_dir.rglob("*")):
        if not path.is_file():
            continue

        # workflow/current is documentation/control text. Restrict to
        # human-readable/current authority formats.
        if path.suffix.lower() not in (
            ".md",
            ".json",
            ".txt",
            ".yaml",
            ".yml",
        ):
            continue

        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except Exception:
            continue

        if decision not in text:
            continue

        lines = text.splitlines()

        for line_number, line in enumerate(lines, 1):
            if decision in line:
                hits.append({
                    "path": str(path.resolve()),
                    "line": line_number,
                    "text": line.strip()[:1000],
                    "sha256": sha256_file(path),
                })

    return hits


def bind_live_forecast_stage(
    stage_status: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    blockers = []
    hits = []

    stages = stage_status.get("stages")

    if not isinstance(stages, list):
        blockers.append("stage_status_root_stages_not_list")
        return hits, blockers

    for index, rec in enumerate(stages):
        if not isinstance(rec, dict):
            continue

        identities = []
        for key in LIVE_STAGE_ID_KEYS:
            value = rec.get(key)
            if isinstance(value, str):
                identities.append((key, value))

        normalized = {
            value.lower()
            for _, value in identities
        }

        if not (normalized & FORECAST_IDS):
            continue

        status_hits = []
        for key in STATUS_KEYS:
            value = rec.get(key)
            if isinstance(value, str):
                status_hits.append({
                    "status_key": key,
                    "value": value,
                })

        hits.append({
            "stage_index": index,
            "path": f"stages.{index}",
            "identities": identities,
            "status_hits": status_hits,
            "record": rec,
        })

    if len(hits) != 1:
        blockers.append(
            f"live_forecast_stage_record_count_not_1:{len(hits)}"
        )
    elif len(hits[0]["status_hits"]) != 1:
        blockers.append(
            "live_forecast_stage_status_field_count_not_1:"
            + str(hits[0]["status_hits"])
        )

    return hits, blockers


def collect_historical_closure_statuses(
    obj: Any,
    path: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:
    out = []

    if isinstance(obj, dict):
        in_closure_namespace = any(
            isinstance(part, str)
            and (
                "closure" in part.lower()
                or "forecast_update_closures" in part.lower()
            )
            for part in path
        )

        if in_closure_namespace:
            for key, value in obj.items():
                if key in (
                    "status",
                    "forecast_overall_status",
                    "stage_status",
                ) and isinstance(value, str):
                    out.append({
                        "path": ".".join(
                            str(x) for x in path + (key,)
                        ),
                        "value": value,
                    })

        for key, value in obj.items():
            out.extend(
                collect_historical_closure_statuses(
                    value,
                    path + (key,),
                )
            )

    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            out.extend(
                collect_historical_closure_statuses(
                    value,
                    path + (index,),
                )
            )

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1400_path = repo / V1400_REL
    workflow_dir = repo / WORKFLOW_DIR_REL
    stage_status_path = (
        workflow_dir
        / "signalforge_current_stage_status.json"
    )

    for label, path in (
        ("v1400 blocked evidence", v1400_path),
        ("workflow/current", workflow_dir),
        ("stage-status authority", stage_status_path),
    ):
        if not path.exists():
            raise RuntimeError(f"{label} missing: {path}")

    v1400 = read_json(v1400_path)

    blockers = []

    if v1400.get("is_ready") is not False:
        blockers.append("v1400_not_blocked_as_expected")

    if v1400.get("decision") != "FORECAST_FINAL_LAYER_CLOSURE_BLOCKED":
        blockers.append("v1400_decision_mismatch")

    if v1400.get("workflow_mutation") is not False:
        blockers.append("v1400_unexpectedly_mutated_workflow")

    reported_blockers = v1400.get("blockers") or []

    for expected in EXPECTED_V1400_BLOCKERS:
        if expected not in reported_blockers:
            blockers.append(
                f"expected_v1400_blocker_absent:{expected}"
            )

    if not any(
        str(x).startswith(
            "stage_status_forecast_binding_count_not_1:"
        )
        for x in reported_blockers
    ):
        blockers.append(
            "expected_v1400_stage_status_binding_blocker_absent"
        )

    decision_hits = {
        decision: decision_occurrences(
            workflow_dir,
            decision,
        )
        for decision in REQUIRED_DECISIONS
    }

    for decision, hits in decision_hits.items():
        if not hits:
            blockers.append(
                f"decision_not_found_anywhere_in_workflow_current:{decision}"
            )

    stage_status = read_json(stage_status_path)

    if not isinstance(stage_status, dict):
        blockers.append("stage_status_root_not_object")
        live_hits = []
        live_binding_blockers = []
        historical_statuses = []
    else:
        live_hits, live_binding_blockers = bind_live_forecast_stage(
            stage_status
        )
        blockers.extend(live_binding_blockers)
        historical_statuses = collect_historical_closure_statuses(
            stage_status
        )

    live_status = None
    live_status_path = None

    if len(live_hits) == 1 and len(live_hits[0]["status_hits"]) == 1:
        hit = live_hits[0]
        status_hit = hit["status_hits"][0]
        live_status = status_hit["value"]
        live_status_path = (
            f"{hit['path']}.{status_hit['status_key']}"
        )

        if live_status not in (
            "ACTIVE_UPDATE",
            "COMPLETE_ACCEPTED",
        ):
            blockers.append(
                f"unexpected_live_forecast_stage_status:{live_status}"
            )

    # This is the exact reconciliation:
    # historical closure status fields must not participate in live-stage
    # cardinality.
    historical_closure_status_count = len(historical_statuses)

    if historical_closure_status_count < 1:
        blockers.append(
            "no_historical_closure_status_fields_found_to_explain_v1400_overreach"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_final_closure_blocker_reconciliation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V1400_FINAL_FORECAST_CLOSURE_BLOCKERS_RECONCILED_VALIDATOR_OVERREACH_ONLY"
            if ready
            else "V1400_FINAL_FORECAST_CLOSURE_BLOCKER_RECONCILIATION_BLOCKED"
        ),
        "v1400_evidence":
            str(v1400_path),
        "v1400_reported_blockers":
            reported_blockers,
        "workflow_decision_occurrences":
            decision_hits,
        "decision_presence_summary": {
            decision: len(hits)
            for decision, hits in decision_hits.items()
        },
        "live_forecast_stage_binding": {
            "record_count":
                len(live_hits),
            "records":
                live_hits,
            "status":
                live_status,
            "status_path":
                live_status_path,
        },
        "historical_closure_statuses_excluded_from_live_binding":
            historical_statuses,
        "historical_closure_status_count":
            historical_closure_status_count,
        "reconciliation": {
            "missing_sublayer_documentation":
                False if all(decision_hits.values()) else None,
            "v1400_document_search_scope_was_too_narrow":
                all(decision_hits.values()),
            "v1400_stage_status_binding_included_historical_closure_metadata":
                historical_closure_status_count > 0,
            "correct_live_stage_binding_scope":
                "signalforge_current_stage_status.json -> root stages[] only",
            "workflow_mutation_required_for_reconciliation":
                False,
        },
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "RERUN_FINAL_FORECAST_LAYER_CLOSURE_WITH_CORRECTED_BINDING"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1401_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    result_path = (
        out_dir
        / "forecast_final_closure_blocker_reconciliation_v1401.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast final closure blocker reconciliation "
        "v1.0.401 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")

    print()
    print("--- workflow/current sublayer decision presence ---")
    for decision, hits in decision_hits.items():
        print(f"{decision}: {len(hits)} occurrence(s)")
        for hit in hits[:10]:
            print(
                f"  {hit['path']}:{hit['line']}"
            )

    print()
    print("--- live Forecast stage binding ---")
    print(f"live_forecast_stage_record_count: {len(live_hits)}")
    print(f"live_forecast_status_path:        {live_status_path}")
    print(f"live_forecast_status:             {live_status}")
    print(
        f"historical_closure_status_count:  "
        f"{historical_closure_status_count}"
    )

    for rec in historical_statuses[:20]:
        print(
            f"  excluded historical status: "
            f"{rec['path']}={rec['value']}"
        )

    print()
    print(
        "v1400_document_search_scope_too_narrow:"
        f"{all(decision_hits.values())}"
    )
    print(
        "v1400_live_binding_overreach:      "
        f"{historical_closure_status_count > 0}"
    )
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
