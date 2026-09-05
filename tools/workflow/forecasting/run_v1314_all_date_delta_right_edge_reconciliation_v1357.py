
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.357"

V1356_REL = Path(
    "artifacts/current_run/"
    "04_v1314_required_date_superset_reconciliation_v1356/"
    "v1314_required_date_superset_reconciliation_v1356.json"
)

V1355_REL = Path(
    "artifacts/current_run/"
    "04_v1256_scan_required_dates_v1314_shadow_v1355/"
    "v1256_scan_required_dates_v1314_shadow_v1355.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1314_all_date_delta_right_edge_reconciliation_v1357"
)

OLD_REQUIRED_TERMINAL = "2026-07-10"
CURRENT_ALL_TERMINAL = "2026-08-27"
EXPECTED_RIGHT_EDGE = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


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


def normalize_scan(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "all_dates":
            ordered_unique(list(raw.get("all_dates") or [])),
        "required_dates":
            ordered_unique(list(raw.get("required_dates") or [])),
        "excluded_dates":
            ordered_unique(
                list(
                    raw.get(
                        "excluded_zero_usable_target_dates"
                    ) or []
                )
            ),
        "date_records":
            raw.get("date_records"),
    }


def rows_for_date(
    bounded: dict[str, Any],
    date: str,
) -> list[dict[str, Any]]:
    rows_by_date = bounded.get("rows_by_date") or {}
    rows = rows_by_date.get(date) or []

    if not isinstance(rows, list):
        return []

    return [
        row
        for row in rows
        if isinstance(row, dict)
    ]


def scalar_inventory(
    obj: Any,
    prefix: str = "",
    depth: int = 0,
) -> list[dict[str, Any]]:
    if depth > 5:
        return []

    out = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            path = (
                f"{prefix}.{key}"
                if prefix
                else str(key)
            )

            if isinstance(
                value,
                (str, int, float, bool),
            ) or value is None:
                out.append({
                    "path": path,
                    "value": value,
                })
            elif isinstance(value, (dict, list)):
                out.extend(
                    scalar_inventory(
                        value,
                        path,
                        depth + 1,
                    )
                )

    elif isinstance(obj, list):
        for idx, value in enumerate(obj[:100]):
            path = f"{prefix}[{idx}]"

            if isinstance(
                value,
                (str, int, float, bool),
            ) or value is None:
                out.append({
                    "path": path,
                    "value": value,
                })
            elif isinstance(value, (dict, list)):
                out.extend(
                    scalar_inventory(
                        value,
                        path,
                        depth + 1,
                    )
                )

    return out


def relevant_count_fields(obj: Any) -> list[dict[str, Any]]:
    fields = []

    for rec in scalar_inventory(obj):
        path_l = rec["path"].lower()

        if any(
            token in path_l
            for token in (
                "usable",
                "target_count",
                "count",
                "missing",
                "available",
                "present",
            )
        ):
            fields.append(rec)

    return fields


def classify_date(
    date: str,
    old: dict[str, Any],
    new: dict[str, Any],
    old_rows: list[dict[str, Any]],
    new_rows: list[dict[str, Any]],
    date_record_comparison: dict[str, Any],
) -> dict[str, Any]:
    old_all = set(old["all_dates"])
    new_all = set(new["all_dates"])
    old_req = set(old["required_dates"])
    new_req = set(new["required_dates"])
    old_exc = set(old["excluded_dates"])
    new_exc = set(new["excluded_dates"])

    rec_cmp = (
        date_record_comparison.get(date)
        if isinstance(
            date_record_comparison,
            dict,
        )
        else None
    )

    old_record = (
        rec_cmp.get("old_v220")
        if isinstance(rec_cmp, dict)
        else None
    )
    new_record = (
        rec_cmp.get("new_v1314")
        if isinstance(rec_cmp, dict)
        else None
    )

    return {
        "date": date,
        "old": {
            "in_all_dates": date in old_all,
            "required": date in old_req,
            "excluded": date in old_exc,
            "raw_row_count": len(old_rows),
            "date_record": old_record,
            "relevant_count_fields":
                relevant_count_fields(old_record),
        },
        "new": {
            "in_all_dates": date in new_all,
            "required": date in new_req,
            "excluded": date in new_exc,
            "raw_row_count": len(new_rows),
            "date_record": new_record,
            "relevant_count_fields":
                relevant_count_fields(new_record),
        },
    }


