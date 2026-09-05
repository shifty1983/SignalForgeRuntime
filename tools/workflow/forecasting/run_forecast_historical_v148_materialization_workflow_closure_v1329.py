
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.329"

V1328_REL = Path(
    "artifacts/current_run/"
    "04_v148_full_materialization_completion_validator_reconciliation_v1328/"
    "v148_full_materialization_completion_validator_reconciliation_v1328.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_historical_v148_materialization_workflow_closure_v1329"
)

WORKFLOW_CURRENT_REL = Path("workflow/current")

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

CLOSURE_DOC_NAME = "FORECAST_HISTORICAL_V148_MATERIALIZATION_CLOSURE.md"

BEGIN_MARKER = (
    "<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_MATERIALIZATION_V1329_BEGIN -->"
)
END_MARKER = (
    "<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_MATERIALIZATION_V1329_END -->"
)

TARGET_TOTAL = 1282
TARGET_LAST_DATE = "2026-07-10"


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
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_files(
    source_root: Path,
    snapshot_root: Path,
    names: tuple[str, ...],
) -> dict[str, Any]:
    snapshot_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest = {}

    for name in names:
        source = source_root / name

        if not source.is_file():
            raise RuntimeError(
                f"required workflow/current authority missing: {source}"
            )

        target = snapshot_root / name
        target.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        shutil.copy2(
            source,
            target,
        )

        manifest[name] = {
            "source": str(source),
            "snapshot": str(target),
            "sha256": sha256_file(source),
            "bytes": source.stat().st_size,
        }

    return manifest


def replace_bounded_section(
    text: str,
    section: str,
) -> str:
    block = (
        f"{BEGIN_MARKER}\n"
        f"{section.rstrip()}\n"
        f"{END_MARKER}"
    )

    if BEGIN_MARKER in text and END_MARKER in text:
        start = text.index(BEGIN_MARKER)
        end = (
            text.index(END_MARKER, start)
            + len(END_MARKER)
        )
        return (
            text[:start]
            + block
            + text[end:]
        )

    base = text.rstrip()

    if base:
        return base + "\n\n" + block + "\n"

    return block + "\n"


def closure_record(
    evidence_path: Path,
    evidence_sha: str,
    e1328: dict[str, Any],
) -> dict[str, Any]:
    completion = (
        e1328.get("completion_contract")
        or {}
    )

    return {
        "closure_id":
            "forecast_historical_v148_materialization_v1329",
        "sublayer":
            "historical_v148_materialization",
        "stage":
            "02_forecast",
        "status":
            "COMPLETE_ACCEPTED",
        "forecast_overall_status":
            "ACTIVE_UPDATE",
        "downstream_advance_authorized":
            False,
        "decision":
            "FORECAST_HISTORICAL_V148_MATERIALIZATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",
        "materialization": {
            "completed_target_dates":
                TARGET_TOTAL,
            "remaining_target_dates":
                0,
            "last_decision_date":
                TARGET_LAST_DATE,
            "first_new_accepted":
                completion.get(
                    "first_new_accepted"
                ),
            "last_new_accepted":
                completion.get(
                    "last_new_accepted"
                ),
        },
        "performance_lineage": {
            "optimization":
                "prepare once and reuse sorted vector for the two repeated quantiles",
            "helper_exact_parity_comparisons":
                2783,
            "helper_exact_parity_failures":
                0,
            "one_date_compute_speedup":
                1.769,
            "two_date_compute_speedup":
                1.717,
            "canonical_canary_exact_hash_parity":
                True,
            "frozen_forecast_source_mutation":
                False,
        },
        "evidence": {
            "v1328_path":
                str(evidence_path),
            "v1328_sha256":
                evidence_sha,
            "v1328_decision":
                e1328.get("decision"),
        },
        "next_gate":
            "BEGIN_PHYSICAL_FORECAST_CALIBRATION_WITHIN_FORECAST",
        "governance": {
            "close_document_mark_accepted_before_advance":
                True,
            "opportunity_or_construction_advance":
                False,
        },
    }


def ensure_json_extension(
    path: Path,
    record: dict[str, Any],
) -> dict[str, Any]:
    obj = read_json(path)

    if not isinstance(obj, dict):
        raise RuntimeError(
            f"workflow authority must be a JSON object: {path}"
        )

    extensions = obj.setdefault(
        "forecast_update_closures",
        {},
    )

    if not isinstance(extensions, dict):
        raise RuntimeError(
            f"forecast_update_closures exists but is not an object: {path}"
        )

    extensions[
        "historical_v148_materialization"
    ] = record

    # Add explicit governance mirrors without changing existing stage schema.
    obj[
        "forecast_overall_status"
    ] = "ACTIVE_UPDATE"

    obj[
        "downstream_advance_authorized"
    ] = False

    write_json(
        path,
        obj,
    )

    return obj


