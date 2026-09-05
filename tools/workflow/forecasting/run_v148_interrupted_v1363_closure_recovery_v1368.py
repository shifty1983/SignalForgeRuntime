
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.368"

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

V1363_DIR_REL = Path(
    "artifacts/current_run/"
    "04_v148_single_historical_gap_recovery_materialization_v1363"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_interrupted_v1363_closure_recovery_v1368"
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
    preferred_keys = (
        "dates",
        "required_dates",
        "required_forecast_decision_dates",
        "target_dates",
    )

    if isinstance(obj, dict):
        for key in preferred_keys:
            value = obj.get(key)
            if isinstance(value, list) and value and all(isinstance(x, str) for x in value):
                return value

        for value in obj.values():
            found = find_date_list(value)
            if found:
                return found

    elif isinstance(obj, list):
        if obj and all(isinstance(x, str) and DATE_RE.fullmatch(x) for x in obj):
            return obj

        for value in obj:
            found = find_date_list(value)
            if found:
                return found

    return []


def recursive_scalars(obj: Any, key: str) -> list[Any]:
    out = []

    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and not isinstance(v, (dict, list)):
                out.append(v)
            out.extend(recursive_scalars(v, key))

    elif isinstance(obj, list):
        for v in obj:
            out.extend(recursive_scalars(v, key))

    return out


def first_scalar(obj: Any, keys: tuple[str, ...]) -> Any:
    for key in keys:
        values = recursive_scalars(obj, key)
        if values:
            return values[0]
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
        date = extract_date(rel)

        if date:
            by_date.setdefault(date, []).append(rel)

    for date in by_date:
        by_date[date].sort()

    return by_date


def scan_v1363_survivors(root: Path) -> dict[str, Any]:
    result = {
        "directory_exists": root.is_dir(),
        "files": [],
        "preservation_true_hits": [],
        "preservation_false_hits": [],
        "snapshot_like_files": [],
    }

    if not root.is_dir():
        return result

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue

        rec = {
            "path": str(path),
            "relative_path": str(path.relative_to(root)),
            "size_bytes": path.stat().st_size,
        }

        result["files"].append(rec)

        low = path.name.lower()
        if any(
            token in low
            for token in (
                "snapshot",
                "preserv",
                "preexisting",
                "manifest",
                "summary",
                "evidence",
            )
        ):
            result["snapshot_like_files"].append(rec)

        if path.suffix.lower() != ".json":
            continue

        try:
            obj = read_json(path)
        except Exception:
            continue

        for key in (
            "preexisting_partitions_unchanged",
            "old_partitions_unchanged",
            "preexisting_files_unchanged",
        ):
            for value in recursive_scalars(obj, key):
                hit = {
                    "path": str(path),
                    "key": key,
                    "value": value,
                }

                if value is True:
                    result["preservation_true_hits"].append(hit)

                elif value is False:
                    result["preservation_false_hits"].append(hit)

    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()

    repo = Path(args.repo).resolve()

    corrected_path = (repo / CORRECTED_AUTHORITY_REL).resolve()
    original_path = (repo / ORIGINAL_AUTHORITY_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()
    summary_path = (repo / CANONICAL_SUMMARY_REL).resolve()
    v1363_dir = (repo / V1363_DIR_REL).resolve()

    for label, path in (
        ("corrected v1358 authority", corrected_path),
        ("original v1256 authority", original_path),
        ("v1268 completion summary", summary_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    if not canonical_root.is_dir():
        raise RuntimeError(f"canonical materialization root missing: {canonical_root}")

    corrected_obj = read_json(corrected_path)
    original_obj = read_json(original_path)
    summary = read_json(summary_path)

    corrected_dates = find_date_list(corrected_obj)
    original_dates = find_date_list(original_obj)

    if not corrected_dates:
        raise RuntimeError(f"no date list found in corrected authority: {corrected_path}")

    if not original_dates:
        raise RuntimeError(f"no date list found in original authority: {original_path}")

    corrected_set = set(corrected_dates)
    original_set = set(original_dates)

    additions = sorted(corrected_set - original_set)
    removals = sorted(original_set - corrected_set)

    historical_additions = [
        d for d in additions if d <= "2026-07-10"
    ]
    post_july10_additions = [
        d for d in additions if d > "2026-07-10"
    ]

    summary_ready = first_scalar(summary, ("is_ready",))
    summary_decision = first_scalar(summary, ("decision",))
    summary_completed = first_scalar(
        summary,
        ("completed_target_dates", "completed_date_count"),
    )
    summary_remaining = first_scalar(
        summary,
        ("remaining_target_dates", "remaining_target_date_count"),
    )
    summary_last = first_scalar(
        summary,
        ("last_decision_date", "latest_completed_date", "last_completed_date"),
    )

    date_scan = scan_date_bearing_files(canonical_root)
    on_disk_dates = set(date_scan.keys())
    missing_required = sorted(corrected_set - on_disk_dates)

    v1363_survivors = scan_v1363_survivors(v1363_dir)
    preservation_proven = bool(v1363_survivors["preservation_true_hits"])

    blockers = []

    if len(original_dates) != EXPECTED_OLD_COUNT:
        blockers.append("original_v1256_required_date_count_not_1282")

    if len(corrected_dates) != EXPECTED_REQUIRED_COUNT:
        blockers.append("corrected_v1358_required_date_count_not_1313")

    if corrected_dates[-1] != EXPECTED_LAST_REQUIRED:
        blockers.append("corrected_v1358_terminal_not_2026_08_21")

    if removals:
        blockers.append("corrected_authority_removed_old_required_dates")

    if len(additions) != 31:
        blockers.append("corrected_authority_addition_count_not_31")

    if historical_additions != [EXPECTED_HISTORICAL_INSERTION]:
        blockers.append("historical_addition_not_exact_2022_01_20")

    if len(post_july10_additions) != 30:
        blockers.append("post_july10_addition_count_not_30")

    if any(d in corrected_set for d in EXPECTED_RIGHT_CENSORED):
        blockers.append("right_censored_date_present_in_required_authority")

    if summary_ready is not True:
        blockers.append("v1268_summary_is_ready_not_true")

    if summary_completed != EXPECTED_REQUIRED_COUNT:
        blockers.append("v1268_completed_target_dates_not_1313")

    if summary_remaining not in (None, 0):
        blockers.append("v1268_remaining_target_dates_nonzero")

    if missing_required:
        blockers.append("required_dates_missing_from_canonical_date_scan")

    if v1363_survivors["preservation_false_hits"]:
        blockers.append("surviving_v1363_evidence_reports_partition_mutation")

    materialization_complete = not any(
        blocker in blockers
        for blocker in (
            "corrected_v1358_required_date_count_not_1313",
            "corrected_v1358_terminal_not_2026_08_21",
            "v1268_summary_is_ready_not_true",
            "v1268_completed_target_dates_not_1313",
            "v1268_remaining_target_dates_nonzero",
            "required_dates_missing_from_canonical_date_scan",
        )
    )

    if blockers:
        decision = "V148_INTERRUPTED_V1363_CLOSURE_RECOVERY_V1368_BLOCKED"
        next_gate = "RECONCILE_ONLY_REPORTED_V1368_BLOCKERS"
    elif preservation_proven:
        decision = (
            "V148_INTERRUPTED_V1363_CLOSURE_RECOVERED_"
            "1313_COMPLETE_PRESERVATION_PROVEN"
        )
        next_gate = "RUN_RECONCILED_V1364_FROM_V1368"
    else:
        decision = (
            "V148_INTERRUPTED_V1363_CLOSURE_RECOVERED_"
            "1313_COMPLETE_PRESERVATION_EVIDENCE_PENDING"
        )
        next_gate = (
            "PROVE_OLD_1282_PARTITION_PRESERVATION_FROM_"
            "PRODUCER_WRITE_SET_WITHOUT_REPLAY"
        )

    out_dir = (repo / OUT_REL).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    result = {
        "artifact_type": "signalforge_v148_interrupted_v1363_closure_recovery",
        "runtime_version": VERSION,
        "is_ready": not blockers,
        "materialization_complete": materialization_complete,
        "decision": decision,
        "corrected_authority": str(corrected_path),
        "corrected_authority_sha256": sha256_file(corrected_path),
        "original_authority": str(original_path),
        "original_authority_sha256": sha256_file(original_path),
        "canonical_root": str(canonical_root),
        "canonical_summary": str(summary_path),
        "canonical_summary_sha256": sha256_file(summary_path),
        "canonical_summary_is_ready": summary_ready,
        "canonical_summary_decision": summary_decision,
        "canonical_summary_completed_target_dates": summary_completed,
        "canonical_summary_remaining_target_dates": summary_remaining,
        "canonical_summary_last_decision_date": summary_last,
        "original_required_date_count": len(original_dates),
        "corrected_required_date_count": len(corrected_dates),
        "corrected_first_required_date": corrected_dates[0],
        "corrected_last_required_date": corrected_dates[-1],
        "required_date_addition_count": len(additions),
        "required_date_additions": additions,
        "required_date_removal_count": len(removals),
        "required_date_removals": removals,
        "historical_additions": historical_additions,
        "post_july10_addition_count": len(post_july10_additions),
        "post_july10_additions": post_july10_additions,
        "right_censored_dates": EXPECTED_RIGHT_CENSORED,
        "right_censored_required_membership": sorted(
            corrected_set & set(EXPECTED_RIGHT_CENSORED)
        ),
        "canonical_date_bearing_date_count": len(on_disk_dates),
        "required_dates_missing_from_canonical_scan_count": len(missing_required),
        "required_dates_missing_from_canonical_scan": missing_required,
        "v1363_directory": str(v1363_dir),
        "v1363_wrapper_closing_evidence_present": (
            v1363_dir
            / "v148_single_historical_gap_recovery_materialization_v1363.json"
        ).is_file(),
        "v1363_survivor_inventory": v1363_survivors,
        "preexisting_partitions_preservation_proven": preservation_proven,
        "wrapper_interruption_reconciled_without_replay": True,
        "forecast_partition_replay": False,
        "canonical_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
    }

    result_path = (
        out_dir
        / "v148_interrupted_v1363_closure_recovery_v1368.json"
    )
    write_json(result_path, result)

    print("--- v1.4.8 interrupted v1363 closure recovery v1.0.368 ---")
    print(f"is_ready:                              {result['is_ready']}")
    print(f"decision:                              {decision}")
    print(f"original_required_date_count:          {len(original_dates)}")
    print(f"corrected_required_date_count:         {len(corrected_dates)}")
    print(f"corrected_last_required_date:          {corrected_dates[-1]}")
    print(f"required_date_addition_count:          {len(additions)}")
    print(f"historical_additions:                  {historical_additions}")
    print(f"post_july10_addition_count:            {len(post_july10_additions)}")
    print(f"v1268_summary_is_ready:                {summary_ready}")
    print(f"v1268_completed_target_dates:          {summary_completed}")
    print(f"required_missing_from_canonical_scan:  {len(missing_required)}")
    print(
        "v1363_wrapper_closing_evidence:         "
        f"{result['v1363_wrapper_closing_evidence_present']}"
    )
    print(
        "preexisting_partitions_preservation:    "
        + (
            "PROVEN"
            if preservation_proven
            else "PENDING_NARROW_WRITE_SET_PROOF"
        )
    )
    print("forecast_partition_replay:             False")
    print("canonical_mutation:                    False")
    print("workflow_mutation:                     False")
    print(f"blocker_count:                          {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                              {next_gate}")
    print(f"evidence:                               {result_path}")

    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
