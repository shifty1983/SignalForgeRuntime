
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.335"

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
    "04_forecast_history_current_scope_gap_audit_v1335"
)

CURRENT_FORECAST_DATE = "2026-08-27"
STALE_HISTORICAL_TERMINAL_DATE = "2026-07-10"

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")

DATE_KEYS = (
    "decision_date",
    "date",
    "forecast_date",
    "as_of_date",
    "observation_date",
)

SYMBOL_KEYS = (
    "symbol",
    "ticker",
    "underlying",
    "underlying_symbol",
)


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
                yield p, str(k), v
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            p = path + (idx,)
            if isinstance(v, (dict, list)):
                yield from walk_scalars(v, p)


def normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    m = DATE_RE.search(str(value))
    return m.group(1) if m else None


def normalize_symbol(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip().upper()
    return s or None


def bind_scalar_path(
    row: dict[str, Any],
    aliases: tuple[str, ...],
    normalizer,
    label: str,
) -> tuple[Any, ...]:
    aliases_low = {a.lower() for a in aliases}
    candidates = []

    for path, key, value in walk_scalars(row):
        if key.lower() not in aliases_low:
            continue
        norm = normalizer(value)
        if norm is not None:
            candidates.append((path, norm))

    if not candidates:
        raise RuntimeError(f"could not bind {label}")

    value_set = {v for _, v in candidates}

    if len(value_set) > 1:
        # Prefer the shallowest decision-like field if multiple date-valued
        # fields exist. This is diagnostic only; retain all candidates in
        # evidence.
        candidates.sort(key=lambda rec: (len(rec[0]), repr(rec[0])))
        return candidates[0][0]

    candidates.sort(key=lambda rec: (len(rec[0]), repr(rec[0])))
    return candidates[0][0]


def get_path(obj: Any, path: tuple[Any, ...]) -> Any:
    cur = obj
    for part in path:
        cur = cur[part]
    return cur


def scan_history(path: Path) -> dict[str, Any]:
    row_count = 0
    date_counts = Counter()
    symbol_counts = Counter()
    first_row = None
    date_path = None
    symbol_path = None

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_no, line in enumerate(fh, 1):
            s = line.strip()
            if not s:
                continue

            row = json.loads(s)

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"Forecast history row {line_no} is not an object"
                )

            if first_row is None:
                first_row = row
                date_path = bind_scalar_path(
                    row,
                    DATE_KEYS,
                    normalize_date,
                    "Forecast-history date path",
                )
                try:
                    symbol_path = bind_scalar_path(
                        row,
                        SYMBOL_KEYS,
                        normalize_symbol,
                        "Forecast-history symbol path",
                    )
                except Exception:
                    symbol_path = None

            d = normalize_date(
                get_path(row, date_path)
            )

            if d is None:
                raise RuntimeError(
                    f"Forecast history row {line_no} has no bound date"
                )

            date_counts[d] += 1

            if symbol_path is not None:
                try:
                    sym = normalize_symbol(
                        get_path(row, symbol_path)
                    )
                except Exception:
                    sym = None
                if sym:
                    symbol_counts[sym] += 1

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
        "date_path": list(date_path or ()),
        "symbol_path": (
            list(symbol_path)
            if symbol_path is not None
            else None
        ),
        "first_date": dates[0],
        "last_date": dates[-1],
        "unique_date_count": len(dates),
        "unique_symbol_count": len(symbol_counts),
        "july10_row_count":
            date_counts.get(
                STALE_HISTORICAL_TERMINAL_DATE,
                0,
            ),
        "aug27_row_count":
            date_counts.get(
                CURRENT_FORECAST_DATE,
                0,
            ),
        "date_count_after_july10":
            len(after_july10),
        "first_date_after_july10": (
            after_july10[0]
            if after_july10
            else None
        ),
        "last_date_after_july10": (
            after_july10[-1]
            if after_july10
            else None
        ),
        "rows_after_july10":
            sum(
                date_counts[d]
                for d in after_july10
            ),
        "dates_after_july10":
            after_july10,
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

    progress_path = (
        root / "full_materialization_progress_v1268.json"
    )

    progress = None

    if progress_path.is_file():
        progress = {
            "path": str(progress_path),
            "sha256": sha256_file(progress_path),
            "json": read_json(progress_path),
        }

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
        "progress": progress,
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

    date_literals = sorted(
        {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and DATE_RE.fullmatch(node.value)
        }
    )

    july10_literal = (
        STALE_HISTORICAL_TERMINAL_DATE
        in date_literals
    )
    aug27_literal = (
        CURRENT_FORECAST_DATE
        in date_literals
    )

    # Bind potentially relevant selection/control functions without assuming
    # exact names.
    function_hits = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            continue

        name_low = node.name.lower()

        if any(
            token in name_low
            for token in (
                "date",
                "target",
                "eligible",
                "history",
                "material",
                "progress",
            )
        ):
            function_hits.append({
                "name": node.name,
                "line": int(node.lineno),
            })

    # Retain direct textual references to history/materialization controls.
    interesting_lines = []

    for idx, line in enumerate(
        text.splitlines(),
        1,
    ):
        low = line.lower()

        if (
            "forecast_history" in low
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
        "contains_july10_literal": july10_literal,
        "contains_aug27_literal": aug27_literal,
        "candidate_functions": function_hits,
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
        canonical_last
        == STALE_HISTORICAL_TERMINAL_DATE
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

    if (
        canonical_last
        and canonical_last
        > STALE_HISTORICAL_TERMINAL_DATE
    ):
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

    history_path = (
        repo / FORECAST_HISTORY_REL
    ).resolve()

    runner_path = (
        repo / RUNNER_REL
    ).resolve()

    canonical_root = (
        repo / CANONICAL_ROOT_REL
    ).resolve()

    for label, path in (
        ("Forecast history", history_path),
        ("v1269 runner", runner_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical materialization root missing: {canonical_root}"
        )

    out_dir = (
        repo / OUT_REL
    ).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)

    print(
        "--- Forecast history current-scope gap audit v1.0.335 ---"
    )
    print(f"repository root:              {repo}")
    print(f"Forecast history authority:   {history_path}")
    print(f"v1269 runner:                 {runner_path}")
    print(f"canonical replay root:        {canonical_root}")
    print("Forecast replay rerun:        NO")
    print("source mutation:              NO")
    print("workflow mutation:            NO")
    print("physical target mutation:     NO")
    print()

    print("--- scan Forecast-history authority once ---")
    history = scan_history(history_path)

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
    canonical = scan_canonical_partitions(
        canonical_root
    )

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
        "decision":
            decision if ready else "FORECAST_HISTORY_CURRENT_SCOPE_GAP_AUDIT_BLOCKED",
        "accepted_current_forecast_date":
            CURRENT_FORECAST_DATE,
        "stale_historical_terminal_date":
            STALE_HISTORICAL_TERMINAL_DATE,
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
                "RECONCILE_ONLY_REPORTED_FORECAST_HISTORY_SCOPE_AUDIT_BLOCKER"
            )
            if ready
            else
            "RECONCILE_ONLY_REPORTED_FORECAST_HISTORY_SCOPE_AUDIT_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "forecast_history_current_scope_gap_audit_v1335.json"
    )

    write_json(result_path, result)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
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
        f"canonical_last_partition_date:"
        f" {canonical['last_partition_date']}"
    )
    print(
        f"v1269_contains_july10_literal:"
        f" {runner['contains_july10_literal']}"
    )
    print(
        f"historical_replay_rerun:      False"
    )
    print(f"source_mutation:              False")
    print(f"workflow_mutation:            False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
