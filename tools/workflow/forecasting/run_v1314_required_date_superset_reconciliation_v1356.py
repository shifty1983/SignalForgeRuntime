
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.356"

V1355_REL = Path(
    "artifacts/current_run/"
    "04_v1256_scan_required_dates_v1314_shadow_v1355/"
    "v1256_scan_required_dates_v1314_shadow_v1355.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1314_required_date_superset_reconciliation_v1356"
)

OLD_TERMINAL = "2026-07-10"
CURRENT_ALL_DATE_TERMINAL = "2026-08-27"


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


def ordered_unique(values: list[Any]) -> list[str]:
    out = []
    seen = set()

    for value in values:
        s = str(value)

        if s in seen:
            continue

        seen.add(s)
        out.append(s)

    return out


def scan_lists(raw: dict[str, Any]) -> dict[str, list[str]]:
    required = ordered_unique(
        list(raw.get("required_dates") or [])
    )
    all_dates = ordered_unique(
        list(raw.get("all_dates") or [])
    )
    excluded = ordered_unique(
        list(
            raw.get(
                "excluded_zero_usable_target_dates"
            ) or []
        )
    )

    return {
        "required_dates": required,
        "all_dates": all_dates,
        "excluded_dates": excluded,
    }


def extract_date_record(
    raw: dict[str, Any],
    date: str,
) -> Any:
    records = raw.get("date_records")

    if isinstance(records, dict):
        if date in records:
            return records[date]

        # Fallback for nested record values that carry the date internally.
        for key, value in records.items():
            if isinstance(value, dict):
                for field in (
                    "decision_date",
                    "date",
                    "target_date",
                ):
                    if str(value.get(field)) == date:
                        return {
                            "_source_key": key,
                            **value,
                        }

    if isinstance(records, list):
        matches = []

        for value in records:
            if not isinstance(value, dict):
                continue

            candidate = None

            for field in (
                "decision_date",
                "date",
                "target_date",
            ):
                if field in value:
                    candidate = str(value.get(field))
                    break

            if candidate == date:
                matches.append(value)

        if len(matches) == 1:
            return matches[0]

        if matches:
            return matches

    return None


def row_date(row: dict[str, Any]) -> str | None:
    for key in (
        "decision_date",
        "date",
        "target_date",
        "origin_date",
    ):
        value = row.get(key)

        if value is None:
            continue

        s = str(value)

        if len(s) >= 10:
            return s[:10]

    return None