def markdown_section(
    evidence_path: Path,
    evidence_sha: str,
) -> str:
    return f"""## Forecast historical v1.4.8 materialization closure

**Status:** `COMPLETE_ACCEPTED`  
**Stage:** `02_forecast` remains `ACTIVE_UPDATE`  
**Downstream advance:** `NO`

The historical native-horizon Forecast v1.4.8 materialization is complete and accepted:

- Completed target dates: **1,282 / 1,282**
- Remaining target dates: **0**
- Terminal decision date: **2026-07-10**
- Native Forecast row contract on available dates: **193 symbols × 5 horizons = 965 rows**
- Horizons: **5, 10, 20, 40, 60**
- Frozen Forecast source mutation: **none**
- Canonical materialization was completed through the proven quantile-batched resumable adapter.

Performance and exact-parity evidence used to authorize completion:

- Quantile helper exact-parity comparisons: **2,783**
- Exact-parity failures: **0**
- One-date real Forecast speedup: **1.769×**
- Two-date resumable speedup: **1.717×**
- Two-date canonical canary: exact hash parity on both dates
- Full historical completion evidence: `{evidence_path}`
- Completion evidence SHA-256: `{evidence_sha}`

This closes only the **historical v1.4.8 materialization** sublayer. It does **not** close the overall Forecast stage.

Next Forecast gate: **physical Forecast calibration and out-of-sample validation**. Opportunity and Construction remain parked until Forecast is fully documented `COMPLETE_ACCEPTED`."""


def decisions_section(
    evidence_path: Path,
    evidence_sha: str,
) -> str:
    return f"""## Accepted decision — historical v1.4.8 Forecast materialization

The historical Forecast materialization sublayer is accepted as complete.

Locked facts:

1. Canonical historical Forecast materialization contains **1,282/1,282 target dates** through **2026-07-10**.
2. Remaining target dates are **0**.
3. Frozen v1.4.8 Forecast semantics/source were **not modified**.
4. The performance optimization is execution-only: repeated 5th/95th percentile quantiles reuse one prepared/sorted `global_returns` vector while preserving exact frozen quantile semantics.
5. Exact parity was proven before canonical use; canonical canary outputs matched the optimized shadow by exact file hash.
6. Historical replay/materialization performance work is closed for this Forecast update.
7. Overall `02_forecast` remains `ACTIVE_UPDATE`.
8. Downstream Opportunity/Construction advance remains unauthorized.
9. Next gate is physical Forecast calibration followed by OOS validation.
10. Evidence: `{evidence_path}` (`{evidence_sha}`)."""


def closure_document(
    evidence_path: Path,
    evidence_sha: str,
) -> str:
    return f"""# Forecast Historical v1.4.8 Materialization Closure

Status: **COMPLETE_ACCEPTED**

## Scope

This document closes the historical v1.4.8 Forecast materialization sublayer only. The overall Forecast stage remains **ACTIVE_UPDATE**.

## Accepted materialization contract

- Target dates: **1,282**
- Completed dates: **1,282**
- Remaining dates: **0**
- Historical terminal decision date: **2026-07-10**
- Active horizons at full ramp: **5, 10, 20, 40, 60**
- Full-ramp row contract: **965 Forecast rows/date = 193 symbols × 5 horizons**
- Frozen Forecast source mutation: **none**

The existing leading warm-up/horizon-ramp semantics remain preserved; this closure does not reinterpret early dates.

## Performance closure lineage

Historical replay performance was bounded and optimized without changing frozen Forecast semantics:

- v1318 low-overhead profile bound `_quantile` as the dominant hot path.
- v1320 proved the two quantiles reuse the identical `cohorts.global_returns` input.
- v1321 mechanically derived a prepare-once shadow from the frozen quantile implementation:
  - **2,783 exact parity comparisons**
  - **0 failures**
  - ~**1.999×** quantile microbenchmark speedup
- v1324 accepted a real one-date Forecast shadow:
  - exact byte/row parity
  - **1.769×** date-compute speedup
- v1325 accepted two consecutive resumable dates:
  - exact row parity on both dates
  - **1.717×** aggregate date-compute speedup
  - canonical progress unchanged
- v1326 accepted a two-date canonical canary:
  - exact output hash parity for both dates
  - frozen Forecast source unchanged
- v1328 accepted final full materialization:
  - **1,282 completed**
  - **0 remaining**
  - terminal date **2026-07-10**

## Final evidence

`{evidence_path}`

SHA-256:

`{evidence_sha}`

## Governance state

`01_state = COMPLETE_PRESERVED`

`02_forecast = ACTIVE_UPDATE`

`historical_v148_materialization = COMPLETE_ACCEPTED`

`downstream_advance_authorized = False`

No Opportunity or Construction work is authorized by this closure.

## Next gate

Begin the **physical Forecast calibration** sublayer within Forecast:

1. chronology-safe join of completed Forecast history to the already closed v1314 physical surface targets;
2. calibrate ATM IV change, 25-delta skew change, and ATM term-slope change;
3. perform out-of-sample validation against the zero-change baseline;
4. document and accept calibration/OOS;
5. only then close overall Forecast and consider downstream advance.
"""


