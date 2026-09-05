
from __future__ import annotations

import argparse
import calendar
import concurrent.futures
import datetime as dt
import importlib
import json
import shutil
import sys
import traceback
from pathlib import Path
from typing import Any

VERSION = "1.0.208"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V192_SUMMARY_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_chain_loader_parity_pilot_summary_v1192.json"
)
V1199_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_partition_calendar_enumerator_v1199/"
    "exact_loader_partition_calendar_summary_v1199.json"
)
V1205_SUMMARY_REL = Path(
    "artifacts/current_run/04_x_xt_argument_origin_trace_v1205/"
    "x_xt_argument_origin_trace_summary_v1205.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_loader_oracle_calendar_v1208"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

CURRENT_DATE = dt.date(2026, 8, 27)
KNOWN_PROVEN_DATES = {
    "2026-07-10",
    "2026-08-27",
}
ANCHORS = ["SPY", "QQQ", "AAXJ"]

# Safety bound only. It is NOT treated as the dataset start.
MAX_RANGEFINDER_LOOKBACK_YEARS = 12
EMPTY_QUARTER_STREAK_TO_CLOSE_LEFT_EDGE = 4
EXACT_LEFT_BUFFER_MONTHS = 2

REFERENCE_HISTORICAL_QUOTE_DATE_COUNT = 1282


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def import_producer(repo: Path):
    source = repo / SOURCE_REL
    module_dir = str(source.parent)
    if module_dir not in sys.path:
        sys.path.insert(0, module_dir)
    if source.stem in sys.modules:
        del sys.modules[source.stem]
    mod = importlib.import_module(source.stem)
    if not hasattr(mod, "merge_symbol") or not hasattr(mod, "DAY"):
        raise RuntimeError("accepted producer missing merge_symbol or DAY")
    return mod


def merged_row_count(result: Any) -> int:
    if result is None:
        return 0

    if isinstance(result, dict):
        for key in (
            "rows",
            "records",
            "data",
            "merged_rows",
            "chain_rows",
        ):
            value = result.get(key)
            if isinstance(value, list):
                return len(value)

        for value in result.values():
            if (
                isinstance(value, list)
                and all(isinstance(x, dict) for x in value)
            ):
                return len(value)

        return 0

    if isinstance(result, (list, tuple)):
        if all(isinstance(x, dict) for x in result):
            return len(result)
        for item in result:
            if (
                isinstance(item, list)
                and all(isinstance(x, dict) for x in item)
            ):
                return len(item)

    if hasattr(result, "to_dict") and callable(result.to_dict):
        try:
            rows = result.to_dict(orient="records")
            if isinstance(rows, list):
                return len(rows)
        except Exception:
            pass

    return 0


def probe_day(
    mod: Any,
    repo: Path,
    day: dt.date,
) -> dict[str, Any]:
    attempts = []

    for symbol in ANCHORS:
        mod.DAY = day.isoformat()
        try:
            result = mod.merge_symbol(str(repo), symbol)
            count = merged_row_count(result)
            attempts.append({
                "symbol": symbol,
                "status": "ok",
                "row_count": count,
            })
            if count > 0:
                return {
                    "has_data": True,
                    "decision_date": day.isoformat(),
                    "proof_symbol": symbol,
                    "proof_row_count": count,
                    "attempts": attempts,
                    "all_anchor_error": False,
                }
        except Exception:
            attempts.append({
                "symbol": symbol,
                "status": "error",
                "row_count": None,
                "traceback": traceback.format_exc(),
            })

    return {
        "has_data": False,
        "decision_date": day.isoformat(),
        "proof_symbol": None,
        "proof_row_count": 0,
        "attempts": attempts,
        "all_anchor_error": all(
            x["status"] == "error" for x in attempts
        ),
    }


def month_key(day: dt.date) -> tuple[int, int]:
    return day.year, day.month


def previous_month(year: int, month: int) -> tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


def shift_month(
    year: int,
    month: int,
    delta: int,
) -> tuple[int, int]:
    y, m = year, month
    if delta < 0:
        for _ in range(-delta):
            y, m = previous_month(y, m)
    else:
        for _ in range(delta):
            if m == 12:
                y, m = y + 1, 1
            else:
                y, m = y, m + 1
    return y, m


def month_first(year: int, month: int) -> dt.date:
    return dt.date(year, month, 1)


def month_last(year: int, month: int) -> dt.date:
    return dt.date(
        year,
        month,
        calendar.monthrange(year, month)[1],
    )


def nearest_weekday_in_month(
    year: int,
    month: int,
    preferred_day: int,
) -> dt.date | None:
    last_day = calendar.monthrange(year, month)[1]
    preferred_day = min(max(1, preferred_day), last_day)

    base = dt.date(year, month, preferred_day)

    # Search outward from the preferred day while remaining in-month.
    offsets = [0, 1, -1, 2, -2, 3, -3]
    for offset in offsets:
        candidate = base + dt.timedelta(days=offset)
        if candidate.month != month:
            continue
        if candidate.weekday() < 5:
            return candidate

    return None


def single_month_probe_day(
    year: int,
    month: int,
) -> dt.date | None:
    return nearest_weekday_in_month(
        year,
        month,
        15,
    )


def find_historical_range(
    repo: Path,
) -> tuple[dt.date, dict[str, Any]]:
    """
    Fast two-stage loader rangefinder.

    Stage A: move backward in 3-month jumps, one mid-month loader probe each.
             Require 4 consecutive empty quarterly probes after data has been
             observed. This is ~9x fewer loader calls than v1.0.208's
             3-probes-per-month walk.

    Stage B: refine only the narrow bracket between the first empty coarse
             month and the immediately newer data-bearing coarse month using
             one mid-month probe per month.

    The exact weekday scan still begins two months before the earliest refined
    data-bearing month, so coarse sampling cannot define the final left edge.
    """
    mod = import_producer(repo)

    current_year = CURRENT_DATE.year
    current_month = CURRENT_DATE.month
    lower_safety_year = current_year - MAX_RANGEFINDER_LOOKBACK_YEARS

    y, m = current_year, current_month

    coarse_records = []
    seen_any_data = False
    empty_quarter_streak = 0
    first_empty_after_data = None
    last_data_before_empty = None

    while y >= lower_safety_year:
        probe = single_month_probe_day(y, m)
        if probe is None or probe > CURRENT_DATE:
            y, m = shift_month(y, m, -3)
            continue

        rec = probe_day(mod, repo, probe)
        month_has_data = bool(rec["has_data"])

        coarse_records.append({
            "year": y,
            "month": m,
            "probe_date": probe.isoformat(),
            "has_data": month_has_data,
            "proof_symbol": rec.get("proof_symbol"),
            "proof_row_count": rec.get("proof_row_count"),
            "all_anchor_error": rec.get("all_anchor_error"),
        })

        print(
            f"coarse rangefinder {y:04d}-{m:02d}: "
            f"data={month_has_data} "
            f"probe={probe.isoformat()}",
            flush=True,
        )

        if month_has_data:
            seen_any_data = True
            empty_quarter_streak = 0
            first_empty_after_data = None
            last_data_before_empty = (y, m)
        elif seen_any_data:
            if first_empty_after_data is None:
                first_empty_after_data = (y, m)
            empty_quarter_streak += 1

        if (
            seen_any_data
            and empty_quarter_streak
            >= EMPTY_QUARTER_STREAK_TO_CLOSE_LEFT_EDGE
        ):
            break

        y, m = shift_month(y, m, -3)

    if not seen_any_data:
        raise RuntimeError(
            "coarse loader rangefinder recovered no historical data-bearing "
            "probe month"
        )

    if (
        first_empty_after_data is None
        or last_data_before_empty is None
        or empty_quarter_streak < EMPTY_QUARTER_STREAK_TO_CLOSE_LEFT_EDGE
    ):
        raise RuntimeError(
            "coarse loader rangefinder did not close the historical left edge "
            f"within {MAX_RANGEFINDER_LOOKBACK_YEARS} years"
        )

    # Chronological monthly refinement between the older first-empty coarse
    # month and the newer data-bearing coarse month.
    older_y, older_m = first_empty_after_data
    newer_y, newer_m = last_data_before_empty

    refine_months = []
    ry, rm = older_y, older_m
    while (ry, rm) <= (newer_y, newer_m):
        refine_months.append((ry, rm))
        ry, rm = shift_month(ry, rm, 1)

    refine_records = []
    earliest_refined_data = None

    for ry, rm in refine_months:
        probe = single_month_probe_day(ry, rm)
        if probe is None or probe > CURRENT_DATE:
            continue

        rec = probe_day(mod, repo, probe)
        has_data = bool(rec["has_data"])

        refine_records.append({
            "year": ry,
            "month": rm,
            "probe_date": probe.isoformat(),
            "has_data": has_data,
            "proof_symbol": rec.get("proof_symbol"),
            "proof_row_count": rec.get("proof_row_count"),
            "all_anchor_error": rec.get("all_anchor_error"),
        })

        print(
            f"refine rangefinder {ry:04d}-{rm:02d}: "
            f"data={has_data} "
            f"probe={probe.isoformat()}",
            flush=True,
        )

        if has_data and earliest_refined_data is None:
            earliest_refined_data = (ry, rm)

    if earliest_refined_data is None:
        raise RuntimeError(
            "monthly refinement found no data-bearing month inside the "
            "coarse empty/data transition bracket"
        )

    start_y, start_m = shift_month(
        earliest_refined_data[0],
        earliest_refined_data[1],
        -EXACT_LEFT_BUFFER_MONTHS,
    )
    exact_start = month_first(start_y, start_m)

    evidence = {
        "rangefinder_mode": (
            "quarterly loader probes backward plus narrow monthly refinement"
        ),
        "anchors": ANCHORS,
        "current_date": CURRENT_DATE.isoformat(),
        "max_lookback_years_safety_bound": MAX_RANGEFINDER_LOOKBACK_YEARS,
        "coarse_month_step": 3,
        "coarse_probe_day": "nearest weekday to day 15",
        "empty_quarter_streak_to_close_left_edge": (
            EMPTY_QUARTER_STREAK_TO_CLOSE_LEFT_EDGE
        ),
        "coarse_probe_count": len(coarse_records),
        "first_empty_coarse_month": (
            f"{first_empty_after_data[0]:04d}-"
            f"{first_empty_after_data[1]:02d}"
        ),
        "last_data_coarse_month": (
            f"{last_data_before_empty[0]:04d}-"
            f"{last_data_before_empty[1]:02d}"
        ),
        "monthly_refine_probe_count": len(refine_records),
        "earliest_refined_data_month": (
            f"{earliest_refined_data[0]:04d}-"
            f"{earliest_refined_data[1]:02d}"
        ),
        "exact_left_buffer_months": EXACT_LEFT_BUFFER_MONTHS,
        "exact_probe_start_date": exact_start.isoformat(),
        "coarse_records": coarse_records,
        "refine_records": refine_records,
    }

    return exact_start, evidence

def weekdays_between(
    start: dt.date,
    end: dt.date,
) -> list[str]:
    rows = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            rows.append(cur.isoformat())
        cur += dt.timedelta(days=1)
    return rows


def worker_year(
    repo_text: str,
    year: int,
    days: list[str],
    partial_dir_text: str,
) -> dict[str, Any]:
    repo = Path(repo_text)
    partial_dir = Path(partial_dir_text)
    partial_dir.mkdir(parents=True, exist_ok=True)

    out_path = partial_dir / f"{year}.json"

    if out_path.is_file():
        try:
            existing = read_json(out_path)
            if (
                existing.get("runtime_version") == VERSION
                and existing.get("year") == year
                and existing.get("candidate_weekday_count") == len(days)
                and existing.get("first_candidate_date")
                == (days[0] if days else None)
                and existing.get("last_candidate_date")
                == (days[-1] if days else None)
            ):
                return {
                    "year": year,
                    "status": "reused",
                    "calendar_date_count": existing.get(
                        "calendar_date_count"
                    ),
                    "probe_failure_count": existing.get(
                        "probe_failure_count"
                    ),
                    "path": str(out_path),
                }
        except Exception:
            pass

    mod = import_producer(repo)

    calendar_rows = []
    probe_failures = []

    for idx, day_text in enumerate(days, 1):
        day = dt.date.fromisoformat(day_text)
        rec = probe_day(mod, repo, day)

        if idx % 50 == 0 or idx == len(days):
            print(
                f"year {year} progress: {idx}/{len(days)} weekdays "
                f"calendar_dates={len(calendar_rows)}",
                flush=True,
            )

        if rec["has_data"]:
            calendar_rows.append({
                "decision_date": day_text,
                "proof_symbol": rec["proof_symbol"],
                "proof_row_count": rec["proof_row_count"],
            })

        if rec["all_anchor_error"]:
            probe_failures.append(rec)

    payload = {
        "runtime_version": VERSION,
        "year": year,
        "candidate_weekday_count": len(days),
        "first_candidate_date": days[0] if days else None,
        "last_candidate_date": days[-1] if days else None,
        "calendar_date_count": len(calendar_rows),
        "calendar_rows": calendar_rows,
        "probe_failure_count": len(probe_failures),
        "probe_failures": probe_failures[:25],
        "anchors": ANCHORS,
    }
    write_json(out_path, payload)

    return {
        "year": year,
        "status": "built",
        "calendar_date_count": len(calendar_rows),
        "probe_failure_count": len(probe_failures),
        "path": str(out_path),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workers = max(1, min(8, args.workers))

    required = {
        "source": repo / SOURCE_REL,
        "v192_summary": repo / V192_SUMMARY_REL,
        "v1199_summary": repo / V1199_SUMMARY_REL,
        "v1205_summary": repo / V1205_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v192 = read_json(required["v192_summary"])
    if (
        v192.get("decision")
        != "DATE_PARAMETERIZED_STANDALONE_CHAIN_LOADER_PARITY_PILOT_PROVEN"
    ):
        raise RuntimeError("v1.0.192 loader parity is not proven")

    v1199 = read_json(required["v1199_summary"])
    if v1199.get("candidate_file_count") != 54:
        raise RuntimeError(
            f"v1.0.199 loader partition file count changed: "
            f"{v1199.get('candidate_file_count')} != 54"
        )

    v1205 = read_json(required["v1205_summary"])

    print("--- loader-oracle observation calendar v1.0.208 ---")
    print("clean loader parity:          PROVEN v1.0.192")
    print("partition mechanism:          PROVEN v1.0.199")
    print("partition date-token envelope:DISCARDED v1.0.206")
    print("raw x/xt calendar branch:     CLOSED")
    print(
        "x provenance:                "
        f"generic finite(v), "
        f"{v1205.get('x_callsite_origin_count')} call sites"
    )
    print(f"anchors:                      {ANCHORS}")
    print("range discovery:              FAST QUARTERLY LOADER MEMBERSHIP")
    print("calendar membership:          LOADER MEMBERSHIP")
    print("full authority scan:          NO")
    print("raw timestamp parsing:        NO")
    print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    range_path = out_dir / "loader_oracle_rangefinder_v1208.json"

    if range_path.is_file():
        range_payload = read_json(range_path)
        if (
            range_payload.get("runtime_version") == VERSION
            and range_payload.get("exact_probe_start_date")
        ):
            exact_start = dt.date.fromisoformat(
                range_payload["exact_probe_start_date"]
            )
            range_ev = range_payload
            print(
                f"rangefinder:                  REUSED "
                f"start={exact_start}",
                flush=True,
            )
        else:
            exact_start, range_ev = find_historical_range(repo)
            range_ev = {
                "runtime_version": VERSION,
                **range_ev,
            }
            write_json(range_path, range_ev)
    else:
        print("--- loader rangefinder ---")
        exact_start, range_ev = find_historical_range(repo)
        range_ev = {
            "runtime_version": VERSION,
            **range_ev,
        }
        write_json(range_path, range_ev)

    candidate_days = weekdays_between(
        exact_start,
        CURRENT_DATE,
    )

    by_year: dict[int, list[str]] = {}
    for day in candidate_days:
        by_year.setdefault(int(day[:4]), []).append(day)

    print()
    print("--- exact loader calendar membership ---")
    print(f"exact start date:             {exact_start}")
    print(f"current date:                 {CURRENT_DATE}")
    print(f"candidate weekdays:           {len(candidate_days)}")
    print(f"years:                        {sorted(by_year)}")
    print(f"workers:                      {workers}")
    print()

    partial_dir = out_dir / "_year_checkpoints"
    partial_dir.mkdir(parents=True, exist_ok=True)

    results = []

    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers
    ) as ex:
        futures = {
            ex.submit(
                worker_year,
                str(repo),
                year,
                days,
                str(partial_dir),
            ): year
            for year, days in sorted(by_year.items())
        }

        for future in concurrent.futures.as_completed(futures):
            year = futures[future]
            rec = future.result()
            results.append(rec)
            print(
                f"year {year}: status={rec['status']} "
                f"calendar_dates={rec['calendar_date_count']} "
                f"probe_failures={rec['probe_failure_count']}",
                flush=True,
            )

    calendar_rows = []
    probe_failure_count = 0

    for year in sorted(by_year):
        payload = read_json(
            partial_dir / f"{year}.json"
        )
        calendar_rows.extend(
            payload.get("calendar_rows") or []
        )
        probe_failure_count += int(
            payload.get("probe_failure_count") or 0
        )

    by_date = {}
    for row in calendar_rows:
        day = row["decision_date"]
        prior = by_date.get(day)
        if (
            prior is None
            or (row.get("proof_row_count") or 0)
            > (prior.get("proof_row_count") or 0)
        ):
            by_date[day] = row

    dates = sorted(by_date)
    calendar_rows = [by_date[d] for d in dates]

    anchor_counts = {}
    for row in calendar_rows:
        symbol = row["proof_symbol"]
        anchor_counts[symbol] = (
            anchor_counts.get(symbol, 0) + 1
        )

    blockers = []
    warnings = []

    if probe_failure_count:
        blockers.append(
            f"all_anchor_probe_failure_dates:{probe_failure_count}"
        )

    if len(dates) < 100:
        blockers.append(
            f"loader_oracle_calendar_has_fewer_than_100_dates:{len(dates)}"
        )

    missing_known = sorted(
        KNOWN_PROVEN_DATES - set(dates)
    )
    if missing_known:
        blockers.append(
            "loader_oracle_calendar_missing_known_proven_dates:"
            + ",".join(missing_known)
        )

    # Verify that the exact left buffer actually reached beyond the first
    # observed date. If data exists on the very first candidate weekday, the
    # rangefinder may still have truncated the left edge.
    if dates and dates[0] == candidate_days[0]:
        blockers.append(
            "loader_oracle_left_edge_not_closed:"
            "data_present_on_first_candidate_weekday"
        )

    difference = (
        len(dates) - REFERENCE_HISTORICAL_QUOTE_DATE_COUNT
    )
    if abs(difference) > 100:
        warnings.append(
            "loader_oracle_date_count_differs_materially_from_"
            f"prior_1282_reference:{len(dates)}"
        )

    ready = not blockers

    if ready:
        decision = "EXACT_LOADER_ORACLE_OBSERVATION_CALENDAR_PROVEN"
        next_gate = "BUILD_DATE_RANGE_PANEL_USING_PROVEN_LOADER_CALENDAR"
    else:
        decision = "EXACT_LOADER_ORACLE_OBSERVATION_CALENDAR_BLOCKED"
        next_gate = "RECONCILE_ONLY_LOADER_ORACLE_LEFT_EDGE_OR_PROBE_FAILURE"

    calendar_path = (
        out_dir / "exact_loader_oracle_observation_calendar_v1208.json"
    )
    write_json(calendar_path, {
        "runtime_version": VERSION,
        "calendar_authority": (
            "accepted clean merge_symbol loader membership"
        ),
        "rangefinder_authority": (
            "accepted clean merge_symbol loader monthly probes"
        ),
        "anchors": ANCHORS,
        "exact_probe_start_date": exact_start.isoformat(),
        "candidate_weekday_count": len(candidate_days),
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "known_proven_dates_present": sorted(
            KNOWN_PROVEN_DATES & set(dates)
        ),
        "anchor_proof_counts": anchor_counts,
        "dates": dates,
        "rows": calendar_rows,
    })

    evidence = {
        "artifact_type": (
            "signalforge_exact_loader_oracle_observation_calendar_evidence"
        ),
        "runtime_version": VERSION,
        "loader_authority": "v1.0.192",
        "partition_path_authority": "v1.0.199",
        "v1206_partition_token_rangefinder_superseded": True,
        "v1208_monthly_three_probe_rangefinder_superseded_for_cost": True,
        "closed_raw_time_branch": {
            "v1205_decision": v1205.get("decision"),
            "x_unresolved_names": v1205.get(
                "x_unresolved_names"
            ),
            "x_callsite_origin_count": v1205.get(
                "x_callsite_origin_count"
            ),
            "reason": (
                "x is generic finite(v) input for option numeric "
                "fields, not observation time"
            ),
        },
        "rangefinder": range_ev,
        "exact_probe_start_date": exact_start.isoformat(),
        "candidate_weekday_count": len(candidate_days),
        "year_worker_results": sorted(
            results,
            key=lambda x: x["year"],
        ),
        "probe_failure_count": probe_failure_count,
        "calendar_date_count": len(dates),
        "calendar_first_date": dates[0] if dates else None,
        "calendar_last_date": dates[-1] if dates else None,
        "anchor_proof_counts": anchor_counts,
        "known_proven_dates": sorted(KNOWN_PROVEN_DATES),
        "missing_known_proven_dates": missing_known,
        "prior_reference_date_count": (
            REFERENCE_HISTORICAL_QUOTE_DATE_COUNT
        ),
        "calendar": str(calendar_path),
        "full_authority_walk_used": False,
        "raw_timestamp_parsing_used": False,
    }
    evidence_path = (
        out_dir / "exact_loader_oracle_calendar_evidence_v1208.json"
    )
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": (
            "signalforge_exact_loader_oracle_observation_calendar_contract"
        ),
        "runtime_version": VERSION,
        "rangefinder_rule": (
            "probe one mid-month weekday every 3 months backward with "
            "exact merge_symbol; after data is observed require four "
            "consecutive empty quarterly probes, refine only the transition "
            "bracket monthly, then exact-scan from two months before the "
            "earliest refined data month"
        ),
        "membership_rule": (
            "weekday is observation date iff accepted merge_symbol "
            "returns nonempty chain for at least one of SPY,QQQ,AAXJ"
        ),
        "known_proven_dates_required": sorted(KNOWN_PROVEN_DATES),
        "raw_timestamp_calendar_parsing_allowed": False,
        "partition_date_token_rangefinding_allowed": False,
        "broad_authority_file_scan_allowed": False,
        "search_request_allowed": False,
        "opportunity_population_restriction_allowed": False,
        "strategy_family_eligibility_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = (
        out_dir / "exact_loader_oracle_calendar_contract_v1208.json"
    )
    write_json(contract_path, contract)

    summary = {
        "artifact_type": (
            "signalforge_exact_loader_oracle_observation_calendar_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "exact_probe_start_date": exact_start.isoformat(),
        "candidate_weekday_count": len(candidate_days),
        "calendar_date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "anchor_proof_counts": anchor_counts,
        "probe_failure_count": probe_failure_count,
        "known_proven_dates_present": sorted(
            KNOWN_PROVEN_DATES & set(dates)
        ),
        "missing_known_proven_dates": missing_known,
        "prior_reference_date_count": (
            REFERENCE_HISTORICAL_QUOTE_DATE_COUNT
        ),
        "date_count_difference_vs_reference": difference,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "calendar": str(calendar_path),
        "rangefinder": str(range_path),
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = (
        out_dir / "exact_loader_oracle_calendar_summary_v1208.json"
    )
    write_json(summary_path, summary)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"exact_probe_start_date:       {exact_start.isoformat()}")
    print(f"candidate_weekdays:           {len(candidate_days)}")
    print(f"calendar_date_count:          {len(dates)}")
    print(f"first_date:                   {summary['first_date']}")
    print(f"last_date:                    {summary['last_date']}")
    print(f"anchor_proof_counts:          {anchor_counts}")
    print(f"probe_failure_count:          {probe_failure_count}")
    print(
        "known_proven_dates_present:  "
        f"{summary['known_proven_dates_present']}"
    )
    print(
        "date_count_vs_1282_reference: "
        f"{len(dates)} ({difference:+d})"
    )
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"calendar:                     {calendar_path}")
    print(f"rangefinder:                  {range_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
