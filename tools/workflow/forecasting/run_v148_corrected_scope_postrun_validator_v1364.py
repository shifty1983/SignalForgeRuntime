
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.364"

V1358_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "v1256_corrected_current_scope_date_authority_v1358.json"
)

V1363_REL = Path(
    "artifacts/current_run/"
    "04_v148_single_historical_gap_recovery_materialization_v1363/"
    "v148_single_historical_gap_recovery_materialization_v1363.json"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_corrected_scope_postrun_validator_v1364"
)

EXPECTED_REQUIRED_COUNT = 1313
EXPECTED_LAST_REQUIRED = "2026-08-21"
EXPECTED_RECOVERED_HISTORICAL = "2022-01-20"
EXPECTED_POST_JULY10_COUNT = 30
EXPECTED_RIGHT_CENSORED = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]

DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")
DATE_COMPACT_RE = re.compile(r"20\d{6}")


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


def extract_date(path: Path) -> str | None:
    text = str(path).replace("\\", "/")

    match = DATE_RE.search(text)
    if match:
        return match.group(0)

    compact = DATE_COMPACT_RE.search(text)
    if compact:
        value = compact.group(0)
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}"

    return None


def scan_partition_dates(root: Path) -> dict[str, Any]:
    by_date: dict[str, list[str]] = {}

    for path in root.rglob("*"):
        if not path.is_file():
            continue

        rel = path.relative_to(root)
        date = extract_date(rel)

        if date is None:
            continue

        by_date.setdefault(date, []).append(str(rel))

    for date in by_date:
        by_date[date].sort()

    return {
        "date_count": len(by_date),
        "dates": sorted(by_date),
        "files_by_date": by_date,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1358_path = (repo / V1358_REL).resolve()
    e1363_path = (repo / V1363_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()

    for label, path in (
        ("v1358 evidence", e1358_path),
        ("v1363 evidence", e1363_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}\n"
                "Do not run v1364 until the active v1363 materialization has finished."
            )

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical materialization root missing: {canonical_root}"
        )

    e1358 = read_json(e1358_path)
    e1363 = read_json(e1363_path)

    if (
        e1358.get("decision")
        != "CORRECTED_CURRENT_SCOPE_V1256_DATE_AUTHORITY_1313_READY"
    ):
        raise RuntimeError(
            "v1358 corrected date authority is not accepted-ready"
        )

    if (
        e1363.get("decision")
        != "V148_CORRECTED_SCOPE_31_DATE_MATERIALIZATION_COMPLETE_SINGLE_GAP_RECOVERED"
    ):
        raise RuntimeError(
            "v1363 did not close the 31-date materialization: "
            f"{e1363.get('decision')!r}"
        )

    if not e1363.get("is_ready"):
        raise RuntimeError("v1363 is_ready is not True")

    corrected_authority_path = Path(
        e1358["corrected_v1256_authority"]
    ).resolve()

    if not corrected_authority_path.is_file():
        raise RuntimeError(
            f"corrected v1256 authority missing: {corrected_authority_path}"
        )

    expected_authority_sha = e1358.get(
        "corrected_v1256_authority_sha256"
    )
    actual_authority_sha = sha256_file(corrected_authority_path)

    if expected_authority_sha and actual_authority_sha != expected_authority_sha:
        raise RuntimeError(
            "corrected v1256 authority SHA changed since v1358"
        )

    authority = read_json(corrected_authority_path)
    required_dates = list(authority.get("dates") or [])

    blockers = []

    if len(required_dates) != EXPECTED_REQUIRED_COUNT:
        blockers.append(
            f"required_date_count_not_{EXPECTED_REQUIRED_COUNT}"
        )

    if not required_dates or required_dates[-1] != EXPECTED_LAST_REQUIRED:
        blockers.append(
            "required_date_terminal_not_2026_08_21"
        )

    if required_dates != sorted(required_dates):
        blockers.append(
            "required_dates_not_sorted"
        )

    if len(required_dates) != len(set(required_dates)):
        blockers.append(
            "required_dates_not_unique"
        )

    if EXPECTED_RECOVERED_HISTORICAL not in required_dates:
        blockers.append(
            "recovered_historical_date_missing_from_authority"
        )

    if any(date in set(required_dates) for date in EXPECTED_RIGHT_CENSORED):
        blockers.append(
            "right_censored_date_present_in_required_authority"
        )

    # Validate v1363's own preservation/materialization evidence first.
    if e1363.get("newly_materialized_date_count") != 31:
        blockers.append(
            "v1363_newly_materialized_date_count_not_31"
        )

    if not e1363.get("recovered_historical_materialized"):
        blockers.append(
            "v1363_recovered_historical_not_materialized"
        )

    if e1363.get("post_july10_materialized_count") != EXPECTED_POST_JULY10_COUNT:
        blockers.append(
            "v1363_post_july10_materialized_count_not_30"
        )

    if e1363.get("remaining_corrected_missing_count") != 0:
        blockers.append(
            "v1363_remaining_corrected_missing_nonzero"
        )

    if not e1363.get("preexisting_partitions_unchanged"):
        blockers.append(
            "v1363_preexisting_partitions_changed"
        )

    if e1363.get("canonical_required_dates_present") != EXPECTED_REQUIRED_COUNT:
        blockers.append(
            "v1363_canonical_required_dates_present_not_1313"
        )

    if e1363.get("canonical_last_required_date") != EXPECTED_LAST_REQUIRED:
        blockers.append(
            "v1363_canonical_last_required_date_not_2026_08_21"
        )

    if e1363.get("frozen_source_mutation"):
        blockers.append(
            "v1363_reports_frozen_source_mutation"
        )

    if e1363.get("authority_mutation"):
        blockers.append(
            "v1363_reports_authority_mutation"
        )

    # Independent date-bearing partition presence scan.
    partition_scan = scan_partition_dates(canonical_root)
    partition_date_set = set(partition_scan["dates"])
    required_set = set(required_dates)

    missing_required_on_disk = sorted(
        required_set - partition_date_set
    )

    if missing_required_on_disk:
        blockers.append(
            "required_dates_missing_from_date_bearing_partition_scan"
        )

    # Do not require right-censored dates to be absent from every possible
    # date-bearing metadata file. Instead prove they are excluded from the
    # required authority and from v1363's newly-materialized set.
    newly_materialized = set(
        e1363.get("newly_materialized_dates") or []
    )

    right_censored_materialized = sorted(
        newly_materialized & set(EXPECTED_RIGHT_CENSORED)
    )

    if right_censored_materialized:
        blockers.append(
            "right_censored_dates_were_newly_materialized"
        )

    added_dates = sorted(
        set(required_dates)
        - set(
            read_json(
                Path(
                    e1358["original_v1256_authority"]
                ).resolve()
            ).get("dates") or []
        )
    )

    recovered_added = [
        d for d in added_dates
        if d <= "2026-07-10"
    ]

    post_july10_added = [
        d for d in added_dates
        if d > "2026-07-10"
    ]

    if recovered_added != [EXPECTED_RECOVERED_HISTORICAL]:
        blockers.append(
            "corrected_authority_historical_addition_not_exact_2022_01_20"
        )

    if len(post_july10_added) != EXPECTED_POST_JULY10_COUNT:
        blockers.append(
            "corrected_authority_post_july10_additions_not_30"
        )

    if post_july10_added and post_july10_added[-1] != EXPECTED_LAST_REQUIRED:
        blockers.append(
            "corrected_authority_post_july10_terminal_not_2026_08_21"
        )

    ready = not blockers

    if ready:
        decision = (
            "V148_HISTORICAL_MATERIALIZATION_1313_DATE_SCOPE_VALIDATED_READY_FOR_WORKFLOW_RECLOSURE"
        )
        next_gate = (
            "RUN_WORKFLOW_CURRENT_FORECAST_REFERENCE_INTEGRITY_PREFLIGHT_THEN_RECLOSE_HISTORICAL_V148"
        )
    else:
        decision = (
            "V148_HISTORICAL_MATERIALIZATION_1313_DATE_SCOPE_VALIDATION_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1364_BLOCKER"
        )

    out_dir = (repo / OUT_REL).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    result = {
        "artifact_type":
            "signalforge_v148_corrected_scope_postrun_validator",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1358_evidence":
            str(e1358_path),
        "source_v1363_evidence":
            str(e1363_path),
        "corrected_authority":
            str(corrected_authority_path),
        "corrected_authority_sha256":
            actual_authority_sha,
        "canonical_root":
            str(canonical_root),
        "required_date_count":
            len(required_dates),
        "first_required_date":
            required_dates[0] if required_dates else None,
        "last_required_date":
            required_dates[-1] if required_dates else None,
        "recovered_historical_date":
            EXPECTED_RECOVERED_HISTORICAL,
        "post_july10_added_count":
            len(post_july10_added),
        "right_censored_excluded_dates":
            EXPECTED_RIGHT_CENSORED,
        "partition_date_scan_count":
            partition_scan["date_count"],
        "required_dates_missing_from_partition_scan_count":
            len(missing_required_on_disk),
        "required_dates_missing_from_partition_scan":
            missing_required_on_disk,
        "right_censored_newly_materialized":
            right_censored_materialized,
        "v1363_preexisting_partitions_unchanged":
            e1363.get("preexisting_partitions_unchanged"),
        "v1363_newly_materialized_date_count":
            e1363.get("newly_materialized_date_count"),
        "v1363_remaining_corrected_missing_count":
            e1363.get("remaining_corrected_missing_count"),
        "source_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            next_gate,
    }

    result_path = (
        out_dir
        / "v148_corrected_scope_postrun_validator_v1364.json"
    )
    write_json(result_path, result)

    print(
        "--- v1.4.8 corrected-scope post-run validator v1.0.364 ---"
    )
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"required_date_count:          {len(required_dates)}")
    print(
        f"last_required_date:           "
        f"{required_dates[-1] if required_dates else None}"
    )
    print(
        f"recovered_historical_date:    "
        f"{EXPECTED_RECOVERED_HISTORICAL}"
    )
    print(
        f"post_july10_added_count:      "
        f"{len(post_july10_added)}"
    )
    print(
        f"right_censored_dates:         "
        f"{EXPECTED_RIGHT_CENSORED}"
    )
    print(
        f"required_missing_on_disk:     "
        f"{len(missing_required_on_disk)}"
    )
    print(
        f"preexisting_partitions_unchanged: "
        f"{e1363.get('preexisting_partitions_unchanged')}"
    )
    print(
        f"newly_materialized_dates:     "
        f"{e1363.get('newly_materialized_date_count')}"
    )
    print(
        f"remaining_corrected_missing:  "
        f"{e1363.get('remaining_corrected_missing_count')}"
    )
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
