
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.371"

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

V1358_AUTH_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "required_forecast_decision_dates_current_scope_v1358.json"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_reconciled_historical_materialization_validation_v1371"
)

EXPECTED_REQUIRED_COUNT = 1313
EXPECTED_LAST_REQUIRED = "2026-08-21"
EXPECTED_PHYSICAL_ALL_DATE = "2026-08-27"
EXPECTED_ADDITIONS = 31
EXPECTED_HISTORICAL_INSERTION = "2022-01-20"
EXPECTED_POST_JULY10_COUNT = 30
EXPECTED_RIGHT_CENSORED = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]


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


def find_date_list(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        for key in (
            "dates",
            "required_dates",
            "required_forecast_decision_dates",
            "target_dates",
        ):
            v = obj.get(key)
            if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                return v
        for v in obj.values():
            found = find_date_list(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_date_list(v)
            if found:
                return found
    return []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1369_path = repo / V1369_REL
    v1370_path = repo / V1370_REL
    authority_path = repo / V1358_AUTH_REL
    canonical_root = repo / CANONICAL_ROOT_REL

    for label, path in (
        ("v1369 completion evidence", v1369_path),
        ("v1370 preservation evidence", v1370_path),
        ("v1358 corrected authority", authority_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    if not canonical_root.is_dir():
        raise RuntimeError(f"canonical materialization root missing: {canonical_root}")

    v1369 = read_json(v1369_path)
    v1370 = read_json(v1370_path)
    authority = read_json(authority_path)

    dates = find_date_list(authority)
    if not dates:
        raise RuntimeError("could not bind corrected v1358 date list")

    blockers = []

    if v1369.get("is_ready") is not True:
        blockers.append("v1369_not_ready")

    if v1369.get("decision") != "V148_CORRECTED_1313_DATE_MATERIALIZATION_COMPLETION_RECONCILED":
        blockers.append("v1369_decision_not_reconciled_completion")

    if v1369.get("materialization_completion_proven") is not True:
        blockers.append("v1369_materialization_completion_not_proven")

    if v1369.get("corrected_required_date_count") != EXPECTED_REQUIRED_COUNT:
        blockers.append("v1369_corrected_required_count_not_1313")

    if v1369.get("corrected_last_required_date") != EXPECTED_LAST_REQUIRED:
        blockers.append("v1369_corrected_terminal_not_2026_08_21")

    if v1369.get("required_date_addition_count") != EXPECTED_ADDITIONS:
        blockers.append("v1369_addition_count_not_31")

    if v1369.get("historical_additions") != [EXPECTED_HISTORICAL_INSERTION]:
        blockers.append("v1369_historical_insertion_not_exact")

    if v1369.get("post_july10_addition_count") != EXPECTED_POST_JULY10_COUNT:
        blockers.append("v1369_post_july10_count_not_30")

    if v1369.get("required_dates_missing_from_canonical_scan_count") != 0:
        blockers.append("v1369_missing_required_dates_nonzero")

    if v1370.get("is_ready") is not True:
        blockers.append("v1370_not_ready")

    if v1370.get("decision") != "OLD_1282_ACCEPTED_PARTITIONS_OUTSIDE_CORRECTED_RESUME_WRITE_SET":
        blockers.append("v1370_decision_not_write_set_preservation")

    if v1370.get("old_required_date_count") != 1282:
        blockers.append("v1370_old_required_count_not_1282")

    if v1370.get("corrected_required_date_count") != EXPECTED_REQUIRED_COUNT:
        blockers.append("v1370_corrected_required_count_not_1313")

    if v1370.get("old_dates_subset_of_corrected") is not True:
        blockers.append("v1370_old_dates_not_subset_of_corrected")

    if v1370.get("additive_date_count") != EXPECTED_ADDITIONS:
        blockers.append("v1370_additive_count_not_31")

    if v1370.get("preservation_claim_type") != "write_set_semantic_preservation":
        blockers.append("v1370_preservation_claim_type_unexpected")

    if v1370.get("byte_for_byte_snapshot_claim") is not False:
        blockers.append("v1370_byte_snapshot_claim_should_be_false")

    if v1370.get("forecast_partition_replay") is not False:
        blockers.append("v1370_reports_forecast_replay")

    if len(dates) != EXPECTED_REQUIRED_COUNT:
        blockers.append("v1358_authority_count_not_1313")

    if dates[-1] != EXPECTED_LAST_REQUIRED:
        blockers.append("v1358_authority_terminal_not_2026_08_21")

    if any(d in set(dates) for d in EXPECTED_RIGHT_CENSORED):
        blockers.append("right_censored_dates_in_required_authority")

    ready = not blockers

    result = {
        "artifact_type": "signalforge_v148_reconciled_historical_materialization_validation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V148_HISTORICAL_MATERIALIZATION_1313_DATE_SCOPE_VALIDATED_READY_FOR_WORKFLOW_RECLOSURE"
            if ready
            else "V148_HISTORICAL_MATERIALIZATION_1313_DATE_SCOPE_VALIDATION_BLOCKED"
        ),
        "completion_evidence_v1369": str(v1369_path),
        "completion_evidence_v1369_sha256": sha256_file(v1369_path),
        "preservation_evidence_v1370": str(v1370_path),
        "preservation_evidence_v1370_sha256": sha256_file(v1370_path),
        "corrected_date_authority_v1358": str(authority_path),
        "corrected_date_authority_v1358_sha256": sha256_file(authority_path),
        "canonical_materialization_root": str(canonical_root),
        "required_date_count": len(dates),
        "last_required_date": dates[-1],
        "physical_all_date_terminal": EXPECTED_PHYSICAL_ALL_DATE,
        "right_censored_excluded_dates": EXPECTED_RIGHT_CENSORED,
        "required_date_addition_count": EXPECTED_ADDITIONS,
        "historical_recovered_date": EXPECTED_HISTORICAL_INSERTION,
        "post_july10_required_addition_count": EXPECTED_POST_JULY10_COUNT,
        "materialization_completion_proven": v1369.get("materialization_completion_proven"),
        "old_partition_preservation_claim_type": v1370.get("preservation_claim_type"),
        "old_partition_write_set_preservation_proven": v1370.get("is_ready") is True,
        "byte_for_byte_snapshot_claim": False,
        "historical_forecast_replay_required": False,
        "canonical_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BUILD_ATOMIC_WORKFLOW_CURRENT_HISTORICAL_V148_RECLOSURE"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1371_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = out_dir / "v148_reconciled_historical_materialization_validation_v1371.json"
    write_json(out_path, result)

    print("--- v1.4.8 reconciled historical materialization validation v1.0.371 ---")
    print(f"is_ready:                              {ready}")
    print(f"decision:                              {result['decision']}")
    print(f"required_date_count:                   {len(dates)}")
    print(f"last_required_date:                    {dates[-1]}")
    print(f"physical_all_date_terminal:            {EXPECTED_PHYSICAL_ALL_DATE}")
    print(f"right_censored_excluded_dates:         {EXPECTED_RIGHT_CENSORED}")
    print(f"materialization_completion_proven:     {result['materialization_completion_proven']}")
    print(f"old_partition_preservation_claim:      {result['old_partition_preservation_claim_type']}")
    print(f"old_partition_write_set_proven:        {result['old_partition_write_set_preservation_proven']}")
    print(f"byte_for_byte_snapshot_claim:          False")
    print(f"historical_forecast_replay_required:   False")
    print(f"workflow_mutation:                     False")
    print(f"blocker_count:                          {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                              {result['next_gate']}")
    print(f"evidence:                               {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
