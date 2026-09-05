
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.336"

FORECAST_HISTORY_REL = Path(
    "artifacts/current_run/02_forecast/02B_forecast_history/"
    "signalforge_forecast_history_rows_v144_current.jsonl"
)

RUNNER_REL = Path(
    "tools/workflow/forecasting/"
    "run_v148_native_horizon_ramp_full_materialization_v1269.py"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_history_current_scope_gap_audit_v1336"
)

CURRENT_FORECAST_DATE = "2026-08-27"
STALE_HISTORICAL_TERMINAL_DATE = "2026-07-10"

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")

# Only a bounded prefix is needed to bind the schema.
SCHEMA_SAMPLE_NONEMPTY_ROWS = 5000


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


def walk_scalars(
    obj: Any,
    path: tuple[Any, ...] = (),
):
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


def discover_date_path(path: Path) -> tuple[tuple[Any, ...], dict[str, Any]]:
    """
    Discover date-bearing scalar paths from actual row values rather than field
    aliases. A valid path must be present as a date on nearly every sampled
    non-empty row and must expose a nontrivial chronological range.
    """
    path_date_counts: dict[tuple[Any, ...], Counter[str]] = defaultdict(Counter)
    path_seen_rows = Counter()
    sampled_rows = 0
    first_row_keys = None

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

            if first_row_keys is None and isinstance(row, dict):
                first_row_keys = sorted(str(k) for k in row.keys())

            if not isinstance(row, (dict, list)):
                raise RuntimeError(
                    f"Forecast history row {line_no} is not an object/list"
                )

            dated_paths_this_row = set()

            for scalar_path, value in walk_scalars(row):
                d = normalize_date(value)
                if d is None:
                    continue
                path_date_counts[scalar_path][d] += 1
                dated_paths_this_row.add(scalar_path)

            for scalar_path in dated_paths_this_row:
                path_seen_rows[scalar_path] += 1

            sampled_rows += 1

            if sampled_rows >= SCHEMA_SAMPLE_NONEMPTY_ROWS:
                break

    if sampled_rows == 0:
        raise RuntimeError("Forecast history contains zero non-empty rows")

    candidates = []

    for scalar_path, date_counter in path_date_counts.items():
        seen = path_seen_rows[scalar_path]
        coverage = seen / sampled_rows
        dates = sorted(date_counter)

        if not dates:
            continue

        candidates.append({
            "path_tuple": scalar_path,
            "path": list(scalar_path),
            "sample_row_coverage": coverage,
            "sample_rows_with_date": seen,
            "sample_unique_date_count": len(dates),
            "sample_first_date": dates[0],
            "sample_last_date": dates[-1],
            "sample_total_date_values": sum(date_counter.values()),
        })

    candidates.sort(
        key=lambda rec: (
            -rec["sample_row_coverage"],
            -rec["sample_unique_date_count"],
            len(rec["path"]),
            repr(rec["path"]),
        )
    )

    viable = [
        rec
        for rec in candidates
        if rec["sample_row_coverage"] >= 0.99
        and rec["sample_unique_date_count"] >= 2
    ]

    if not viable:
        raise RuntimeError(
            "no stable date-bearing scalar path found in Forecast-history "
            f"sample; candidates={candidates[:20]}"
        )

    best = viable[0]

    # Reject a genuinely ambiguous top pair if they carry different sampled
    # ranges with indistinguishable coverage.
    tied = [
        rec for rec in viable
        if abs(
            rec["sample_row_coverage"]
            - best["sample_row_coverage"]
        ) < 1e-12
        and rec["sample_unique_date_count"]
        == best["sample_unique_date_count"]
        and rec["sample_first_date"]
        == best["sample_first_date"]
        and rec["sample_last_date"]
        == best["sample_last_date"]
    ]

    # If several paths are exact mirrors, prefer the shallowest but retain all
    # mirrors in evidence.
    tied.sort(
        key=lambda rec: (
            len(rec["path"]),
            repr(rec["path"]),
        )
    )

    chosen = tied[0]

    evidence = {
        "sample_nonempty_rows": sampled_rows,
        "first_row_top_level_keys": first_row_keys,
        "candidate_count": len(candidates),
        "top_candidates": [
            {k: v for k, v in rec.items() if k != "path_tuple"}
            for rec in candidates[:30]
        ],
        "viable_mirror_paths": [
            rec["path"] for rec in tied
        ],
        "chosen_path": chosen["path"],
        "chosen_sample_coverage": chosen["sample_row_coverage"],
        "chosen_sample_unique_date_count":
            chosen["sample_unique_date_count"],
        "chosen_sample_first_date":
            chosen["sample_first_date"],
        "chosen_sample_last_date":
            chosen["sample_last_date"],
    }

    return tuple(chosen["path_tuple"]), evidence


