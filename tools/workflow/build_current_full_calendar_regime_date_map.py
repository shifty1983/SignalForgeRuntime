from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Mapping


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build the current full-calendar historical regime date map."
    )
    p.add_argument(
        "--repo",
        default=r"C:\Users\02011715\Documents\SignalForgeRuntime",
    )
    p.add_argument("--start-date", default="2021-06-01")
    p.add_argument("--end-date", default="2026-08-27")
    p.add_argument("--max-macro-lookback-months", type=int, default=18)
    p.add_argument("--periods", type=int, default=1)
    p.add_argument("--weekly-lookback-days", type=int, default=7)
    return p.parse_args()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise RuntimeError(f"{path}:{line_no}: row is not an object")
            rows.append(row)
    return rows


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, indent=2, sort_keys=True, default=str)
        f.write("\n")
    tmp.replace(path)


def parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def main() -> int:
    args = parse_args()
    repo = Path(args.repo)
    sys.path.insert(0, str(repo))
    sys.path.insert(0, str(repo / "src"))

    fred_path = (
        repo / "artifacts" / "current_run" / "00_sources" / "fred"
        / "signalforge_fred_regime_pipeline.json"
    )
    weekly_path = (
        repo / "artifacts" / "current_run" / "01_state" / "fred_weekly"
        / "signalforge_weekly_regime_feature_history_v1511.jsonl"
    )
    output_dir = (
        repo / "artifacts" / "current_run" / "01_state" / "regime_date_map"
    )
    result_path = output_dir / "signalforge_historical_regime_date_map.json"
    summary_path = output_dir / "refresh_summary.json"

    for path in (fred_path, weekly_path):
        if not path.exists():
            raise FileNotFoundError(path)

    from scripts import build_historical_regime_date_map as producer

    required_symbols = (
        "_regime_rows",
        "_build_weekly_context_asof",
        "_mapped_item",
    )
    missing = [name for name in required_symbols if not callable(getattr(producer, name, None))]
    if missing:
        raise RuntimeError(
            "Historical regime producer contract changed; missing callables: "
            + ", ".join(missing)
        )

    fred = read_json(fred_path)
    if not isinstance(fred, Mapping):
        raise RuntimeError("FRED source is not a JSON object.")

    weekly_rows = read_jsonl(weekly_path)
    target_dates: list[date] = []
    seen: set[date] = set()

    start = date.fromisoformat(args.start_date)
    end = date.fromisoformat(args.end_date)

    for row in weekly_rows:
        d = parse_date(row.get("feature_date"))
        if d is None or d < start or d > end:
            continue
        if d in seen:
            raise RuntimeError(f"Duplicate FRED Weekly feature date: {d}")
        seen.add(d)
        target_dates.append(d)

    target_dates.sort()

    if not target_dates:
        raise RuntimeError("No target dates found in accepted FRED Weekly history.")
    if target_dates[0] != start:
        raise RuntimeError(
            f"FRED Weekly history starts {target_dates[0]}, expected {start}."
        )
    if target_dates[-1] != end:
        raise RuntimeError(
            f"FRED Weekly history ends {target_dates[-1]}, expected {end}."
        )
    if len(target_dates) != 1317:
        raise RuntimeError(
            f"Expected 1,317 accepted target dates; found {len(target_dates):,}."
        )

    weekly_by_date = {
        str(row["feature_date"])[:10]: row
        for row in weekly_rows
        if parse_date(row.get("feature_date")) is not None
    }

    regime_rows = producer._regime_rows(fred)
    regime_dates = [parse_date(row.get("date")) for row in regime_rows]
    if not regime_rows or any(d is None for d in regime_dates):
        raise RuntimeError("Resolved FRED regime rows contain missing/invalid dates.")

    map_items: list[dict[str, Any]] = []
    unmatched_dates: list[str] = []
    weekly_context_failures: list[dict[str, Any]] = []
    overlay_mismatches: list[dict[str, Any]] = []

    for idx_target, quote_date in enumerate(target_dates, 1):
        index = bisect.bisect_right(regime_dates, quote_date) - 1
        if index < 0:
            unmatched_dates.append(quote_date.isoformat())
            continue

        matched = regime_rows[index]
        regime_date = parse_date(matched.get("date"))
        match_state = (
            "exact_date_match"
            if regime_date == quote_date
            else "prior_date_match"
        )

        weekly_context, weekly_failure = producer._build_weekly_context_asof(
            source_regime=fred,
            source_rows=regime_rows[: index + 1],
            quote_date=quote_date,
            matched_row=matched,
            max_macro_lookback_months=args.max_macro_lookback_months,
            periods=args.periods,
            weekly_lookback_days=args.weekly_lookback_days,
        )

        if weekly_failure:
            weekly_context_failures.append(dict(weekly_failure))

        item = producer._mapped_item(
            quote_date=quote_date,
            regime_date=regime_date,
            regime_match_state=match_state,
            matched_row=matched,
            weekly_context=weekly_context,
        )
        map_items.append(item)

        accepted = weekly_by_date.get(quote_date.isoformat()) or {}
        accepted_overlay = str(accepted.get("weekly_overlay_date") or "")[:10]
        map_overlay = str(item.get("weekly_overlay_date") or "")[:10]
        if accepted_overlay != map_overlay:
            overlay_mismatches.append(
                {
                    "quote_date": quote_date.isoformat(),
                    "accepted_weekly_overlay_date": accepted_overlay,
                    "map_weekly_overlay_date": map_overlay,
                }
            )

        if idx_target % 100 == 0 or idx_target == len(target_dates):
            print(
                f"mapped {idx_target:,}/{len(target_dates):,} "
                "full-calendar regime dates"
            )

    match_counts = Counter(
        str(item.get("regime_match_state") or "unknown") for item in map_items
    )
    regime_counts = Counter(
        str(item.get("regime_state") or "unknown") for item in map_items
    )
    macro_counts = Counter(
        str(item.get("macro_regime_label") or "unknown") for item in map_items
    )
    policy_counts = Counter(
        str(item.get("policy_regime_label") or "unknown") for item in map_items
    )
    planning_counts = Counter(
        str(item.get("weekly_planning_label") or "unknown") for item in map_items
    )
    weekly_status_counts = Counter(
        str(item.get("weekly_context_status") or "unknown") for item in map_items
    )

    chronology_violations = []
    for item in map_items:
        q = str(item.get("quote_date") or "")[:10]
        o = str(item.get("weekly_overlay_date") or "")[:10]
        if o and q and o > q:
            chronology_violations.append(
                {
                    "quote_date": q,
                    "weekly_overlay_date": o,
                }
            )

    is_ready = (
        len(map_items) == len(target_dates) == 1317
        and not unmatched_dates
        and not weekly_context_failures
        and not overlay_mismatches
        and not chronology_violations
    )

    result = {
        "artifact_type": "signalforge_historical_regime_date_map",
        "schema_version": "signalforge_historical_regime_date_map.v2",
        "status": "ready" if is_ready else "needs_review",
        "is_ready": is_ready,
        "requires_manual_approval": True,
        "mapping_mode": (
            "full_market_calendar_asof_latest_prior_fred_regime_"
            "with_weekly_policy_context"
        ),
        "date_iterator": "accepted_fred_weekly_feature_dates",
        "regime_source_path": str(fred_path),
        "weekly_feature_history_path": str(weekly_path),
        "source_artifacts": {
            "fred_regime_pipeline": fred.get("artifact_type"),
            "fred_weekly_feature_history": (
                "signalforge_weekly_regime_feature_history_v1511"
            ),
            "fred_weekly_policy_builder": (
                "signalforge_fred_weekly_regime_pipeline.v2"
            ),
        },
        "regime_row_count": len(regime_rows),
        "quote_date_count": len(target_dates),
        "mapped_quote_date_count": len(map_items),
        "unmatched_quote_date_count": len(unmatched_dates),
        "unmatched_quote_dates": unmatched_dates,
        "weekly_context_failure_count": len(weekly_context_failures),
        "weekly_context_failures": weekly_context_failures[:50],
        "accepted_overlay_mismatch_count": len(overlay_mismatches),
        "accepted_overlay_mismatches": overlay_mismatches[:50],
        "chronology_violation_count": len(chronology_violations),
        "chronology_violations": chronology_violations[:50],
        "regime_match_state_counts": dict(sorted(match_counts.items())),
        "regime_state_counts": dict(sorted(regime_counts.items())),
        "macro_regime_label_counts": dict(sorted(macro_counts.items())),
        "policy_regime_label_counts": dict(sorted(policy_counts.items())),
        "weekly_planning_label_counts": dict(sorted(planning_counts.items())),
        "weekly_context_status_counts": dict(sorted(weekly_status_counts.items())),
        "date_map_items": map_items,
        "next_step": "historical_behavior_row_normalizer",
        "order_intent": None,
        "broker_order_id": None,
        "automatic_action": None,
        "automatic_strategy_change": None,
        "automatic_parameter_change": None,
        "automatic_pause_action": None,
        "explicit_exclusions": fred.get("explicit_exclusions") or [],
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    if is_ready:
        write_json(result_path, result)

    summary = {
        "artifact_type": "signalforge_current_full_calendar_regime_date_map_refresh",
        "version": "1.0.0",
        "is_ready": is_ready,
        "target_date_count": len(target_dates),
        "mapped_date_count": len(map_items),
        "date_range": [
            target_dates[0].isoformat(),
            target_dates[-1].isoformat(),
        ],
        "regime_source_sha256": sha256(fred_path),
        "accepted_weekly_history_sha256": sha256(weekly_path),
        "result_path": str(result_path),
        "result_sha256": sha256(result_path) if is_ready else None,
        "unmatched_date_count": len(unmatched_dates),
        "weekly_context_failure_count": len(weekly_context_failures),
        "accepted_overlay_mismatch_count": len(overlay_mismatches),
        "chronology_violation_count": len(chronology_violations),
        "regime_match_state_counts": dict(sorted(match_counts.items())),
        "weekly_context_status_counts": dict(sorted(weekly_status_counts.items())),
    }
    write_json(summary_path, summary)

    print("\n--- full-calendar regime date map compact ---")
    print(f"is_ready:                       {is_ready}")
    print(f"target dates:                   {len(target_dates):,}")
    print(f"mapped dates:                   {len(map_items):,}")
    print(
        "date range:                     "
        f"{target_dates[0]} .. {target_dates[-1]}"
    )
    print(f"unmatched dates:                {len(unmatched_dates):,}")
    print(
        "weekly context failures:        "
        f"{len(weekly_context_failures):,}"
    )
    print(
        "accepted overlay mismatches:    "
        f"{len(overlay_mismatches):,}"
    )
    print(
        "chronology violations:          "
        f"{len(chronology_violations):,}"
    )
    print(f"summary:                        {summary_path}")

    if is_ready:
        print(f"result:                         {result_path}")
        print(f"result sha256:                  {summary['result_sha256']}")
        print("\nSTATUS: READY_FOR_HISTORICAL_BEHAVIOR")
        return 0

    print("\nSTATUS: BLOCKED")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())


