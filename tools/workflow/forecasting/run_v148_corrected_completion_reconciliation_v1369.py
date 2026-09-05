
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.369"

CORRECTED_AUTHORITY_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "required_forecast_decision_dates_current_scope_v1358.json"
)

ORIGINAL_AUTHORITY_REL = Path(
    "artifacts/current_run/"
    "04_v148_full_history_materialization_design_wide_v1256/"
    "required_forecast_decision_dates_v1256.json"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

CANONICAL_SUMMARY_REL = CANONICAL_ROOT_REL / "full_materialization_summary_v1268.json"

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_corrected_completion_reconciliation_v1369"
)

EXPECTED_REQUIRED_COUNT = 1313
EXPECTED_OLD_COUNT = 1282
EXPECTED_LAST_REQUIRED = "2026-08-21"
EXPECTED_HISTORICAL_INSERTION = "2022-01-20"
EXPECTED_RIGHT_CENSORED = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]

DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")
COMPACT_DATE_RE = re.compile(r"20\d{6}")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_date_list(obj: Any) -> list[str]:
    preferred = ("dates", "required_dates", "required_forecast_decision_dates", "target_dates")
    if isinstance(obj, dict):
        for key in preferred:
            v = obj.get(key)
            if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                return v
        for v in obj.values():
            found = find_date_list(v)
            if found:
                return found
    elif isinstance(obj, list):
        if obj and all(isinstance(x, str) and DATE_RE.fullmatch(x) for x in obj):
            return obj
        for v in obj:
            found = find_date_list(v)
            if found:
                return found
    return []


def recursive_scalar_values(obj: Any, key: str) -> list[Any]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and not isinstance(v, (dict, list)):
                out.append(v)
            out.extend(recursive_scalar_values(v, key))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(recursive_scalar_values(v, key))
    return out


def first_scalar(obj: Any, keys: tuple[str, ...]) -> Any:
    for key in keys:
        vals = recursive_scalar_values(obj, key)
        if vals:
            return vals[0]
    return None


def extract_date(text: str) -> str | None:
    m = DATE_RE.search(text)
    if m:
        return m.group(0)
    m = COMPACT_DATE_RE.search(text)
    if m:
        s = m.group(0)
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return None