def scan_history(
    path: Path,
    date_path: tuple[Any, ...],
) -> dict[str, Any]:
    row_count = 0
    date_counts = Counter()
    path_failures = 0
    nondate_failures = 0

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

            try:
                value = get_path(row, date_path)
            except Exception:
                path_failures += 1
                raise RuntimeError(
                    f"bound Forecast-history date path disappears at "
                    f"row {line_no}: {list(date_path)}"
                )

            d = normalize_date(value)

            if d is None:
                nondate_failures += 1
                raise RuntimeError(
                    f"bound Forecast-history date path is non-date at "
                    f"row {line_no}: value={value!r}"
                )

            date_counts[d] += 1
            row_count += 1

    if not date_counts:
        raise RuntimeError("Forecast history contains zero dated rows")

    dates = sorted(date_counts)

    after_july10 = [
        d
        for d in dates
        if d > STALE_HISTORICAL_TERMINAL_DATE
    ]

    return {
        "row_count": row_count,
        "date_path": list(date_path),
        "first_date": dates[0],
        "last_date": dates[-1],
        "unique_date_count": len(dates),
        "july10_row_count":
            date_counts.get(STALE_HISTORICAL_TERMINAL_DATE, 0),
        "aug27_row_count":
            date_counts.get(CURRENT_FORECAST_DATE, 0),
        "date_count_after_july10":
            len(after_july10),
        "first_date_after_july10":
            after_july10[0] if after_july10 else None,
        "last_date_after_july10":
            after_july10[-1] if after_july10 else None,
        "rows_after_july10":
            sum(date_counts[d] for d in after_july10),
        "dates_after_july10":
            after_july10,
        "bound_path_failure_count": path_failures,
        "bound_path_nondate_count": nondate_failures,
    }


def scan_canonical_partitions(root: Path) -> dict[str, Any]:
    dates = set()
    replay_count = 0

    for path in root.rglob(
        "signalforge_calibrated_forecast_replay_v148.jsonl"
    ):
        if any(
            str(part).startswith(".tmp_decision_date=")
            for part in path.parts
        ):
            continue

        found = DATE_RE.findall(str(path))
        if found:
            dates.add(found[-1])

        replay_count += 1

    dates = sorted(dates)

    return {
        "replay_file_count": replay_count,
        "partition_date_count": len(dates),
        "first_partition_date": dates[0] if dates else None,
        "last_partition_date": dates[-1] if dates else None,
        "partition_dates_after_july10": [
            d
            for d in dates
            if d > STALE_HISTORICAL_TERMINAL_DATE
        ],
    }


def scan_runner(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )

    tree = ast.parse(
        text,
        filename=str(path),
    )

    date_literals = sorted({
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and DATE_RE.fullmatch(node.value)
    })

    interesting_lines = []

    for idx, line in enumerate(text.splitlines(), 1):
        low = line.lower()

        if (
            "forecast_history" in low
            or "history_rows" in low
            or "target_dates" in low
            or "eligible" in low
            or "decision_date" in low
            or "max-dates" in low
            or "max_dates" in low
        ):
            interesting_lines.append({
                "line": idx,
                "text": line.strip(),
            })

    return {
        "sha256": sha256_file(path),
        "date_literals": date_literals,
        "contains_july10_literal":
            STALE_HISTORICAL_TERMINAL_DATE in date_literals,
        "contains_aug27_literal":
            CURRENT_FORECAST_DATE in date_literals,
        "interesting_lines": interesting_lines[:300],
    }


