
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.358"

V1357_REL = Path(
    "artifacts/current_run/"
    "04_v1314_all_date_delta_right_edge_reconciliation_v1357/"
    "v1314_all_date_delta_right_edge_reconciliation_v1357.json"
)

V1355_REL = Path(
    "artifacts/current_run/"
    "04_v1256_scan_required_dates_v1314_shadow_v1355/"
    "v1256_scan_required_dates_v1314_shadow_v1355.json"
)

V1343_REL = Path(
    "artifacts/current_run/"
    "04_v148_v1256_dates_authority_binding_v1343/"
    "v148_v1256_dates_authority_binding_v1343.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358"
)

EXPECTED_OLD_COUNT = 1282
EXPECTED_OLD_LAST = "2026-07-10"
EXPECTED_NEW_COUNT = 1313
EXPECTED_NEW_LAST = "2026-08-21"
EXPECTED_ALL_LAST = "2026-08-27"
EXPECTED_RIGHT_CENSORED = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]
EXPECTED_RECOVERED_HISTORICAL = [
    "2022-01-20",
]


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


def update_existing_scalar(
    obj: dict[str, Any],
    keys: tuple[str, ...],
    value: Any,
) -> list[str]:
    changed = []

    for key in keys:
        if key in obj:
            obj[key] = value
            changed.append(key)

    return changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1357_path = (repo / V1357_REL).resolve()
    e1355_path = (repo / V1355_REL).resolve()
    e1343_path = (repo / V1343_REL).resolve()

    for label, path in (
        ("v1357 evidence", e1357_path),
        ("v1355 evidence", e1355_path),
        ("v1343 evidence", e1343_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    e1357 = read_json(e1357_path)
    e1355 = read_json(e1355_path)
    e1343 = read_json(e1343_path)

    if (
        e1357.get("decision")
        != "V1314_ALL_DATE_DELTA_AND_RIGHT_EDGE_ZERO_USABLE_EXCLUSIONS_RECONCILED"
    ):
        raise RuntimeError(
            "v1357 did not close the corrected date-scope reconciliation"
        )

    if (
        e1355.get("decision")
        != "V1314_SCAN_REQUIRED_DATES_SHADOW_BLOCKED"
    ):
        raise RuntimeError(
            "v1355 scan evidence is not the expected source object"
        )

    invariants = e1357.get("invariants") or {}

    required_invariants = {
        "historical_materialization_proven": True,
        "right_edge_exclusion_membership_proven": True,
        "right_edge_zero_usable_semantics_proven": True,
        "right_edge_exact_aug24_aug27": True,
        "old_required_subset_new": True,
        "old_all_subset_new": True,
    }

    for key, expected in required_invariants.items():
        if invariants.get(key) != expected:
            raise RuntimeError(
                f"v1357 invariant not accepted: {key}={invariants.get(key)!r}"
            )

    corrected = e1357.get("corrected_current_scope") or {}

    if corrected.get("required_date_count") != EXPECTED_NEW_COUNT:
        raise RuntimeError(
            f"corrected required-date count is not {EXPECTED_NEW_COUNT}: "
            f"{corrected.get('required_date_count')}"
        )

    if corrected.get("last_required_date") != EXPECTED_NEW_LAST:
        raise RuntimeError(
            f"corrected last required date is not {EXPECTED_NEW_LAST}: "
            f"{corrected.get('last_required_date')}"
        )

    if corrected.get("last_all_date") != EXPECTED_ALL_LAST:
        raise RuntimeError(
            f"corrected last all-date is not {EXPECTED_ALL_LAST}: "
            f"{corrected.get('last_all_date')}"
        )

    right_censored = list(
        corrected.get("right_censored_excluded_dates") or []
    )

    if right_censored != EXPECTED_RIGHT_CENSORED:
        raise RuntimeError(
            "corrected right-censored dates are not exactly Aug 24-27: "
            + repr(right_censored)
        )

    v1314_scan = e1355.get("v1314_shadow_scan")

    if not isinstance(v1314_scan, dict):
        raise RuntimeError(
            "v1355 does not carry the full v1314 shadow scan result"
        )

    new_dates = list(
        v1314_scan.get("required_dates") or []
    )

    if (
        len(new_dates) != EXPECTED_NEW_COUNT
        or new_dates != sorted(new_dates)
        or len(new_dates) != len(set(new_dates))
        or not new_dates
        or new_dates[-1] != EXPECTED_NEW_LAST
    ):
        raise RuntimeError(
            "v1314 required_dates do not satisfy the accepted corrected scope"
        )

    authority_path_raw = e1343.get("resolved_authority_path")

    if not authority_path_raw:
        raise RuntimeError(
            "v1343 did not bind the original v1256 authority path"
        )

    original_authority_path = Path(
        authority_path_raw
    ).resolve()

    if not original_authority_path.is_file():
        raise RuntimeError(
            f"original v1256 authority missing: {original_authority_path}"
        )

    original_sha_before = sha256_file(
        original_authority_path
    )

    expected_original_sha = e1343.get(
        "resolved_authority_sha256"
    )

    if (
        expected_original_sha
        and original_sha_before != expected_original_sha
    ):
        raise RuntimeError(
            "original v1256 authority changed since v1343"
        )

    old_authority = read_json(
        original_authority_path
    )

    if not isinstance(old_authority, dict):
        raise RuntimeError(
            "original v1256 authority is not a JSON object"
        )

    old_dates = list(
        old_authority.get("dates") or []
    )

    if (
        len(old_dates) != EXPECTED_OLD_COUNT
        or old_dates != sorted(old_dates)
        or len(old_dates) != len(set(old_dates))
        or not old_dates
        or old_dates[-1] != EXPECTED_OLD_LAST
    ):
        raise RuntimeError(
            "original v1256 authority is not the accepted 1,282-date July-10 object"
        )

    old_set = set(old_dates)
    new_set = set(new_dates)

    removed = sorted(
        old_set - new_set
    )
    added = sorted(
        new_set - old_set
    )

    if removed:
        raise RuntimeError(
            "corrected v1314 required-date universe removes old v1256 dates: "
            + repr(removed)
        )

    if len(added) != 31:
        raise RuntimeError(
            f"expected exactly 31 additions to old v1256 authority; found {len(added)}"
        )

    recovered_historical = [
        d for d in added
        if d <= EXPECTED_OLD_LAST
    ]

    post_july10_added = [
        d for d in added
        if d > EXPECTED_OLD_LAST
    ]

    if recovered_historical != EXPECTED_RECOVERED_HISTORICAL:
        raise RuntimeError(
            "historical recovered-date set is not exactly 2022-01-20: "
            + repr(recovered_historical)
        )

    if len(post_july10_added) != 30:
        raise RuntimeError(
            f"expected 30 post-July10 required dates; found {len(post_july10_added)}"
        )

    if post_july10_added[-1] != EXPECTED_NEW_LAST:
        raise RuntimeError(
            "post-July10 required-date suffix does not terminate Aug 21"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    corrected_authority = json.loads(
        json.dumps(old_authority)
    )

    corrected_authority["dates"] = new_dates

    updated_scalar_keys = []

    updated_scalar_keys += update_existing_scalar(
        corrected_authority,
        (
            "date_count",
            "required_date_count",
            "count",
        ),
        len(new_dates),
    )

    updated_scalar_keys += update_existing_scalar(
        corrected_authority,
        (
            "first_date",
            "first_required_date",
        ),
        new_dates[0],
    )

    updated_scalar_keys += update_existing_scalar(
        corrected_authority,
        (
            "last_date",
            "last_required_date",
        ),
        new_dates[-1],
    )

    corrected_authority["_current_scope_correction"] = {
        "runtime_version": VERSION,
        "status": "ADDITIVE_CURRENT_SCOPE_AUTHORITY_NOT_YET_PROMOTED",
        "source_original_v1256_authority":
            str(original_authority_path),
        "source_original_v1256_authority_sha256":
            original_sha_before,
        "source_v1355_scan_evidence":
            str(e1355_path),
        "source_v1357_scope_reconciliation":
            str(e1357_path),
        "source_target_authority":
            e1355.get("current_v1314_targets"),
        "source_target_authority_sha256":
            e1355.get("current_v1314_targets_sha256"),
        "scan_function":
            "run_v148_full_history_materialization_design_wide_v1256.py::scan_required_dates",
        "required_date_count":
            len(new_dates),
        "first_required_date":
            new_dates[0],
        "last_required_date":
            new_dates[-1],
        "all_date_terminal":
            EXPECTED_ALL_LAST,
        "right_censored_zero_usable_dates":
            right_censored,
        "recovered_historical_required_dates":
            recovered_historical,
        "post_july10_required_date_count":
            len(post_july10_added),
        "post_july10_required_dates":
            post_july10_added,
        "old_required_dates_removed":
            removed,
        "original_authority_mutation":
            False,
    }

    corrected_authority_path = (
        out_dir
        / "required_forecast_decision_dates_current_scope_v1358.json"
    )

    write_json(
        corrected_authority_path,
        corrected_authority,
    )

    corrected_sha = sha256_file(
        corrected_authority_path
    )

    original_sha_after = sha256_file(
        original_authority_path
    )

    if original_sha_after != original_sha_before:
        raise RuntimeError(
            "original v1256 authority mutated while creating corrected authority"
        )

    # Verify the written authority re-opens exactly.
    reread = read_json(
        corrected_authority_path
    )

    if list(reread.get("dates") or []) != new_dates:
        raise RuntimeError(
            "written corrected authority does not preserve exact v1314 required-date list"
        )

    blockers = []

    if len(added) != 31:
        blockers.append(
            "corrected_authority_addition_count_not_31"
        )

    if recovered_historical != EXPECTED_RECOVERED_HISTORICAL:
        blockers.append(
            "corrected_authority_historical_recovery_not_exact"
        )

    if len(post_july10_added) != 30:
        blockers.append(
            "corrected_authority_post_july10_addition_count_not_30"
        )

    ready = not blockers

    if ready:
        decision = (
            "CORRECTED_CURRENT_SCOPE_V1256_DATE_AUTHORITY_1313_READY"
        )
        next_gate = (
            "MATERIALIZE_ONLY_31_MISSING_V148_DATES_USING_CORRECTED_V1256_AUTHORITY"
        )
    else:
        decision = (
            "CORRECTED_CURRENT_SCOPE_V1256_DATE_AUTHORITY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_CORRECTED_AUTHORITY_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v1256_corrected_current_scope_date_authority",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1357_evidence":
            str(e1357_path),
        "source_v1355_evidence":
            str(e1355_path),
        "source_v1343_evidence":
            str(e1343_path),
        "original_v1256_authority":
            str(original_authority_path),
        "original_v1256_authority_sha256":
            original_sha_before,
        "corrected_v1256_authority":
            str(corrected_authority_path),
        "corrected_v1256_authority_sha256":
            corrected_sha,
        "updated_existing_scalar_keys":
            sorted(set(updated_scalar_keys)),
        "original_required_date_count":
            len(old_dates),
        "original_last_required_date":
            old_dates[-1],
        "corrected_required_date_count":
            len(new_dates),
        "corrected_first_required_date":
            new_dates[0],
        "corrected_last_required_date":
            new_dates[-1],
        "corrected_all_date_terminal":
            EXPECTED_ALL_LAST,
        "right_censored_zero_usable_dates":
            right_censored,
        "required_date_addition_count":
            len(added),
        "required_date_additions":
            added,
        "required_date_removal_count":
            len(removed),
        "required_date_removals":
            removed,
        "recovered_historical_required_dates":
            recovered_historical,
        "post_july10_required_date_count":
            len(post_july10_added),
        "post_july10_required_dates":
            post_july10_added,
        "expected_missing_materialization_date_count":
            len(added),
        "expected_missing_materialization_dates":
            added,
        "original_authority_mutation":
            False,
        "canonical_materialization_mutation":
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
        / "v1256_corrected_current_scope_date_authority_v1358.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- corrected current-scope v1256 date authority v1.0.358 ---"
    )
    print(f"repository root:              {repo}")
    print(f"original authority:           {original_authority_path}")
    print(f"original authority sha256:    {original_sha_before}")
    print(f"corrected authority:          {corrected_authority_path}")
    print(f"corrected authority sha256:   {corrected_sha}")
    print("original authority mutation:  NO")
    print("canonical materialization:    NO")
    print("workflow mutation:            NO")
    print()

    print("--- corrected date-universe delta ---")
    print(f"old required dates:           {len(old_dates)}")
    print(f"new required dates:           {len(new_dates)}")
    print(f"removed required dates:       {len(removed)}")
    print(f"added required dates:         {len(added)}")
    print(f"recovered historical:         {recovered_historical}")
    print(f"post-July10 required:         {len(post_july10_added)}")
    print(
        f"post-July10 first/last:       "
        f"{post_july10_added[0]} -> {post_july10_added[-1]}"
    )
    print(f"right-censored dates:         {right_censored}")
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"original_required_date_count: {len(old_dates)}"
    )
    print(
        f"corrected_required_date_count:{len(new_dates)}"
    )
    print(
        f"corrected_last_required_date: {new_dates[-1]}"
    )
    print(
        f"corrected_last_all_date:      {EXPECTED_ALL_LAST}"
    )
    print(
        f"right_censored_dates:         {right_censored}"
    )
    print(
        f"required_date_addition_count: {len(added)}"
    )
    print(
        f"recovered_historical_dates:   {recovered_historical}"
    )
    print(
        f"post_july10_required_count:   {len(post_july10_added)}"
    )
    print(
        f"expected_missing_materialization_dates: {len(added)}"
    )
    print("original_authority_mutation:  False")
    print("canonical_materialization_mutation: False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"authority:                    {corrected_authority_path}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