def validate_result(
    workflow_root: Path,
    record: dict[str, Any],
) -> list[str]:
    blockers = []

    for name in REQUIRED_WORKFLOW_FILES:
        path = workflow_root / name

        if not path.is_file():
            blockers.append(
                f"missing_workflow_authority:{name}"
            )
            continue

        if path.suffix.lower() == ".json":
            try:
                obj = read_json(path)
            except Exception as exc:
                blockers.append(
                    f"json_unreadable:{name}:{type(exc).__name__}"
                )
                continue

            rec = (
                obj.get(
                    "forecast_update_closures",
                    {},
                )
                .get(
                    "historical_v148_materialization"
                )
                if isinstance(obj, dict)
                else None
            )

            if not isinstance(rec, dict):
                blockers.append(
                    f"closure_record_missing:{name}"
                )
                continue

            if rec.get("status") != "COMPLETE_ACCEPTED":
                blockers.append(
                    f"closure_status_not_accepted:{name}"
                )

            if rec.get("forecast_overall_status") != "ACTIVE_UPDATE":
                blockers.append(
                    f"forecast_overall_not_active_update:{name}"
                )

            if rec.get("downstream_advance_authorized") is not False:
                blockers.append(
                    f"downstream_advance_not_false:{name}"
                )

            if obj.get("forecast_overall_status") != "ACTIVE_UPDATE":
                blockers.append(
                    f"top_level_forecast_status_not_active_update:{name}"
                )

            if obj.get("downstream_advance_authorized") is not False:
                blockers.append(
                    f"top_level_downstream_advance_not_false:{name}"
                )

        else:
            text = path.read_text(
                encoding="utf-8",
                errors="ignore",
            )

            if BEGIN_MARKER not in text or END_MARKER not in text:
                blockers.append(
                    f"markdown_closure_marker_missing:{name}"
                )

    closure_doc = workflow_root / CLOSURE_DOC_NAME

    if not closure_doc.is_file():
        blockers.append(
            f"closure_document_missing:{CLOSURE_DOC_NAME}"
        )

    return blockers


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    evidence_path = repo / V1328_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1328 materialization completion evidence: "
            f"{evidence_path}"
        )

    e1328 = read_json(
        evidence_path
    )

    if (
        e1328.get("decision")
        != "V148_OPTIMIZED_FULL_HISTORICAL_MATERIALIZATION_COMPLETE"
    ):
        raise RuntimeError(
            "v1328 materialization completion is not accepted"
        )

    if e1328.get("blocker_count") != 0:
        raise RuntimeError(
            "v1328 materialization completion has blockers"
        )

    if e1328.get("canonical_materialization_complete") is not True:
        raise RuntimeError(
            "v1328 canonical materialization is not complete"
        )

    completion = (
        e1328.get("completion_contract")
        or {}
    )

    if (
        completion.get("final_completed_target_dates")
        != TARGET_TOTAL
    ):
        raise RuntimeError(
            "v1328 final completed target-date count is not 1282"
        )

    if (
        completion.get("final_remaining_target_dates")
        != 0
    ):
        raise RuntimeError(
            "v1328 final remaining target-date count is not zero"
        )

    if (
        completion.get("final_decision_date")
        != TARGET_LAST_DATE
    ):
        raise RuntimeError(
            "v1328 final decision date is not 2026-07-10"
        )

    workflow_root = (
        repo / WORKFLOW_CURRENT_REL
    ).resolve()

    if not workflow_root.is_dir():
        raise RuntimeError(
            f"workflow/current missing: {workflow_root}"
        )

    out_dir = (
        repo / OUT_REL
    ).resolve()

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    snapshot_root = (
        out_dir
        / "workflow_current_before"
    )

    if snapshot_root.exists():
        shutil.rmtree(
            snapshot_root
        )

    before_manifest = snapshot_files(
        workflow_root,
        snapshot_root,
        REQUIRED_WORKFLOW_FILES,
    )

    evidence_sha = sha256_file(
        evidence_path
    )

    record = closure_record(
        evidence_path,
        evidence_sha,
        e1328,
    )

    readme_path = (
        workflow_root
        / "README.md"
    )

    readme_path.write_text(
        replace_bounded_section(
            readme_path.read_text(
                encoding="utf-8",
                errors="ignore",
            ),
            markdown_section(
                evidence_path,
                evidence_sha,
            ),
        ),
        encoding="utf-8",
    )

    decisions_path = (
        workflow_root
        / "DECISIONS.md"
    )

    decisions_path.write_text(
        replace_bounded_section(
            decisions_path.read_text(
                encoding="utf-8",
                errors="ignore",
            ),
            decisions_section(
                evidence_path,
                evidence_sha,
            ),
        ),
        encoding="utf-8",
    )

    for name in REQUIRED_WORKFLOW_FILES:
        if not name.endswith(".json"):
            continue

        ensure_json_extension(
            workflow_root / name,
            record,
        )

    closure_doc_path = (
        workflow_root
        / CLOSURE_DOC_NAME
    )

    closure_doc_path.write_text(
        closure_document(
            evidence_path,
            evidence_sha,
        ),
        encoding="utf-8",
    )

    blockers = validate_result(
        workflow_root,
        record,
    )

    after_manifest = {}

    for name in REQUIRED_WORKFLOW_FILES:
        path = workflow_root / name
        after_manifest[name] = {
            "path": str(path),
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
            "changed_from_before": (
                sha256_file(path)
                != before_manifest[name]["sha256"]
            ),
        }

    after_manifest[
        CLOSURE_DOC_NAME
    ] = {
        "path": str(closure_doc_path),
        "sha256": sha256_file(
            closure_doc_path
        ),
        "bytes": closure_doc_path.stat().st_size,
        "changed_from_before":
            True,
    }

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_historical_v148_materialization_workflow_closure",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "FORECAST_HISTORICAL_V148_MATERIALIZATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED"
            if ready
            else
            "FORECAST_HISTORICAL_V148_MATERIALIZATION_WORKFLOW_CLOSURE_BLOCKED"
        ),
        "closed_sublayer":
            "historical_v148_materialization",
        "closed_sublayer_status":
            "COMPLETE_ACCEPTED"
            if ready
            else
            "BLOCKED",
        "forecast_overall_status":
            "ACTIVE_UPDATE",
        "downstream_advance_authorized":
            False,
        "materialization": {
            "completed_target_dates":
                TARGET_TOTAL,
            "remaining_target_dates":
                0,
            "last_decision_date":
                TARGET_LAST_DATE,
        },
        "source_evidence":
            str(evidence_path),
        "source_evidence_sha256":
            evidence_sha,
        "workflow_before_snapshot":
            str(snapshot_root),
        "workflow_before_manifest":
            before_manifest,
        "workflow_after_manifest":
            after_manifest,
        "closure_document":
            str(closure_doc_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "BEGIN_PHYSICAL_FORECAST_CALIBRATION_WITHIN_FORECAST"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_WORKFLOW_DOCUMENTATION_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "forecast_historical_v148_materialization_workflow_closure_v1329.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Forecast historical v1.4.8 materialization workflow closure v1.0.329 ---"
    )
    print(
        f"repository root:              "
        f"{repo}"
    )
    print(
        f"workflow/current:             "
        f"{workflow_root}"
    )
    print(
        f"v1328 evidence:               "
        f"{evidence_path}"
    )
    print(
        f"completed target dates:       "
        f"{TARGET_TOTAL}"
    )
    print(
        "remaining target dates:       0"
    )
    print(
        f"last decision date:           "
        f"{TARGET_LAST_DATE}"
    )
    print(
        "historical replay rerun:      NO"
    )
    print(
        "Forecast overall closure:     NO"
    )
    print(
        "downstream advance:           NO"
    )
    print()

    print(
        "--- workflow/current mutation ---"
    )

    for name, rec in after_manifest.items():
        print(
            f"{name}: "
            f"sha256={rec['sha256']} "
            f"changed={rec['changed_from_before']}"
        )

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{result['decision']}"
    )
    print(
        f"closed_sublayer_status:       "
        f"{result['closed_sublayer_status']}"
    )
    print(
        "forecast_overall_status:      ACTIVE_UPDATE"
    )
    print(
        "downstream_advance_authorized: False"
    )
    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"next_gate:                    "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                     "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