def classify(
    history: dict[str, Any],
    canonical: dict[str, Any],
    runner: dict[str, Any],
) -> tuple[str, list[str]]:
    facts = []

    history_last = history["last_date"]
    canonical_last = canonical["last_partition_date"]

    if history_last <= STALE_HISTORICAL_TERMINAL_DATE:
        facts.append(
            "FORECAST_HISTORY_AUTHORITY_STOPS_AT_OR_BEFORE_2026_07_10"
        )
        return (
            "HISTORY_AUTHORITY_STALE_EXTEND_FORECAST_HISTORY_BEFORE_REPLAY",
            facts,
        )

    facts.append(
        "FORECAST_HISTORY_AUTHORITY_EXTENDS_BEYOND_2026_07_10"
    )

    if history_last >= CURRENT_FORECAST_DATE:
        facts.append(
            "FORECAST_HISTORY_AUTHORITY_REACHES_2026_08_27"
        )
    else:
        facts.append(
            "FORECAST_HISTORY_AUTHORITY_EXTENDS_PAST_2026_07_10_BUT_NOT_TO_2026_08_27"
        )

    if (
        canonical_last == STALE_HISTORICAL_TERMINAL_DATE
        and history_last > STALE_HISTORICAL_TERMINAL_DATE
    ):
        facts.append(
            "CANONICAL_REPLAY_STOPS_AT_2026_07_10_DESPITE_LATER_HISTORY_ROWS"
        )

        if runner["contains_july10_literal"]:
            facts.append(
                "V1269_CONTAINS_EXPLICIT_2026_07_10_LITERAL"
            )

        return (
            "V1269_ELIGIBLE_DATE_SCOPE_STALE_RECONCILE_RUNNER_DATE_UNIVERSE",
            facts,
        )

    if canonical_last and canonical_last > STALE_HISTORICAL_TERMINAL_DATE:
        facts.append(
            "CANONICAL_REPLAY_ALREADY_EXTENDS_BEYOND_2026_07_10"
        )
        return (
            "MATERIALIZATION_SCOPE_ALREADY_EXTENDED_RECONCILE_CLOSURE_METADATA_ONLY",
            facts,
        )

    return (
        "FORECAST_HISTORY_SCOPE_GAP_REQUIRES_NARROW_RECONCILIATION",
        facts,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    history_path = (repo / FORECAST_HISTORY_REL).resolve()
    runner_path = (repo / RUNNER_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()

    if not history_path.is_file():
        raise RuntimeError(
            f"Forecast history missing: {history_path}"
        )

    if not runner_path.is_file():
        raise RuntimeError(
            f"v1269 runner missing: {runner_path}"
        )

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical materialization root missing: {canonical_root}"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)

    print(
        "--- Forecast history current-scope gap audit v1.0.336 ---"
    )
    print(f"repository root:              {repo}")
    print(f"Forecast history authority:   {history_path}")
    print(f"v1269 runner:                 {runner_path}")
    print(f"canonical replay root:        {canonical_root}")
    print("date-field alias assumption:  REMOVED")
    print("Forecast replay rerun:        NO")
    print("source mutation:              NO")
    print("workflow mutation:            NO")
    print("physical target mutation:     NO")
    print()

    print("--- discover actual Forecast-history date-bearing path ---")

    date_path, schema = discover_date_path(history_path)

    print(f"sample rows:                  {schema['sample_nonempty_rows']}")
    print(f"chosen date path:             {schema['chosen_path']}")
    print(
        f"chosen sample coverage:       "
        f"{schema['chosen_sample_coverage']:.6f}"
    )
    print(
        f"chosen sample date range:     "
        f"{schema['chosen_sample_first_date']} -> "
        f"{schema['chosen_sample_last_date']}"
    )
    print(
        f"mirror path count:            "
        f"{len(schema['viable_mirror_paths'])}"
    )
    print()

    print("--- scan full Forecast-history authority once ---")

    history = scan_history(
        history_path,
        date_path,
    )

    print(f"history rows:                 {history['row_count']}")
    print(f"history unique dates:         {history['unique_date_count']}")
    print(f"history first date:           {history['first_date']}")
    print(f"history last date:            {history['last_date']}")
    print(f"history 2026-07-10 rows:      {history['july10_row_count']}")
    print(f"history 2026-08-27 rows:      {history['aug27_row_count']}")
    print(
        f"history dates after 7/10:     "
        f"{history['date_count_after_july10']}"
    )
    print(
        f"history rows after 7/10:      "
        f"{history['rows_after_july10']}"
    )
    print()

    print("--- inspect canonical replay boundary ---")

    canonical = scan_canonical_partitions(canonical_root)

    print(
        f"canonical partition dates:    "
        f"{canonical['partition_date_count']}"
    )
    print(
        f"canonical first partition:    "
        f"{canonical['first_partition_date']}"
    )
    print(
        f"canonical last partition:     "
        f"{canonical['last_partition_date']}"
    )
    print(
        f"canonical dates after 7/10:   "
        f"{len(canonical['partition_dates_after_july10'])}"
    )
    print()

    print("--- inspect v1269 eligible-date logic ---")

    runner = scan_runner(runner_path)

    print(
        f"runner contains 7/10 literal: "
        f"{runner['contains_july10_literal']}"
    )
    print(
        f"runner contains 8/27 literal: "
        f"{runner['contains_aug27_literal']}"
    )
    print(
        f"runner date literals:         "
        f"{runner['date_literals']}"
    )
    print()

    decision, facts = classify(
        history,
        canonical,
        runner,
    )

    blockers = []

    if history["last_date"] > CURRENT_FORECAST_DATE:
        blockers.append(
            f"forecast_history_extends_beyond_current_forecast_date:"
            f"{history['last_date']}"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_history_current_scope_gap_audit",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            decision
            if ready
            else "FORECAST_HISTORY_CURRENT_SCOPE_GAP_AUDIT_BLOCKED"
        ),
        "accepted_current_forecast_date":
            CURRENT_FORECAST_DATE,
        "stale_historical_terminal_date":
            STALE_HISTORICAL_TERMINAL_DATE,
        "date_schema_discovery":
            schema,
        "forecast_history": {
            **history,
            "path": str(history_path),
            "sha256": sha256_file(history_path),
        },
        "canonical_materialization":
            canonical,
        "v1269_runner": {
            **runner,
            "path": str(runner_path),
        },
        "classification_facts":
            facts,
        "historical_replay_rerun":
            False,
        "source_mutation":
            False,
        "workflow_mutation":
            False,
        "physical_target_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            {
                "HISTORY_AUTHORITY_STALE_EXTEND_FORECAST_HISTORY_BEFORE_REPLAY":
                    "BIND_AND_EXTEND_FORECAST_HISTORY_AUTHORITY_THROUGH_CURRENT_SCOPE",
                "V1269_ELIGIBLE_DATE_SCOPE_STALE_RECONCILE_RUNNER_DATE_UNIVERSE":
                    "FIX_V1269_ELIGIBLE_DATE_SCOPE_AND_MATERIALIZE_ONLY_MISSING_DATES",
                "MATERIALIZATION_SCOPE_ALREADY_EXTENDED_RECONCILE_CLOSURE_METADATA_ONLY":
                    "RECONCILE_HISTORICAL_MATERIALIZATION_CLOSURE_SCOPE",
                "FORECAST_HISTORY_SCOPE_GAP_REQUIRES_NARROW_RECONCILIATION":
                    "RECONCILE_ONLY_BOUND_FORECAST_HISTORY_SCOPE_GAP",
            }.get(
                decision,
                "RECONCILE_ONLY_REPORTED_FORECAST_HISTORY_SCOPE_AUDIT_BLOCKER",
            )
            if ready
            else
            "RECONCILE_ONLY_REPORTED_FORECAST_HISTORY_SCOPE_AUDIT_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "forecast_history_current_scope_gap_audit_v1336.json"
    )

    write_json(result_path, result)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(f"forecast_history_date_path:   {list(date_path)}")
    print(
        f"forecast_history_last_date:   "
        f"{history['last_date']}"
    )
    print(
        f"forecast_history_aug27_rows:  "
        f"{history['aug27_row_count']}"
    )
    print(
        f"forecast_history_dates_after_july10: "
        f"{history['date_count_after_july10']}"
    )
    print(
        f"canonical_last_partition_date: "
        f"{canonical['last_partition_date']}"
    )
    print(
        f"v1269_contains_july10_literal: "
        f"{runner['contains_july10_literal']}"
    )
    print("historical_replay_rerun:      False")
    print("source_mutation:              False")
    print("workflow_mutation:            False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
