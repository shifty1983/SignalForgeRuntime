
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.328"

V1327_REL = Path(
    "artifacts/current_run/"
    "04_v148_optimized_full_materialization_completion_v1327/"
    "v148_optimized_full_materialization_completion_v1327.json"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_full_materialization_completion_validator_reconciliation_v1328"
)

TARGET_TOTAL = 1282
TARGET_LAST_DATE = "2026-07-10"

EXPECTED_V1327_BLOCKERS = {
    "controlled_stop_completed:None!=1282",
    "controlled_stop_remaining:None!=0",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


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


def extract_progress_semantics(obj: Any) -> dict[str, Any]:
    found: dict[str, list[Any]] = {
        "completed": [],
        "remaining": [],
        "last_date": [],
        "total": [],
    }

    completed_keys = {
        "completed_target_dates",
        "completed_dates",
        "completed_count",
        "validated_completed_dates",
    }
    remaining_keys = {
        "remaining_target_dates",
        "remaining_dates",
        "remaining_count",
    }
    last_date_keys = {
        "last_completed_date",
        "last_decision_date",
        "last_date",
    }
    total_keys = {
        "target_eligible_dates",
        "target_total_dates",
        "total_target_dates",
        "total_dates",
    }

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            for key, value in x.items():
                low = str(key).strip().lower()

                if low in completed_keys and isinstance(value, (int, float)):
                    found["completed"].append(int(value))

                if low in remaining_keys and isinstance(value, (int, float)):
                    found["remaining"].append(int(value))

                if low in last_date_keys and isinstance(value, str):
                    found["last_date"].append(value[:10])

                if low in total_keys and isinstance(value, (int, float)):
                    found["total"].append(int(value))

                walk(value)

        elif isinstance(x, list):
            for item in x:
                walk(item)

    walk(obj)

    return {
        key: sorted(set(values), key=lambda v: str(v))
        for key, values in found.items()
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = repo / V1327_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1327 completion evidence: {evidence_path}"
        )

    e1327 = read_json(evidence_path)

    if (
        e1327.get("decision")
        != "V148_OPTIMIZED_FULL_HISTORICAL_MATERIALIZATION_BLOCKED"
    ):
        raise RuntimeError(
            f"unexpected v1327 decision: {e1327.get('decision')}"
        )

    reported = set(e1327.get("blockers") or [])

    if reported != EXPECTED_V1327_BLOCKERS:
        raise RuntimeError(
            "v1327 blocker set differs from the exact validator-only "
            f"reconciliation authorized here: {sorted(reported)}"
        )

    blockers = []

    completed_before = e1327.get("completed_before")
    remaining_before = e1327.get("remaining_before")
    new_count = e1327.get("new_accepted_date_count")
    first_new = e1327.get("first_new_accepted") or {}
    last_new = e1327.get("last_new_accepted") or {}
    progress_before = e1327.get("progress_before") or {}
    progress_after = e1327.get("progress_after") or {}

    try:
        completed_before_i = int(completed_before)
        remaining_before_i = int(remaining_before)
        new_count_i = int(new_count)
    except Exception:
        raise RuntimeError(
            "v1327 completion counters are not parseable integers"
        )

    if completed_before_i + remaining_before_i != TARGET_TOTAL:
        blockers.append(
            f"starting_counts_do_not_sum_to_target:"
            f"{completed_before_i}+{remaining_before_i}!={TARGET_TOTAL}"
        )

    if new_count_i != remaining_before_i:
        blockers.append(
            f"new_accepted_date_count:{new_count_i}!={remaining_before_i}"
        )

    if first_new:
        try:
            first_completed = int(first_new.get("completed"))
        except Exception:
            first_completed = None

        if first_completed != completed_before_i + 1:
            blockers.append(
                f"first_new_completed:{first_completed}!="
                f"{completed_before_i + 1}"
            )
    else:
        blockers.append("first_new_accepted_missing")

    if not last_new:
        blockers.append("last_new_accepted_missing")
    else:
        if last_new.get("decision_date") != TARGET_LAST_DATE:
            blockers.append(
                f"last_new_date:{last_new.get('decision_date')}!="
                f"{TARGET_LAST_DATE}"
            )

        try:
            final_completed = int(last_new.get("completed"))
        except Exception:
            final_completed = None

        try:
            final_remaining = int(last_new.get("remaining"))
        except Exception:
            final_remaining = None

        if final_completed != TARGET_TOTAL:
            blockers.append(
                f"final_completed:{final_completed}!={TARGET_TOTAL}"
            )

        if final_remaining != 0:
            blockers.append(
                f"final_remaining:{final_remaining}!=0"
            )

        if int(last_new.get("rows", -1)) != 965:
            blockers.append(
                f"final_rows:{last_new.get('rows')}!=965"
            )

        if last_new.get("horizons") != [5, 10, 20, 40, 60]:
            blockers.append(
                f"final_horizons:{last_new.get('horizons')}"
            )

    before_sha = progress_before.get("sha256")
    after_sha = progress_after.get("sha256")

    if not before_sha or not after_sha:
        blockers.append("v1327_progress_sha_missing")
    elif before_sha == after_sha:
        blockers.append("v1327_progress_did_not_advance")

    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()
    progress_path = canonical_root / "full_materialization_progress_v1268.json"

    if not progress_path.is_file():
        blockers.append(
            f"canonical_progress_missing:{progress_path}"
        )
        progress_semantics = {}
        current_progress_sha = None
    else:
        current_progress_sha = sha256_file(progress_path)

        if after_sha and current_progress_sha != after_sha:
            blockers.append(
                "canonical_progress_changed_since_v1327:"
                f"{current_progress_sha}!={after_sha}"
            )

        try:
            progress_obj = read_json(progress_path)
            progress_semantics = extract_progress_semantics(progress_obj)
        except Exception as exc:
            progress_semantics = {}
            blockers.append(
                f"canonical_progress_json_unreadable:{type(exc).__name__}"
            )

    if progress_semantics:
        completed_values = progress_semantics.get("completed") or []
        remaining_values = progress_semantics.get("remaining") or []
        last_date_values = progress_semantics.get("last_date") or []
        total_values = progress_semantics.get("total") or []

        if completed_values and TARGET_TOTAL not in completed_values:
            blockers.append(
                f"canonical_progress_completed_values:{completed_values}"
            )

        if remaining_values and 0 not in remaining_values:
            blockers.append(
                f"canonical_progress_remaining_values:{remaining_values}"
            )

        if last_date_values and TARGET_LAST_DATE not in last_date_values:
            blockers.append(
                f"canonical_progress_last_date_values:{last_date_values}"
            )

        if total_values and TARGET_TOTAL not in total_values:
            blockers.append(
                f"canonical_progress_total_values:{total_values}"
            )

    if e1327.get("frozen_forecast_source_mutation") is not False:
        blockers.append(
            "v1327_frozen_forecast_source_mutation_not_false"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_full_materialization_completion_validator_reconciliation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V148_OPTIMIZED_FULL_HISTORICAL_MATERIALIZATION_COMPLETE"
            if ready
            else
            "V148_FULL_MATERIALIZATION_COMPLETION_VALIDATOR_RECONCILIATION_BLOCKED"
        ),
        "source_evidence": str(evidence_path),
        "source_evidence_sha256": sha256_file(evidence_path),
        "reconciled_v1327_blockers": sorted(reported),
        "validator_defect": {
            "description":
                "v1327 required 'controlled operational stop' summary lines "
                "that the accepted v1269 runner does not emit when the "
                "remaining-date count reaches zero. The accepted-date stream "
                "already proved the terminal completed/remaining counters.",
            "historical_replay_rerun": False,
            "forecast_source_mutation": False,
        },
        "completion_contract": {
            "completed_before": completed_before_i,
            "remaining_before": remaining_before_i,
            "new_accepted_date_count": new_count_i,
            "first_new_accepted": first_new,
            "last_new_accepted": last_new,
            "final_completed_target_dates": TARGET_TOTAL,
            "final_remaining_target_dates": 0,
            "final_decision_date": TARGET_LAST_DATE,
        },
        "canonical_progress": {
            "path": str(progress_path),
            "v1327_before_sha256": before_sha,
            "v1327_after_sha256": after_sha,
            "current_sha256": current_progress_sha,
            "semantic_fields": progress_semantics,
        },
        "frozen_forecast_source_mutation": False,
        "canonical_materialization_complete": ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "DOCUMENT_AND_MARK_HISTORICAL_V148_MATERIALIZATION_SUBLAYER_COMPLETE_ACCEPTED"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_COMPLETION_VALIDATOR_RECONCILIATION_BLOCKER"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    result_path = (
        out_dir
        / "v148_full_materialization_completion_validator_reconciliation_v1328.json"
    )
    write_json(result_path, result)

    print(
        "--- v1.4.8 full materialization completion validator reconciliation v1.0.328 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1327 evidence:               {evidence_path}")
    print("historical Forecast rerun:    NO")
    print("frozen Forecast source mutation: NO")
    print()
    print("--- terminal materialization evidence ---")
    print(f"completed before:             {completed_before_i}")
    print(f"remaining before:             {remaining_before_i}")
    print(f"new accepted dates:           {new_count_i}")
    print(
        f"final accepted date:          "
        f"{last_new.get('decision_date')}"
    )
    print(
        f"final accepted completed:     "
        f"{last_new.get('completed')}"
    )
    print(
        f"final accepted remaining:     "
        f"{last_new.get('remaining')}"
    )
    print(
        f"canonical progress current sha256: "
        f"{current_progress_sha}"
    )
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(
        f"reconciled_blocker_count:     "
        f"{len(reported)}"
    )
    print(
        f"completed_target_dates:       "
        f"{TARGET_TOTAL if ready else None}"
    )
    print(
        f"remaining_target_dates:       "
        f"{0 if ready else None}"
    )
    print(
        f"last_decision_date:           "
        f"{TARGET_LAST_DATE if ready else last_new.get('decision_date')}"
    )
    print(
        f"canonical_materialization_complete: "
        f"{ready}"
    )
    print("historical_replay_rerun:      False")
    print("frozen_forecast_source_mutation: False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