def bounded_target_rows(
    path: Path,
    dates: set[str],
) -> dict[str, Any]:
    rows: dict[str, list[dict[str, Any]]] = {
        date: []
        for date in sorted(dates)
    }

    row_count = 0
    matched_row_count = 0

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_no, line in enumerate(fh, 1):
            raw = line.strip()

            if not raw:
                continue

            row = json.loads(raw)

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"{path.name} row {line_no} is not an object"
                )

            row_count += 1
            d = row_date(row)

            if d not in dates:
                continue

            matched_row_count += 1

            # Keep the full bounded row: only a handful of dates are involved.
            rows[d].append(row)

    return {
        "source_path": str(path),
        "source_sha256": sha256_file(path),
        "total_row_count": row_count,
        "matched_row_count": matched_row_count,
        "rows_by_date": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = (repo / V1355_REL).resolve()

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1355 evidence: {evidence_path}"
        )

    evidence = read_json(evidence_path)

    if (
        evidence.get("decision")
        != "V1314_SCAN_REQUIRED_DATES_SHADOW_BLOCKED"
    ):
        raise RuntimeError(
            "v1355 is not the expected prefix-reconciliation blocker"
        )

    blockers1355 = list(
        evidence.get("blockers") or []
    )

    if blockers1355 != [
        "v1314_required_dates_do_not_preserve_exact_v220_prefix"
    ]:
        raise RuntimeError(
            "v1355 contains blockers beyond the exact-prefix condition: "
            + repr(blockers1355)
        )

    old_raw = evidence.get(
        "v220_control_scan"
    )

    new_raw = evidence.get(
        "v1314_shadow_scan"
    )

    if not isinstance(old_raw, dict) or not isinstance(new_raw, dict):
        raise RuntimeError(
            "v1355 does not contain both full scan results"
        )

    old = scan_lists(old_raw)
    new = scan_lists(new_raw)

    old_required = old["required_dates"]
    new_required = new["required_dates"]
    old_all = old["all_dates"]
    new_all = new["all_dates"]
    old_excluded = old["excluded_dates"]
    new_excluded = new["excluded_dates"]

    old_required_set = set(old_required)
    new_required_set = set(new_required)
    old_all_set = set(old_all)
    new_all_set = set(new_all)
    old_excluded_set = set(old_excluded)
    new_excluded_set = set(new_excluded)

    required_added = sorted(
        new_required_set - old_required_set
    )
    required_removed = sorted(
        old_required_set - new_required_set
    )
    all_added = sorted(
        new_all_set - old_all_set
    )
    all_removed = sorted(
        old_all_set - new_all_set
    )

    historical_required_added = [
        d for d in required_added
        if d <= OLD_TERMINAL
    ]

    post_july10_required_added = [
        d for d in required_added
        if d > OLD_TERMINAL
    ]

    recovered_old_excluded = sorted(
        set(historical_required_added)
        & old_excluded_set
    )

    historical_added_not_old_excluded = sorted(
        set(historical_required_added)
        - old_excluded_set
    )

    old_excluded_still_excluded = sorted(
        old_excluded_set
        & new_excluded_set
    )

    old_excluded_now_required = sorted(
        old_excluded_set
        & new_required_set
    )

    newly_excluded = sorted(
        new_excluded_set - old_excluded_set
    )

    post_july10_all_dates = [
        d for d in new_all
        if d > OLD_TERMINAL
    ]

    post_july10_required = [
        d for d in new_required
        if d > OLD_TERMINAL
    ]

    post_july10_excluded = [
        d for d in new_excluded
        if d > OLD_TERMINAL
    ]

    post_july10_partition_ok = (
        set(post_july10_all_dates)
        == (
            set(post_july10_required)
            | set(post_july10_excluded)
        )
        and not (
            set(post_july10_required)
            & set(post_july10_excluded)
        )
    )

    required_old_subset_new = (
        old_required_set <= new_required_set
    )

    all_old_subset_new = (
        old_all_set <= new_all_set
    )

    exact_historical_recovery_from_old_excluded = (
        bool(historical_required_added)
        and not historical_added_not_old_excluded
        and set(historical_required_added)
        == set(recovered_old_excluded)
    )

    relevant_dates = sorted(
        set(historical_required_added)
        | set(old_excluded)
        | set(new_excluded)
        | set(post_july10_excluded)
    )

    date_record_comparison = {}

    for date in relevant_dates:
        date_record_comparison[date] = {
            "old_v220": extract_date_record(
                old_raw,
                date,
            ),
            "new_v1314": extract_date_record(
                new_raw,
                date,
            ),
            "old_required":
                date in old_required_set,
            "new_required":
                date in new_required_set,
            "old_excluded":
                date in old_excluded_set,
            "new_excluded":
                date in new_excluded_set,
        }

    v220_path = Path(
        evidence["control_v220_targets"]
    ).resolve()

    v1314_path = Path(
        evidence["current_v1314_targets"]
    ).resolve()

    for label, path in (
        ("v220 targets", v220_path),
        ("v1314 targets", v1314_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    expected_v220_sha = evidence.get(
        "control_v220_targets_sha256"
    )
    expected_v1314_sha = evidence.get(
        "current_v1314_targets_sha256"
    )

    if (
        expected_v220_sha
        and sha256_file(v220_path) != expected_v220_sha
    ):
        raise RuntimeError(
            "v220 target source changed since v1355"
        )

    if (
        expected_v1314_sha
        and sha256_file(v1314_path) != expected_v1314_sha
    ):
        raise RuntimeError(
            "v1314 target source changed since v1355"
        )

    bounded_dates = set(relevant_dates)

    v220_rows = bounded_target_rows(
        v220_path,
        bounded_dates,
    )

    v1314_rows = bounded_target_rows(
        v1314_path,
        bounded_dates,
    )

    blockers = []

    if required_removed:
        blockers.append(
            "v1314_removed_previously_required_dates"
        )

    if all_removed:
        blockers.append(
            "v1314_removed_previously_observed_all_dates"
        )

    if not required_old_subset_new:
        blockers.append(
            "old_required_set_not_subset_of_v1314_required_set"
        )

    if not all_old_subset_new:
        blockers.append(
            "old_all_date_set_not_subset_of_v1314_all_date_set"
        )

    if len(historical_required_added) != 1:
        blockers.append(
            "historical_required_addition_count_not_one"
        )

    if historical_added_not_old_excluded:
        blockers.append(
            "historical_required_addition_was_not_previously_zero_usable_excluded"
        )

    if not exact_historical_recovery_from_old_excluded:
        blockers.append(
            "historical_prefix_break_not_explained_by_recovered_old_excluded_date"
        )

    if not post_july10_partition_ok:
        blockers.append(
            "post_july10_all_dates_not_exactly_partitioned_required_vs_excluded"
        )

    ready = not blockers

    if ready:
        decision = (
            "V1314_REQUIRED_DATE_SUPERSET_PREFIX_BREAK_RECONCILED_AS_RECOVERED_HISTORICAL_ELIGIBILITY"
        )
        next_gate = (
            "RECONCILE_V1314_POST_JULY10_RIGHT_EDGE_EXCLUDED_ZERO_USABLE_DATES"
        )
    else:
        decision = (
            "V1314_REQUIRED_DATE_SUPERSET_RECONCILIATION_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_REQUIRED_DATE_SET_DIFFERENCE"
        )

    out_dir = (repo / OUT_REL).resolve()
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    result = {
        "artifact_type":
            "signalforge_v1314_required_date_superset_reconciliation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1355_evidence":
            str(evidence_path),
        "old_v220": {
            "required_date_count": len(old_required),
            "all_date_count": len(old_all),
            "excluded_date_count": len(old_excluded),
            "first_required_date":
                old_required[0] if old_required else None,
            "last_required_date":
                old_required[-1] if old_required else None,
            "excluded_dates":
                old_excluded,
        },
        "new_v1314": {
            "required_date_count": len(new_required),
            "all_date_count": len(new_all),
            "excluded_date_count": len(new_excluded),
            "first_required_date":
                new_required[0] if new_required else None,
            "last_required_date":
                new_required[-1] if new_required else None,
            "last_all_date":
                new_all[-1] if new_all else None,
            "excluded_dates":
                new_excluded,
        },
        "required_set_delta": {
            "added_count": len(required_added),
            "removed_count": len(required_removed),
            "added_dates": required_added,
            "removed_dates": required_removed,
            "historical_added_count":
                len(historical_required_added),
            "historical_added_dates":
                historical_required_added,
            "post_july10_added_count":
                len(post_july10_required_added),
            "post_july10_added_dates":
                post_july10_required_added,
        },
        "all_date_set_delta": {
            "added_count": len(all_added),
            "removed_count": len(all_removed),
            "added_dates": all_added,
            "removed_dates": all_removed,
        },
        "exclusion_reconciliation": {
            "old_excluded_dates":
                old_excluded,
            "new_excluded_dates":
                new_excluded,
            "old_excluded_still_excluded":
                old_excluded_still_excluded,
            "old_excluded_now_required":
                old_excluded_now_required,
            "newly_excluded_dates":
                newly_excluded,
            "recovered_old_excluded_dates":
                recovered_old_excluded,
            "historical_added_not_old_excluded":
                historical_added_not_old_excluded,
        },
        "post_july10_partition": {
            "all_dates":
                post_july10_all_dates,
            "required_dates":
                post_july10_required,
            "excluded_dates":
                post_july10_excluded,
            "is_exact_partition":
                post_july10_partition_ok,
        },
        "invariants": {
            "old_required_subset_new":
                required_old_subset_new,
            "old_all_dates_subset_new":
                all_old_subset_new,
            "exact_historical_recovery_from_old_excluded":
                exact_historical_recovery_from_old_excluded,
            "post_july10_partition_ok":
                post_july10_partition_ok,
        },
        "date_record_comparison":
            date_record_comparison,
        "bounded_v220_target_rows":
            v220_rows,
        "bounded_v1314_target_rows":
            v1314_rows,
        "source_mutation":
            False,
        "authority_mutation":
            False,
        "canonical_materialization":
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
        / "v1314_required_date_superset_reconciliation_v1356.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- v1314 required-date superset reconciliation v1.0.356 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1355 evidence:               {evidence_path}")
    print("source mutation:              NO")
    print("authority mutation:           NO")
    print("canonical materialization:    NO")
    print()

    print("--- required-date set reconciliation ---")
    print(
        f"old required:                 {len(old_required)}"
    )
    print(
        f"new required:                 {len(new_required)}"
    )
    print(
        f"required added:               {len(required_added)}"
    )
    print(
        f"required removed:             {len(required_removed)}"
    )
    print(
        f"historical required added:    "
        f"{historical_required_added}"
    )
    print(
        f"post-July10 required added:   "
        f"{len(post_july10_required_added)}"
    )
    print(
        f"old required subset new:      "
        f"{required_old_subset_new}"
    )
    print()

    print("--- zero-usable exclusion reconciliation ---")
    print(
        f"old excluded:                 {old_excluded}"
    )
    print(
        f"new excluded:                 {new_excluded}"
    )
    print(
        f"old excluded now required:    "
        f"{old_excluded_now_required}"
    )
    print(
        f"newly excluded:               {newly_excluded}"
    )
    print(
        f"recovered old excluded:       "
        f"{recovered_old_excluded}"
    )
    print()

    print("--- post-July10 partition ---")
    print(
        f"all dates:                    "
        f"{len(post_july10_all_dates)}"
    )
    print(
        f"required dates:               "
        f"{len(post_july10_required)}"
    )
    print(
        f"excluded dates:               "
        f"{len(post_july10_excluded)}"
    )
    print(
        f"exact partition:              "
        f"{post_july10_partition_ok}"
    )

    if post_july10_excluded:
        print(
            f"right-edge excluded dates:    "
            f"{post_july10_excluded}"
        )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"old_required_subset_new:      "
        f"{required_old_subset_new}"
    )
    print(
        f"required_removed_count:       "
        f"{len(required_removed)}"
    )
    print(
        f"historical_added_count:       "
        f"{len(historical_required_added)}"
    )
    print(
        f"historical_added_dates:       "
        f"{historical_required_added}"
    )
    print(
        f"recovered_old_excluded_dates: "
        f"{recovered_old_excluded}"
    )
    print(
        f"post_july10_all_date_count:   "
        f"{len(post_july10_all_dates)}"
    )
    print(
        f"post_july10_required_count:   "
        f"{len(post_july10_required)}"
    )
    print(
        f"post_july10_excluded_count:   "
        f"{len(post_july10_excluded)}"
    )
    print(
        f"post_july10_excluded_dates:   "
        f"{post_july10_excluded}"
    )
    print(
        f"v1314_last_required_date:     "
        f"{new_required[-1] if new_required else None}"
    )
    print(
        f"v1314_last_all_date:          "
        f"{new_all[-1] if new_all else None}"
    )
    print("source_mutation:              False")
    print("authority_mutation:           False")
    print("canonical_materialization:    False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
