
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.344"

V1336_REL = Path(
    "artifacts/current_run/"
    "04_forecast_history_current_scope_gap_audit_v1336/"
    "forecast_history_current_scope_gap_audit_v1336.json"
)

V1343_REL = Path(
    "artifacts/current_run/"
    "04_v148_v1256_dates_authority_binding_v1343/"
    "v148_v1256_dates_authority_binding_v1343.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_v1256_dates_authority_current_scope_extension_v1344"
)

OLD_COUNT = 1282
ADDED_COUNT = 34
NEW_COUNT = 1316

OLD_TERMINAL = "2026-07-10"
NEW_TERMINAL = "2026-08-27"

EXPECTED_FIRST = "2021-06-01"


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1336_path = (repo / V1336_REL).resolve()
    e1343_path = (repo / V1343_REL).resolve()

    if not e1336_path.is_file():
        raise RuntimeError(
            f"missing v1336 evidence: {e1336_path}"
        )

    if not e1343_path.is_file():
        raise RuntimeError(
            f"missing v1343 evidence: {e1343_path}"
        )

    e1336 = read_json(e1336_path)
    e1343 = read_json(e1343_path)

    if (
        e1336.get("decision")
        != "V1269_ELIGIBLE_DATE_SCOPE_STALE_RECONCILE_RUNNER_DATE_UNIVERSE"
    ):
        raise RuntimeError(
            "v1336 does not authorize current-scope date extension"
        )

    if (
        e1343.get("decision")
        != "V1256_DATES_AUTHORITY_FILE_BOUND_WITH_PRODUCER_LINEAGE"
    ):
        raise RuntimeError(
            "v1343 did not bind the stale v1256 date authority"
        )

    history = e1336.get("forecast_history", {})
    history_sha = history.get("sha256")
    history_path = Path(history["path"]).resolve()

    if not history_path.is_file():
        raise RuntimeError(
            f"bound Forecast-history authority missing: {history_path}"
        )

    if history_sha and sha256_file(history_path) != history_sha:
        raise RuntimeError(
            "Forecast-history authority changed since v1336"
        )

    if history.get("last_date") != NEW_TERMINAL:
        raise RuntimeError(
            f"Forecast-history terminal changed: {history.get('last_date')}"
        )

    if history.get("unique_date_count") != NEW_COUNT:
        raise RuntimeError(
            f"Forecast-history unique-date count is not {NEW_COUNT}: "
            f"{history.get('unique_date_count')}"
        )

    post_dates = list(
        history.get("dates_after_july10") or []
    )

    if len(post_dates) != ADDED_COUNT:
        raise RuntimeError(
            f"expected {ADDED_COUNT} post-July-10 dates; "
            f"found {len(post_dates)}"
        )

    if post_dates[0] != "2026-07-13":
        raise RuntimeError(
            f"unexpected first post-July-10 date: {post_dates[0]}"
        )

    if post_dates[-1] != NEW_TERMINAL:
        raise RuntimeError(
            f"unexpected current terminal: {post_dates[-1]}"
        )

    if post_dates != sorted(post_dates):
        raise RuntimeError(
            "post-July-10 dates are not sorted"
        )

    if len(post_dates) != len(set(post_dates)):
        raise RuntimeError(
            "post-July-10 dates are not unique"
        )

    authority_path_raw = e1343.get(
        "resolved_authority_path"
    )

    if not authority_path_raw:
        raise RuntimeError(
            "v1343 did not provide resolved v1256 authority path"
        )

    authority_path = Path(
        authority_path_raw
    ).resolve()

    if not authority_path.is_file():
        raise RuntimeError(
            f"bound v1256 authority missing: {authority_path}"
        )

    expected_authority_sha = e1343.get(
        "resolved_authority_sha256"
    )
    authority_sha = sha256_file(authority_path)

    if (
        expected_authority_sha
        and authority_sha != expected_authority_sha
    ):
        raise RuntimeError(
            "bound v1256 date authority changed since v1343"
        )

    original = read_json(authority_path)

    if not isinstance(original, dict):
        raise RuntimeError(
            "v1256 date authority is not a JSON object"
        )

    old_dates = list(
        original.get("dates") or []
    )

    if len(old_dates) != OLD_COUNT:
        raise RuntimeError(
            f"original v1256 date count is not {OLD_COUNT}: "
            f"{len(old_dates)}"
        )

    if old_dates != sorted(old_dates):
        raise RuntimeError(
            "original v1256 dates are not sorted"
        )

    if len(old_dates) != len(set(old_dates)):
        raise RuntimeError(
            "original v1256 dates are not unique"
        )

    if old_dates[0] != EXPECTED_FIRST:
        raise RuntimeError(
            f"original v1256 first date changed: {old_dates[0]}"
        )

    if old_dates[-1] != OLD_TERMINAL:
        raise RuntimeError(
            f"original v1256 terminal changed: {old_dates[-1]}"
        )

    overlap = sorted(
        set(old_dates) & set(post_dates)
    )

    if overlap:
        raise RuntimeError(
            "post-July-10 extension overlaps original authority: "
            + ",".join(overlap)
        )

    extended_dates = (
        old_dates + post_dates
    )

    if len(extended_dates) != NEW_COUNT:
        raise RuntimeError(
            f"extended date count is not {NEW_COUNT}"
        )

    if extended_dates != sorted(extended_dates):
        raise RuntimeError(
            "extended authority is not sorted"
        )

    if len(extended_dates) != len(set(extended_dates)):
        raise RuntimeError(
            "extended authority is not unique"
        )

    if extended_dates[:OLD_COUNT] != old_dates:
        raise RuntimeError(
            "extended authority does not preserve exact 1,282-date prefix"
        )

    if extended_dates[OLD_COUNT:] != post_dates:
        raise RuntimeError(
            "extended authority does not preserve exact accepted 34-date suffix"
        )

    if extended_dates[0] != EXPECTED_FIRST:
        raise RuntimeError(
            "extended authority first date changed"
        )

    if extended_dates[-1] != NEW_TERMINAL:
        raise RuntimeError(
            "extended authority terminal is not 2026-08-27"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)

    extended = dict(original)
    extended["dates"] = extended_dates

    # Additive extension metadata only. Preserve all original keys and values
    # except the date list itself; do not mutate the original v1256 artifact.
    extended["_current_scope_extension"] = {
        "extension_runtime_version":
            VERSION,
        "source_authority_path":
            str(authority_path),
        "source_authority_sha256":
            authority_sha,
        "source_authority_date_count":
            OLD_COUNT,
        "source_authority_terminal_date":
            OLD_TERMINAL,
        "forecast_history_authority_path":
            str(history_path),
        "forecast_history_authority_sha256":
            sha256_file(history_path),
        "forecast_history_unique_date_count":
            history.get("unique_date_count"),
        "forecast_history_terminal_date":
            history.get("last_date"),
        "added_date_count":
            ADDED_COUNT,
        "added_dates":
            post_dates,
        "extension_policy":
            "preserve_exact_v1256_prefix_append_exact_v1336_post_july10_dates",
        "source_authority_mutation":
            False,
    }

    extended_path = (
        out_dir
        / "required_forecast_decision_dates_current_scope_v1344.json"
    )

    write_json(
        extended_path,
        extended,
    )

    reread = read_json(
        extended_path
    )

    reread_dates = list(
        reread.get("dates") or []
    )

    blockers = []

    if reread_dates != extended_dates:
        blockers.append(
            "written_extended_authority_date_parity_failure"
        )

    if len(reread_dates) != NEW_COUNT:
        blockers.append(
            f"written_extended_authority_count:"
            f"{len(reread_dates)}!={NEW_COUNT}"
        )

    if not reread_dates or reread_dates[-1] != NEW_TERMINAL:
        blockers.append(
            "written_extended_authority_terminal_not_2026_08_27"
        )

    # Original authority must remain byte-identical.
    authority_sha_after = sha256_file(
        authority_path
    )

    if authority_sha_after != authority_sha:
        blockers.append(
            "original_v1256_authority_mutated"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_v1256_dates_authority_current_scope_extension",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V1256_DATES_AUTHORITY_CURRENT_SCOPE_EXTENSION_1316_READY"
            if ready
            else
            "V1256_DATES_AUTHORITY_CURRENT_SCOPE_EXTENSION_BLOCKED"
        ),
        "source_v1336_evidence":
            str(e1336_path),
        "source_v1343_evidence":
            str(e1343_path),
        "original_v1256_authority":
            str(authority_path),
        "original_v1256_authority_sha256":
            authority_sha,
        "original_v1256_authority_sha256_after":
            authority_sha_after,
        "original_v1256_date_count":
            OLD_COUNT,
        "original_v1256_first_date":
            old_dates[0],
        "original_v1256_last_date":
            old_dates[-1],
        "forecast_history_authority":
            str(history_path),
        "forecast_history_authority_sha256":
            sha256_file(history_path),
        "forecast_history_unique_date_count":
            history.get("unique_date_count"),
        "forecast_history_last_date":
            history.get("last_date"),
        "added_dates":
            post_dates,
        "added_date_count":
            len(post_dates),
        "extended_authority":
            str(extended_path),
        "extended_authority_sha256":
            sha256_file(extended_path),
        "extended_date_count":
            len(reread_dates),
        "extended_first_date":
            reread_dates[0] if reread_dates else None,
        "extended_last_date":
            reread_dates[-1] if reread_dates else None,
        "exact_original_prefix_preserved":
            reread_dates[:OLD_COUNT] == old_dates,
        "exact_post_july10_suffix_preserved":
            reread_dates[OLD_COUNT:] == post_dates,
        "source_authority_mutation":
            False,
        "forecast_source_mutation":
            False,
        "canonical_materialization_mutation":
            False,
        "physical_target_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "MATERIALIZE_ONLY_34_POST_JULY10_V148_DATES_USING_EXTENDED_V1256_AUTHORITY"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_V1256_CURRENT_SCOPE_EXTENSION_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_v1256_dates_authority_current_scope_extension_v1344.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- v1.4.8 v1256 dates authority current-scope extension v1.0.344 ---"
    )
    print(f"repository root:              {repo}")
    print(f"original v1256 authority:     {authority_path}")
    print(f"original authority sha256:    {authority_sha}")
    print(f"original date count:          {len(old_dates)}")
    print(f"original terminal:            {old_dates[-1]}")
    print(f"Forecast-history authority:   {history_path}")
    print(f"Forecast-history unique dates:{history.get('unique_date_count')}")
    print(f"Forecast-history terminal:    {history.get('last_date')}")
    print(f"accepted added dates:         {len(post_dates)}")
    print(f"added first date:             {post_dates[0]}")
    print(f"added last date:              {post_dates[-1]}")
    print("source authority mutation:    NO")
    print("canonical materialization:    NO")
    print()

    print("--- extended authority ---")
    print(f"path:                         {extended_path}")
    print(f"sha256:                       {sha256_file(extended_path)}")
    print(f"date count:                   {len(reread_dates)}")
    print(f"first date:                   {reread_dates[0]}")
    print(f"last date:                    {reread_dates[-1]}")
    print(
        f"exact original prefix:        "
        f"{reread_dates[:OLD_COUNT] == old_dates}"
    )
    print(
        f"exact added suffix:           "
        f"{reread_dates[OLD_COUNT:] == post_dates}"
    )
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(f"original_v1256_date_count:    {len(old_dates)}")
    print(f"original_v1256_last_date:     {old_dates[-1]}")
    print(f"added_date_count:             {len(post_dates)}")
    print(f"extended_date_count:          {len(reread_dates)}")
    print(f"extended_last_date:           {reread_dates[-1]}")
    print(
        f"exact_original_prefix_preserved: "
        f"{result['exact_original_prefix_preserved']}"
    )
    print(
        f"exact_post_july10_suffix_preserved: "
        f"{result['exact_post_july10_suffix_preserved']}"
    )
    print("source_authority_mutation:    False")
    print("canonical_materialization_mutation: False")
    print("workflow_mutation:            False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {result['next_gate']}")
    print(f"extended_authority:           {extended_path}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