def scan_date_bearing_files(root: Path) -> dict[str, list[str]]:
    by_date: dict[str, list[str]] = {}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        d = extract_date(rel)
        if d:
            by_date.setdefault(d, []).append(rel)
    for d in by_date:
        by_date[d].sort()
    return by_date


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    corrected_path = repo / CORRECTED_AUTHORITY_REL
    original_path = repo / ORIGINAL_AUTHORITY_REL
    canonical_root = repo / CANONICAL_ROOT_REL
    summary_path = repo / CANONICAL_SUMMARY_REL

    for label, path in (
        ("corrected authority", corrected_path),
        ("original authority", original_path),
        ("completion summary", summary_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    corrected = find_date_list(read_json(corrected_path))
    original = find_date_list(read_json(original_path))
    summary = read_json(summary_path)

    if not corrected:
        raise RuntimeError("corrected authority date list not found")
    if not original:
        raise RuntimeError("original authority date list not found")

    corrected_set = set(corrected)
    original_set = set(original)
    additions = sorted(corrected_set - original_set)
    removals = sorted(original_set - corrected_set)

    historical_additions = [d for d in additions if d <= "2026-07-10"]
    post_july10 = [d for d in additions if d > "2026-07-10"]

    summary_ready = first_scalar(summary, ("is_ready",))
    summary_decision = first_scalar(summary, ("decision",))
    summary_completed_if_present = first_scalar(
        summary,
        ("completed_target_dates", "completed_date_count", "completed_target_date_count"),
    )
    summary_remaining_if_present = first_scalar(
        summary,
        ("remaining_target_dates", "remaining_target_date_count"),
    )

    scan = scan_date_bearing_files(canonical_root)
    on_disk_dates = set(scan)
    missing_required = sorted(corrected_set - on_disk_dates)

    # Completion is proven by the producer ready-state plus independent exact
    # corrected-authority coverage. The summary's optional count field is not
    # required because v1268's summary schema does not guarantee that key.
    completion_proven = (
        summary_ready is True
        and len(corrected) == EXPECTED_REQUIRED_COUNT
        and corrected[-1] == EXPECTED_LAST_REQUIRED
        and len(missing_required) == 0
    )

    blockers = []

    if len(original) != EXPECTED_OLD_COUNT:
        blockers.append("original_required_count_not_1282")
    if len(corrected) != EXPECTED_REQUIRED_COUNT:
        blockers.append("corrected_required_count_not_1313")
    if corrected[-1] != EXPECTED_LAST_REQUIRED:
        blockers.append("corrected_terminal_not_2026_08_21")
    if removals:
        blockers.append("corrected_authority_removed_old_required_dates")
    if len(additions) != 31:
        blockers.append("corrected_authority_addition_count_not_31")
    if historical_additions != [EXPECTED_HISTORICAL_INSERTION]:
        blockers.append("historical_insertion_not_exact_2022_01_20")
    if len(post_july10) != 30:
        blockers.append("post_july10_addition_count_not_30")
    if corrected_set & set(EXPECTED_RIGHT_CENSORED):
        blockers.append("right_censored_date_present_in_required_authority")
    if summary_ready is not True:
        blockers.append("v1268_summary_is_ready_not_true")
    if missing_required:
        blockers.append("required_dates_missing_from_canonical_scan")

    ready = not blockers and completion_proven

    result = {
        "artifact_type": "signalforge_v148_corrected_completion_reconciliation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V148_CORRECTED_1313_DATE_MATERIALIZATION_COMPLETION_RECONCILED"
            if ready
            else "V148_CORRECTED_1313_DATE_MATERIALIZATION_COMPLETION_BLOCKED"
        ),
        "canonical_summary": str(summary_path),
        "canonical_summary_sha256": sha256_file(summary_path),
        "canonical_summary_is_ready": summary_ready,
        "canonical_summary_decision": summary_decision,
        "canonical_summary_completed_count_if_present": summary_completed_if_present,
        "canonical_summary_remaining_count_if_present": summary_remaining_if_present,
        "summary_completed_count_required_for_acceptance": False,
        "completion_authority": (
            "producer_is_ready_plus_exact_corrected_authority_partition_coverage"
        ),
        "original_required_date_count": len(original),
        "corrected_required_date_count": len(corrected),
        "corrected_last_required_date": corrected[-1],
        "required_date_addition_count": len(additions),
        "historical_additions": historical_additions,
        "post_july10_addition_count": len(post_july10),
        "right_censored_dates": EXPECTED_RIGHT_CENSORED,
        "canonical_date_bearing_date_count": len(on_disk_dates),
        "required_dates_missing_from_canonical_scan_count": len(missing_required),
        "required_dates_missing_from_canonical_scan": missing_required,
        "materialization_completion_proven": completion_proven,
        "forecast_partition_replay": False,
        "canonical_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "PROVE_OLD_1282_PARTITION_PRESERVATION_WITH_V1370_WRITE_SET_AUDIT"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1369_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "v148_corrected_completion_reconciliation_v1369.json"
    write_json(out_path, result)

    print("--- v1.4.8 corrected completion reconciliation v1.0.369 ---")
    print(f"is_ready:                              {ready}")
    print(f"decision:                              {result['decision']}")
    print(f"v1268_summary_is_ready:                {summary_ready}")
    print(f"summary_completed_count_if_present:    {summary_completed_if_present}")
    print(f"summary_count_required:                False")
    print(f"original_required_date_count:          {len(original)}")
    print(f"corrected_required_date_count:         {len(corrected)}")
    print(f"corrected_last_required_date:          {corrected[-1]}")
    print(f"required_date_addition_count:          {len(additions)}")
    print(f"historical_additions:                  {historical_additions}")
    print(f"post_july10_addition_count:            {len(post_july10)}")
    print(f"required_missing_from_canonical_scan:  {len(missing_required)}")
    print(f"materialization_completion_proven:     {completion_proven}")
    print("forecast_partition_replay:             False")
    print("workflow_mutation:                     False")
    print(f"blocker_count:                          {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                              {result['next_gate']}")
    print(f"evidence:                               {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