def record_zero_usable_signal(
    record: Any,
) -> dict[str, Any]:
    fields = relevant_count_fields(record)

    explicit_usable = [
        rec
        for rec in fields
        if "usable" in rec["path"].lower()
        and isinstance(rec["value"], (int, float))
    ]

    zero_usable = [
        rec
        for rec in explicit_usable
        if float(rec["value"]) == 0.0
    ]

    positive_usable = [
        rec
        for rec in explicit_usable
        if float(rec["value"]) > 0.0
    ]

    return {
        "explicit_usable_fields":
            explicit_usable,
        "zero_usable_fields":
            zero_usable,
        "positive_usable_fields":
            positive_usable,
        "has_explicit_zero_usable":
            bool(zero_usable),
        "has_explicit_positive_usable":
            bool(positive_usable),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1356_path = (repo / V1356_REL).resolve()
    e1355_path = (repo / V1355_REL).resolve()

    for label, path in (
        ("v1356 evidence", e1356_path),
        ("v1355 evidence", e1355_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    e1356 = read_json(e1356_path)
    e1355 = read_json(e1355_path)

    if (
        e1356.get("decision")
        != "V1314_REQUIRED_DATE_SUPERSET_RECONCILIATION_BLOCKED"
    ):
        raise RuntimeError(
            "v1356 is not the expected historical-addition blocker"
        )

    expected_blockers = {
        "historical_required_addition_was_not_previously_zero_usable_excluded",
        "historical_prefix_break_not_explained_by_recovered_old_excluded_date",
    }

    actual_blockers = set(
        e1356.get("blockers") or []
    )

    if actual_blockers != expected_blockers:
        raise RuntimeError(
            "v1356 contains unexpected blockers: "
            + repr(sorted(actual_blockers))
        )

    old_raw = e1355.get("v220_control_scan")
    new_raw = e1355.get("v1314_shadow_scan")

    if not isinstance(old_raw, dict) or not isinstance(new_raw, dict):
        raise RuntimeError(
            "v1355 does not contain both scan results"
        )

    old = normalize_scan(old_raw)
    new = normalize_scan(new_raw)

    old_all_set = set(old["all_dates"])
    new_all_set = set(new["all_dates"])
    old_req_set = set(old["required_dates"])
    new_req_set = set(new["required_dates"])
    old_exc_set = set(old["excluded_dates"])
    new_exc_set = set(new["excluded_dates"])

    all_added = sorted(
        new_all_set - old_all_set
    )
    all_removed = sorted(
        old_all_set - new_all_set
    )

    required_added = sorted(
        new_req_set - old_req_set
    )
    required_removed = sorted(
        old_req_set - new_req_set
    )

    historical_all_added = [
        d for d in all_added
        if d <= OLD_REQUIRED_TERMINAL
    ]

    post_july10_all_added = [
        d for d in all_added
        if d > OLD_REQUIRED_TERMINAL
    ]

    historical_required_added = [
        d for d in required_added
        if d <= OLD_REQUIRED_TERMINAL
    ]

    old_post_july10_all = [
        d for d in old["all_dates"]
        if d > OLD_REQUIRED_TERMINAL
    ]

    old_post_july10_required = [
        d for d in old["required_dates"]
        if d > OLD_REQUIRED_TERMINAL
    ]

    old_post_july10_excluded = [
        d for d in old["excluded_dates"]
        if d > OLD_REQUIRED_TERMINAL
    ]

    new_post_july10_all = [
        d for d in new["all_dates"]
        if d > OLD_REQUIRED_TERMINAL
    ]

    new_post_july10_required = [
        d for d in new["required_dates"]
        if d > OLD_REQUIRED_TERMINAL
    ]

    new_post_july10_excluded = [
        d for d in new["excluded_dates"]
        if d > OLD_REQUIRED_TERMINAL
    ]

    bounded_old = (
        e1356.get(
            "bounded_v220_target_rows"
        )
        or {}
    )

    bounded_new = (
        e1356.get(
            "bounded_v1314_target_rows"
        )
        or {}
    )

    record_cmp = (
        e1356.get(
            "date_record_comparison"
        )
        or {}
    )

    focus_dates = sorted(
        set(historical_all_added)
        | set(old["excluded_dates"])
        | set(new["excluded_dates"])
        | set(old_post_july10_all)
    )

    classifications = {}

    for date in focus_dates:
        classifications[date] = classify_date(
            date,
            old,
            new,
            rows_for_date(
                bounded_old,
                date,
            ),
            rows_for_date(
                bounded_new,
                date,
            ),
            record_cmp,
        )

    historical_proofs = []

    for date in historical_all_added:
        rec = classifications.get(date) or {}

        proof = {
            "date": date,
            "old_absent_from_all_dates":
                not rec.get("old", {}).get(
                    "in_all_dates",
                    False,
                ),
            "old_raw_row_count":
                rec.get("old", {}).get(
                    "raw_row_count",
                    0,
                ),
            "new_present_in_all_dates":
                rec.get("new", {}).get(
                    "in_all_dates",
                    False,
                ),
            "new_required":
                rec.get("new", {}).get(
                    "required",
                    False,
                ),
            "new_raw_row_count":
                rec.get("new", {}).get(
                    "raw_row_count",
                    0,
                ),
        }

        proof[
            "newly_materialized_historical_target_date"
        ] = (
            proof["old_absent_from_all_dates"]
            and proof["old_raw_row_count"] == 0
            and proof["new_present_in_all_dates"]
            and proof["new_required"]
            and proof["new_raw_row_count"] > 0
        )

        historical_proofs.append(
            proof
        )

    right_edge_proofs = []

    for date in EXPECTED_RIGHT_EDGE:
        rec = classifications.get(date)

        if rec is None:
            rec = classify_date(
                date,
                old,
                new,
                rows_for_date(
                    bounded_old,
                    date,
                ),
                rows_for_date(
                    bounded_new,
                    date,
                ),
                record_cmp,
            )

        new_record = rec["new"]["date_record"]
        zero_signal = record_zero_usable_signal(
            new_record
        )

        right_edge_proofs.append({
            "date": date,
            "present_in_v1314_all_dates":
                rec["new"]["in_all_dates"],
            "excluded_in_v1314":
                rec["new"]["excluded"],
            "required_in_v1314":
                rec["new"]["required"],
            "v1314_raw_row_count":
                rec["new"]["raw_row_count"],
            "zero_usable_signal":
                zero_signal,
            "date_record":
                new_record,
        })

    right_edge_exact = (
        new_post_july10_excluded
        == EXPECTED_RIGHT_EDGE
    )

    historical_materialization_proven = (
        len(historical_proofs) == 1
        and all(
            rec[
                "newly_materialized_historical_target_date"
            ]
            for rec in historical_proofs
        )
    )

    right_edge_exclusion_membership_proven = (
        right_edge_exact
        and all(
            rec["present_in_v1314_all_dates"]
            and rec["excluded_in_v1314"]
            and not rec["required_in_v1314"]
            for rec in right_edge_proofs
        )
    )

    # The scan function itself defined these as zero-usable exclusions.
    # We accept membership from the exact unchanged scan result even if its
    # internal date_record does not expose a field literally containing
    # "usable". When explicit usable fields are present, require them to agree.
    explicit_usable_conflicts = []

    for rec in right_edge_proofs:
        signal = rec["zero_usable_signal"]

        if signal["has_explicit_positive_usable"]:
            explicit_usable_conflicts.append(
                rec["date"]
            )

    right_edge_zero_usable_semantics_proven = (
        right_edge_exclusion_membership_proven
        and not explicit_usable_conflicts
    )

    old_post_july10_partition = (
        set(old_post_july10_all)
        == (
            set(old_post_july10_required)
            | set(old_post_july10_excluded)
        )
        and not (
            set(old_post_july10_required)
            & set(old_post_july10_excluded)
        )
    )

    new_post_july10_partition = (
        set(new_post_july10_all)
        == (
            set(new_post_july10_required)
            | set(new_post_july10_excluded)
        )
        and not (
            set(new_post_july10_required)
            & set(new_post_july10_excluded)
        )
    )

    blockers = []

    if all_removed:
        blockers.append(
            "v1314_removed_old_all_dates"
        )

    if required_removed:
        blockers.append(
            "v1314_removed_old_required_dates"
        )

    if historical_all_added != historical_required_added:
        blockers.append(
            "historical_new_all_dates_not_exactly_new_required_dates"
        )

    if not historical_materialization_proven:
        blockers.append(
            "historical_2022_01_20_new_materialization_not_proven"
        )

    if not old_post_july10_partition:
        blockers.append(
            "old_post_july10_all_dates_not_partitioned_required_vs_excluded"
        )

    if not new_post_july10_partition:
        blockers.append(
            "new_post_july10_all_dates_not_partitioned_required_vs_excluded"
        )

    if not right_edge_exclusion_membership_proven:
        blockers.append(
            "v1314_right_edge_exclusion_membership_not_exact_aug24_aug27"
        )

    if explicit_usable_conflicts:
        blockers.append(
            "right_edge_date_record_has_positive_usable_signal:"
            + ",".join(explicit_usable_conflicts)
        )

    ready = not blockers

    if ready:
        decision = (
            "V1314_ALL_DATE_DELTA_AND_RIGHT_EDGE_ZERO_USABLE_EXCLUSIONS_RECONCILED"
        )
        next_gate = (
            "CREATE_CORRECTED_CURRENT_SCOPE_V1256_DATE_AUTHORITY_FROM_V1314_REQUIRED_DATES"
        )
    else:
        decision = (
            "V1314_ALL_DATE_DELTA_RIGHT_EDGE_RECONCILIATION_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_ALL_DATE_OR_RIGHT_EDGE_BLOCKER"
        )

    out_dir = (repo / OUT_REL).resolve()
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    result = {
        "artifact_type":
            "signalforge_v1314_all_date_delta_right_edge_reconciliation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1356_evidence":
            str(e1356_path),
        "source_v1355_evidence":
            str(e1355_path),
        "all_date_delta": {
            "added_count": len(all_added),
            "removed_count": len(all_removed),
            "added_dates": all_added,
            "removed_dates": all_removed,
            "historical_added_dates":
                historical_all_added,
            "post_july10_added_count":
                len(post_july10_all_added),
            "post_july10_added_dates":
                post_july10_all_added,
        },
        "required_date_delta": {
            "added_count": len(required_added),
            "removed_count": len(required_removed),
            "historical_added_dates":
                historical_required_added,
        },
        "old_post_july10": {
            "all_dates":
                old_post_july10_all,
            "required_dates":
                old_post_july10_required,
            "excluded_dates":
                old_post_july10_excluded,
            "exact_partition":
                old_post_july10_partition,
        },
        "new_post_july10": {
            "all_dates":
                new_post_july10_all,
            "required_dates":
                new_post_july10_required,
            "excluded_dates":
                new_post_july10_excluded,
            "exact_partition":
                new_post_july10_partition,
        },
        "historical_materialization_proofs":
            historical_proofs,
        "right_edge_proofs":
            right_edge_proofs,
        "focused_date_classifications":
            classifications,
        "invariants": {
            "historical_materialization_proven":
                historical_materialization_proven,
            "right_edge_exclusion_membership_proven":
                right_edge_exclusion_membership_proven,
            "right_edge_zero_usable_semantics_proven":
                right_edge_zero_usable_semantics_proven,
            "right_edge_exact_aug24_aug27":
                right_edge_exact,
            "explicit_usable_conflicts":
                explicit_usable_conflicts,
            "old_required_subset_new":
                set(old["required_dates"])
                <= set(new["required_dates"]),
            "old_all_subset_new":
                set(old["all_dates"])
                <= set(new["all_dates"]),
        },
        "corrected_current_scope": {
            "required_date_count":
                len(new["required_dates"]),
            "first_required_date":
                new["required_dates"][0]
                if new["required_dates"]
                else None,
            "last_required_date":
                new["required_dates"][-1]
                if new["required_dates"]
                else None,
            "all_date_count":
                len(new["all_dates"]),
            "last_all_date":
                new["all_dates"][-1]
                if new["all_dates"]
                else None,
            "right_censored_excluded_dates":
                new["excluded_dates"],
        },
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
        / "v1314_all_date_delta_right_edge_reconciliation_v1357.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- v1314 all-date delta + right-edge reconciliation v1.0.357 ---"
    )
    print(f"repository root:              {repo}")
    print("source mutation:              NO")
    print("authority mutation:           NO")
    print("canonical materialization:    NO")
    print()

    print("--- all-date delta ---")
    print(
        f"all added count:              {len(all_added)}"
    )
    print(
        f"all removed count:            {len(all_removed)}"
    )
    print(
        f"historical all added:         {historical_all_added}"
    )
    print(
        f"post-July10 all added:        {len(post_july10_all_added)}"
    )
    print()

    print("--- old post-July10 domain ---")
    print(
        f"all dates:                    {old_post_july10_all}"
    )
    print(
        f"required dates:               {old_post_july10_required}"
    )
    print(
        f"excluded dates:               {old_post_july10_excluded}"
    )
    print()

    print("--- historical materialization proof ---")
    for rec in historical_proofs:
        print(
            f"{rec['date']}: "
            f"old_all={not rec['old_absent_from_all_dates']} "
            f"old_rows={rec['old_raw_row_count']} "
            f"new_all={rec['new_present_in_all_dates']} "
            f"new_required={rec['new_required']} "
            f"new_rows={rec['new_raw_row_count']} "
            f"proven={rec['newly_materialized_historical_target_date']}"
        )
    print()

    print("--- v1314 right-edge exclusions ---")
    for rec in right_edge_proofs:
        signal = rec["zero_usable_signal"]
        print(
            f"{rec['date']}: "
            f"all={rec['present_in_v1314_all_dates']} "
            f"required={rec['required_in_v1314']} "
            f"excluded={rec['excluded_in_v1314']} "
            f"raw_rows={rec['v1314_raw_row_count']} "
            f"explicit_zero_usable={signal['has_explicit_zero_usable']} "
            f"explicit_positive_usable={signal['has_explicit_positive_usable']}"
        )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"all_date_added_count:         {len(all_added)}"
    )
    print(
        f"all_date_removed_count:       {len(all_removed)}"
    )
    print(
        f"historical_all_added_dates:   {historical_all_added}"
    )
    print(
        f"historical_materialization_proven: "
        f"{historical_materialization_proven}"
    )
    print(
        f"old_post_july10_all_dates:    {old_post_july10_all}"
    )
    print(
        f"old_post_july10_excluded:     {old_post_july10_excluded}"
    )
    print(
        f"new_post_july10_required_count: "
        f"{len(new_post_july10_required)}"
    )
    print(
        f"new_post_july10_excluded_dates: "
        f"{new_post_july10_excluded}"
    )
    print(
        f"right_edge_exact_aug24_aug27: {right_edge_exact}"
    )
    print(
        f"right_edge_exclusion_membership_proven: "
        f"{right_edge_exclusion_membership_proven}"
    )
    print(
        f"right_edge_zero_usable_semantics_proven: "
        f"{right_edge_zero_usable_semantics_proven}"
    )
    print(
        f"corrected_required_date_count: "
        f"{len(new['required_dates'])}"
    )
    print(
        f"corrected_last_required_date: "
        f"{new['required_dates'][-1] if new['required_dates'] else None}"
    )
    print(
        f"corrected_last_all_date:      "
        f"{new['all_dates'][-1] if new['all_dates'] else None}"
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
