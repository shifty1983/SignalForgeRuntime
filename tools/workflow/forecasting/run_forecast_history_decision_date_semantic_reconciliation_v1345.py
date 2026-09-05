
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.345"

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

FORECAST_HISTORY_REL = Path(
    "artifacts/current_run/02_forecast/02B_forecast_history/"
    "signalforge_forecast_history_rows_v144_current.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_history_decision_date_semantic_reconciliation_v1345"
)

OLD_TERMINAL = "2026-07-10"
CURRENT_TERMINAL = "2026-08-27"
EXPECTED_OLD_COUNT = 1282

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
SCHEMA_SAMPLE_ROWS = 10000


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


def walk_scalars(obj: Any, path: tuple[Any, ...] = ()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = path + (k,)
            if isinstance(v, (dict, list)):
                yield from walk_scalars(v, p)
            else:
                yield p, v
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            p = path + (idx,)
            if isinstance(v, (dict, list)):
                yield from walk_scalars(v, p)
            else:
                yield p, v


def normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    m = DATE_RE.search(str(value))
    return m.group(1) if m else None


def get_path(obj: Any, path: tuple[Any, ...]) -> Any:
    cur = obj
    for part in path:
        cur = cur[part]
    return cur


def discover_candidate_paths(
    history_path: Path,
) -> tuple[list[tuple[Any, ...]], dict[str, Any]]:
    path_seen = Counter()
    path_dates: dict[tuple[Any, ...], Counter[str]] = defaultdict(Counter)
    sampled = 0
    first_row_keys = None

    with history_path.open(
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
                    f"history row {line_no} is not an object"
                )

            if first_row_keys is None:
                first_row_keys = sorted(str(k) for k in row.keys())

            seen_this_row = set()

            for path, value in walk_scalars(row):
                d = normalize_date(value)
                if d is None:
                    continue

                path_dates[path][d] += 1
                seen_this_row.add(path)

            for path in seen_this_row:
                path_seen[path] += 1

            sampled += 1

            if sampled >= SCHEMA_SAMPLE_ROWS:
                break

    candidates = []

    for path, dates in path_dates.items():
        coverage = path_seen[path] / sampled
        unique_dates = sorted(dates)

        if coverage < 0.50:
            continue

        if not unique_dates:
            continue

        candidates.append({
            "path_tuple": path,
            "path": list(path),
            "sample_coverage": coverage,
            "sample_unique_date_count": len(unique_dates),
            "sample_first_date": unique_dates[0],
            "sample_last_date": unique_dates[-1],
        })

    candidates.sort(
        key=lambda rec: (
            -rec["sample_coverage"],
            len(rec["path"]),
            repr(rec["path"]),
        )
    )

    if not candidates:
        raise RuntimeError(
            "no date-bearing Forecast-history paths found"
        )

    return (
        [tuple(rec["path_tuple"]) for rec in candidates],
        {
            "sample_rows": sampled,
            "first_row_top_level_keys": first_row_keys,
            "candidate_count": len(candidates),
            "candidates": [
                {k: v for k, v in rec.items() if k != "path_tuple"}
                for rec in candidates
            ],
        },
    )


def scan_candidate_paths(
    history_path: Path,
    paths: list[tuple[Any, ...]],
) -> dict[tuple[Any, ...], dict[str, Any]]:
    counters = {
        path: Counter()
        for path in paths
    }
    present_rows = Counter()
    total_rows = 0

    with history_path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_no, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            total_rows += 1

            for path in paths:
                try:
                    value = get_path(row, path)
                except Exception:
                    continue

                d = normalize_date(value)

                if d is None:
                    continue

                counters[path][d] += 1
                present_rows[path] += 1

    result = {}

    for path in paths:
        dates = sorted(counters[path])

        result[path] = {
            "path": list(path),
            "present_row_count": int(present_rows[path]),
            "row_coverage": (
                present_rows[path] / total_rows
                if total_rows
                else 0.0
            ),
            "unique_date_count": len(dates),
            "first_date": dates[0] if dates else None,
            "last_date": dates[-1] if dates else None,
            "dates": dates,
            "date_row_counts": {
                d: int(counters[path][d])
                for d in dates
            },
        }

    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1336_path = (repo / V1336_REL).resolve()
    e1343_path = (repo / V1343_REL).resolve()
    history_path = (repo / FORECAST_HISTORY_REL).resolve()

    for label, path in (
        ("v1336 evidence", e1336_path),
        ("v1343 evidence", e1343_path),
        ("Forecast-history authority", history_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    e1336 = read_json(e1336_path)
    e1343 = read_json(e1343_path)

    expected_history_sha = (
        e1336.get("forecast_history", {}).get("sha256")
    )

    current_history_sha = sha256_file(history_path)

    if (
        expected_history_sha
        and current_history_sha != expected_history_sha
    ):
        raise RuntimeError(
            "Forecast-history authority changed since v1336"
        )

    authority_path_raw = e1343.get(
        "resolved_authority_path"
    )

    if not authority_path_raw:
        raise RuntimeError(
            "v1343 did not bind the v1256 date authority"
        )

    authority_path = Path(authority_path_raw).resolve()

    if not authority_path.is_file():
        raise RuntimeError(
            f"v1256 date authority missing: {authority_path}"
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
            "v1256 date authority changed since v1343"
        )

    v1256 = read_json(authority_path)
    old_dates = list(v1256.get("dates") or [])

    if (
        len(old_dates) != EXPECTED_OLD_COUNT
        or not old_dates
        or old_dates[-1] != OLD_TERMINAL
    ):
        raise RuntimeError(
            "v1256 date authority is no longer the accepted 1,282-date July-10 authority"
        )

    if old_dates != sorted(old_dates):
        raise RuntimeError(
            "v1256 dates are not sorted"
        )

    if len(old_dates) != len(set(old_dates)):
        raise RuntimeError(
            "v1256 dates are not unique"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)

    print(
        "--- Forecast-history decision-date semantic reconciliation v1.0.345 ---"
    )
    print(f"repository root:              {repo}")
    print(f"Forecast history:             {history_path}")
    print(f"Forecast history sha256:      {current_history_sha}")
    print(f"v1256 date authority:         {authority_path}")
    print(f"v1256 date count:             {len(old_dates)}")
    print(f"v1256 terminal:               {old_dates[-1]}")
    print("history mutation:             NO")
    print("v1256 mutation:               NO")
    print("Forecast replay:              NO")
    print()

    print("--- discover all high-coverage date-bearing row paths ---")

    paths, schema = discover_candidate_paths(
        history_path
    )

    print(f"sample rows:                  {schema['sample_rows']}")
    print(f"candidate paths:              {len(paths)}")

    for rec in schema["candidates"]:
        print(
            f"  {rec['path']}: "
            f"coverage={rec['sample_coverage']:.6f} "
            f"sample_dates={rec['sample_unique_date_count']} "
            f"{rec['sample_first_date']} -> {rec['sample_last_date']}"
        )

    print()
    print("--- full one-pass reconciliation against v1256 authority ---")

    full = scan_candidate_paths(
        history_path,
        paths,
    )

    old_set = set(old_dates)
    candidate_results = []

    for path in paths:
        rec = full[path]
        dates = rec["dates"]
        date_set = set(dates)

        through_old = [
            d for d in dates
            if d <= OLD_TERMINAL
        ]
        after_old = [
            d for d in dates
            if d > OLD_TERMINAL
        ]

        through_set = set(through_old)

        missing_old = sorted(
            old_set - through_set
        )
        unexpected_preold = sorted(
            through_set - old_set
        )

        exact_preold_match = (
            through_old == old_dates
        )

        candidate = {
            "path": rec["path"],
            "row_coverage": rec["row_coverage"],
            "present_row_count": rec["present_row_count"],
            "unique_date_count": rec["unique_date_count"],
            "first_date": rec["first_date"],
            "last_date": rec["last_date"],
            "through_july10_date_count": len(through_old),
            "after_july10_date_count": len(after_old),
            "after_july10_dates": after_old,
            "missing_v1256_dates_before_or_on_july10": missing_old,
            "unexpected_dates_before_or_on_july10": unexpected_preold,
            "exact_v1256_prefix_match":
                exact_preold_match,
            "reaches_current_terminal":
                rec["last_date"] == CURRENT_TERMINAL,
            "candidate_current_scope_count_if_appended_to_v1256":
                len(old_dates) + len(after_old),
        }

        candidate_results.append(
            candidate
        )

        print(
            f"{rec['path']}: "
            f"coverage={rec['row_coverage']:.6f} "
            f"unique={rec['unique_date_count']} "
            f"range={rec['first_date']}->{rec['last_date']} "
            f"<=7/10={len(through_old)} "
            f">7/10={len(after_old)} "
            f"missing_old={len(missing_old)} "
            f"unexpected_preold={len(unexpected_preold)} "
            f"exact_prefix={exact_preold_match}"
        )

    exact_candidates = [
        rec
        for rec in candidate_results
        if rec["exact_v1256_prefix_match"]
        and rec["reaches_current_terminal"]
    ]

    target_end_candidates = [
        rec
        for rec in candidate_results
        if rec["path"] == ["target_end"]
    ]

    blockers = []

    if len(exact_candidates) == 1:
        selected = exact_candidates[0]
        decision = (
            "FORECAST_HISTORY_DECISION_DATE_PATH_BOUND_EXACTLY_TO_V1256_PREFIX_AND_CURRENT_SCOPE"
        )
        next_gate = (
            "EXTEND_V1256_DATES_AUTHORITY_USING_BOUND_DECISION_DATE_PATH_POST_JULY10_SUFFIX"
        )
    elif len(exact_candidates) > 1:
        selected = None
        blockers.append(
            "multiple_date_paths_exactly_match_v1256_prefix_and_current_terminal"
        )
        decision = (
            "FORECAST_HISTORY_DECISION_DATE_PATH_AMBIGUOUS"
        )
        next_gate = (
            "RECONCILE_ONLY_MULTIPLE_EXACT_DECISION_DATE_PATHS"
        )
    else:
        selected = None
        decision = (
            "NO_FORECAST_HISTORY_ROW_DATE_PATH_EXACTLY_REPRODUCES_V1256_AUTHORITY"
        )
        next_gate = (
            "TRACE_V1256_DATE_PRODUCER_LOGIC_INSTEAD_OF_INFERRING_FROM_TARGET_END"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_history_decision_date_semantic_reconciliation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "forecast_history":
            str(history_path),
        "forecast_history_sha256":
            current_history_sha,
        "v1256_authority":
            str(authority_path),
        "v1256_authority_sha256":
            authority_sha,
        "v1256_date_count":
            len(old_dates),
        "v1256_first_date":
            old_dates[0],
        "v1256_last_date":
            old_dates[-1],
        "schema_discovery":
            schema,
        "candidate_results":
            candidate_results,
        "exact_candidate_count":
            len(exact_candidates),
        "selected_decision_date_path":
            selected["path"]
            if selected is not None
            else None,
        "selected_post_july10_dates": (
            selected["after_july10_dates"]
            if selected is not None
            else None
        ),
        "selected_post_july10_date_count": (
            selected["after_july10_date_count"]
            if selected is not None
            else None
        ),
        "selected_extended_date_count": (
            selected[
                "candidate_current_scope_count_if_appended_to_v1256"
            ]
            if selected is not None
            else None
        ),
        "target_end_reconciliation":
            target_end_candidates[0]
            if target_end_candidates
            else None,
        "history_mutation":
            False,
        "v1256_mutation":
            False,
        "forecast_replay":
            False,
        "canonical_mutation":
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
        / "forecast_history_decision_date_semantic_reconciliation_v1345.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"exact_candidate_count:        {len(exact_candidates)}")
    print(
        f"selected_decision_date_path:  "
        f"{result['selected_decision_date_path']}"
    )
    print(
        f"selected_post_july10_date_count: "
        f"{result['selected_post_july10_date_count']}"
    )
    print(
        f"selected_extended_date_count: "
        f"{result['selected_extended_date_count']}"
    )

    target_end = result["target_end_reconciliation"]

    if target_end is not None:
        print(
            f"target_end_unique_dates:       "
            f"{target_end['unique_date_count']}"
        )
        print(
            f"target_end_missing_v1256_dates:"
            f" {len(target_end['missing_v1256_dates_before_or_on_july10'])}"
        )
        print(
            f"target_end_post_july10_dates:  "
            f"{target_end['after_july10_date_count']}"
        )
        print(
            f"target_end_exact_v1256_prefix: "
            f"{target_end['exact_v1256_prefix_match']}"
        )

    print("history_mutation:             False")
    print("v1256_mutation:               False")
    print("forecast_replay:              False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
