
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import importlib
import json
import math
import os
import re
import shutil
import sys
import traceback
from pathlib import Path
from typing import Any

VERSION = "1.0.206"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V1199_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_partition_calendar_enumerator_v1199/"
    "exact_loader_partition_calendar_evidence_v1199.json"
)
V1199_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_partition_calendar_enumerator_v1199/"
    "exact_loader_partition_calendar_summary_v1199.json"
)
V1205_SUMMARY_REL = Path(
    "artifacts/current_run/04_x_xt_argument_origin_trace_v1205/"
    "x_xt_argument_origin_trace_summary_v1205.json"
)
V192_SUMMARY_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_chain_loader_parity_pilot_summary_v1192.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_loader_oracle_calendar_v1206"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

MAX_DATE = dt.date(2026, 8, 27)
KNOWN_PROVEN_DATES = {
    "2026-07-10",
    "2026-08-27",
}

ANCHORS = ["SPY", "QQQ", "AAXJ"]

# The project previously observed ~1,282 historical option quote dates. This is
# diagnostic context only, not a hard equality gate.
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
    if not hasattr(mod, "merge_symbol"):
        raise RuntimeError("accepted producer missing merge_symbol")
    if not hasattr(mod, "DAY"):
        raise RuntimeError("accepted producer missing DAY global")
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

        # Some loader variants return one symbol result with a nested status.
        for value in result.values():
            if isinstance(value, list) and all(
                isinstance(x, dict) for x in value
            ):
                return len(value)

        return 0

    if isinstance(result, (list, tuple)):
        if all(isinstance(x, dict) for x in result):
            return len(result)
        for item in result:
            if isinstance(item, list) and all(
                isinstance(x, dict) for x in item
            ):
                return len(item)
        return 0

    if hasattr(result, "to_dict") and callable(result.to_dict):
        try:
            rows = result.to_dict(orient="records")
            if isinstance(rows, list):
                return len(rows)
        except Exception:
            pass

    return 0


def month_last_day(year: int, month: int) -> dt.date:
    if month == 12:
        return dt.date(year, 12, 31)
    return dt.date(year, month + 1, 1) - dt.timedelta(days=1)


def quarter_bounds(year: int, quarter: int) -> tuple[dt.date, dt.date]:
    month = 1 + (quarter - 1) * 3
    start = dt.date(year, month, 1)
    end = month_last_day(year, month + 2)
    return start, end


def temporal_bounds_from_text(text: str) -> list[dict[str, Any]]:
    rows = []

    # YYYY-MM-DD / YYYY_MM_DD / YYYYMMDD
    for m in re.finditer(
        r"(?<!\d)(20(?:1\d|2[0-6]))[-_]?([01]\d)[-_]?([0-3]\d)(?!\d)",
        text,
    ):
        try:
            d = dt.date(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
            )
        except Exception:
            continue
        if d <= MAX_DATE:
            rows.append({
                "kind": "day",
                "token": m.group(0),
                "start": d.isoformat(),
                "end": d.isoformat(),
            })

    # YYYYQn / YYYY_Qn / YYYY-Qn
    for m in re.finditer(
        r"(?<![A-Za-z0-9])(20(?:1\d|2[0-6]))[-_]?Q([1-4])(?![A-Za-z0-9])",
        text,
        re.IGNORECASE,
    ):
        start, end = quarter_bounds(
            int(m.group(1)),
            int(m.group(2)),
        )
        if start <= MAX_DATE:
            rows.append({
                "kind": "quarter",
                "token": m.group(0),
                "start": start.isoformat(),
                "end": min(end, MAX_DATE).isoformat(),
            })

    # Qn_YYYY / Qn-YYYY
    for m in re.finditer(
        r"(?<![A-Za-z0-9])Q([1-4])[-_]?(20(?:1\d|2[0-6]))(?![A-Za-z0-9])",
        text,
        re.IGNORECASE,
    ):
        start, end = quarter_bounds(
            int(m.group(2)),
            int(m.group(1)),
        )
        if start <= MAX_DATE:
            rows.append({
                "kind": "quarter",
                "token": m.group(0),
                "start": start.isoformat(),
                "end": min(end, MAX_DATE).isoformat(),
            })

    # YYYY-MM / YYYY_MM / YYYYMM, but do not double-use full day tokens.
    for m in re.finditer(
        r"(?<!\d)(20(?:1\d|2[0-6]))[-_]?([01]\d)(?![-_]?\d{2})(?!\d)",
        text,
    ):
        year, month = int(m.group(1)), int(m.group(2))
        if not 1 <= month <= 12:
            continue
        start = dt.date(year, month, 1)
        end = month_last_day(year, month)
        if start <= MAX_DATE:
            rows.append({
                "kind": "month",
                "token": m.group(0),
                "start": start.isoformat(),
                "end": min(end, MAX_DATE).isoformat(),
            })

    return rows


def derive_partition_envelope(
    evidence: dict[str, Any],
) -> tuple[dt.date, dt.date, dict[str, Any]]:
    texts = []

    for path in evidence.get("enumerated_candidate_files") or []:
        texts.append(str(path))

    for family in evidence.get("partition_families") or []:
        for key in (
            "partition_component",
            "partition_token",
            "prefix",
            "traced_path",
        ):
            value = family.get(key)
            if value:
                texts.append(str(value))
        for path in family.get("matched_files") or []:
            texts.append(str(path))

    bounds = []
    for text in texts:
        for rec in temporal_bounds_from_text(text):
            rec = dict(rec)
            rec["source_text"] = text
            bounds.append(rec)

    if not bounds:
        raise RuntimeError(
            "exact loader partition evidence contains no recoverable "
            "day/month/quarter tokens"
        )

    # Prefer quarter/month/day evidence. Do not invent year-only ranges.
    starts = [dt.date.fromisoformat(x["start"]) for x in bounds]
    ends = [dt.date.fromisoformat(x["end"]) for x in bounds]

    first = min(starts)
    last = min(max(ends), MAX_DATE)

    # The partition trace was probed only from 2025 onward. Its enumerated
    # siblings should expose older partitions if the exact family pattern does.
    # Refuse a suspiciously tiny envelope rather than silently building a
    # partial historical calendar.
    span_days = (last - first).days + 1
    if span_days < 365:
        raise RuntimeError(
            f"partition-derived envelope is suspiciously short: "
            f"{first}..{last} ({span_days} days)"
        )

    evidence_out = {
        "bound_record_count": len(bounds),
        "kind_counts": dict(
            __import__("collections").Counter(x["kind"] for x in bounds)
        ),
        "first_date": first.isoformat(),
        "last_date": last.isoformat(),
        "span_days": span_days,
        "sample_bounds": bounds[:100],
    }
    return first, last, evidence_out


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
                and existing.get("first_candidate_date") == (
                    days[0] if days else None
                )
                and existing.get("last_candidate_date") == (
                    days[-1] if days else None
                )
            ):
                return {
                    "year": year,
                    "status": "reused",
                    "path": str(out_path),
                    "calendar_date_count": existing.get(
                        "calendar_date_count"
                    ),
                    "probe_failure_count": existing.get(
                        "probe_failure_count"
                    ),
                }
        except Exception:
            pass

    mod = import_producer(repo)

    calendar_rows = []
    probe_failures = []

    for idx, day in enumerate(days, 1):
        accepted = None
        anchor_attempts = []

        for symbol in ANCHORS:
            mod.DAY = day
            try:
                result = mod.merge_symbol(str(repo), symbol)
                count = merged_row_count(result)
                anchor_attempts.append({
                    "symbol": symbol,
                    "row_count": count,
                    "status": "ok",
                })
                if count > 0:
                    accepted = {
                        "decision_date": day,
                        "proof_symbol": symbol,
                        "proof_row_count": count,
                    }
                    break
            except Exception:
                anchor_attempts.append({
                    "symbol": symbol,
                    "row_count": None,
                    "status": "error",
                    "traceback": traceback.format_exc(),
                })

        if accepted is not None:
            calendar_rows.append(accepted)

        if all(x["status"] == "error" for x in anchor_attempts):
            probe_failures.append({
                "decision_date": day,
                "anchor_attempts": anchor_attempts,
            })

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
        "path": str(out_path),
        "calendar_date_count": len(calendar_rows),
        "probe_failure_count": len(probe_failures),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workers = max(1, min(6, args.workers))

    required = {
        "source": repo / SOURCE_REL,
        "v1199_evidence": repo / V1199_EVIDENCE_REL,
        "v1199_summary": repo / V1199_SUMMARY_REL,
        "v1205_summary": repo / V1205_SUMMARY_REL,
        "v192_summary": repo / V192_SUMMARY_REL,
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
            f"v1.0.199 candidate partition file count changed: "
            f"{v1199.get('candidate_file_count')} != 54"
        )

    # v1205 proves that x is merely generic finite(v) input. It is intentionally
    # NOT a prerequisite for success; it is recorded to close that false branch.
    v1205 = read_json(required["v1205_summary"])

    partition_ev = read_json(required["v1199_evidence"])
    first, last, envelope_ev = derive_partition_envelope(partition_ev)

    candidate_days = weekdays_between(first, last)
    by_year: dict[int, list[str]] = {}
    for day in candidate_days:
        year = int(day[:4])
        by_year.setdefault(year, []).append(day)

    print("--- loader-oracle observation calendar v1.0.206 ---")
    print("clean loader parity:          PROVEN v1.0.192")
    print("partition/path family:        PROVEN v1.0.199")
    print("raw x/xt archaeology:         CLOSED AS FALSE LEAD")
    print(
        "v1.0.205 x origin:            generic finite(v) converter "
        f"({v1205.get('x_callsite_origin_count')} call sites)"
    )
    print(f"anchors:                      {ANCHORS}")
    print(f"partition-derived first date: {first}")
    print(f"partition-derived last date:  {last}")
    print(f"candidate weekdays:           {len(candidate_days)}")
    print(f"calendar years:               {sorted(by_year)}")
    print(f"workers:                      {workers}")
    print("membership authority:         merge_symbol(DAY=day) nonempty")
    print("weekends probed:               NO")
    print("full authority file scan:     NO")
    print("timestamp/header parsing:      NO")
    print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    partial_dir = out_dir / "_year_checkpoints"
    partial_dir.mkdir(parents=True, exist_ok=True)

    print("--- exact loader membership probes ---")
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
        payload = read_json(partial_dir / f"{year}.json")
        calendar_rows.extend(payload.get("calendar_rows") or [])
        probe_failure_count += int(
            payload.get("probe_failure_count") or 0
        )

    # Deduplicate and sort.
    by_date = {}
    for row in calendar_rows:
        day = row["decision_date"]
        if day not in by_date:
            by_date[day] = row
        else:
            # Prefer higher row-count proof if duplicate for any reason.
            if (
                row.get("proof_row_count") or 0
            ) > (
                by_date[day].get("proof_row_count") or 0
            ):
                by_date[day] = row

    calendar_rows = [
        by_date[day] for day in sorted(by_date)
    ]
    dates = [x["decision_date"] for x in calendar_rows]

    anchor_counts = {}
    for row in calendar_rows:
        symbol = row["proof_symbol"]
        anchor_counts[symbol] = anchor_counts.get(symbol, 0) + 1

    blockers = []
    warnings = []

    if probe_failure_count != 0:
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

    if dates:
        # Since envelope is partition-derived, absence of a quote on first/last
        # partition day is not itself a blocker.
        if abs(
            len(dates) - REFERENCE_HISTORICAL_QUOTE_DATE_COUNT
        ) > 100:
            warnings.append(
                "loader_oracle_date_count_differs_materially_from_prior_"
                f"1282_date_reference:{len(dates)}"
            )

    ready = not blockers

    if ready:
        decision = "EXACT_LOADER_ORACLE_OBSERVATION_CALENDAR_PROVEN"
        next_gate = "BUILD_DATE_RANGE_PANEL_USING_PROVEN_LOADER_CALENDAR"
    else:
        decision = "EXACT_LOADER_ORACLE_OBSERVATION_CALENDAR_BLOCKED"
        next_gate = "RECONCILE_ONLY_PARTITION_ENVELOPE_OR_ANCHOR_MEMBERSHIP"

    calendar_path = out_dir / "exact_loader_oracle_observation_calendar_v1206.json"
    write_json(calendar_path, {
        "runtime_version": VERSION,
        "calendar_authority": (
            "accepted clean merge_symbol loader; date included iff at least "
            "one high-coverage anchor returns a nonempty chain"
        ),
        "anchors": ANCHORS,
        "partition_envelope": {
            "first_date": first.isoformat(),
            "last_date": last.isoformat(),
        },
        "candidate_weekday_count": len(candidate_days),
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "known_proven_dates_present": sorted(
            KNOWN_PROVEN_DATES & set(dates)
        ),
        "anchor_proof_counts": anchor_counts,
        "rows": calendar_rows,
        "dates": dates,
    })

    evidence = {
        "artifact_type": "signalforge_exact_loader_oracle_observation_calendar_evidence",
        "runtime_version": VERSION,
        "loader_authority": "v1.0.192",
        "partition_authority": "v1.0.199",
        "closed_false_branch": {
            "x_xt_raw_time_interpretation": "closed",
            "v1205_decision": v1205.get("decision"),
            "v1205_x_unresolved_name": (
                v1205.get("x_unresolved_names") or []
            ),
            "v1205_x_callsite_origin_count": (
                v1205.get("x_callsite_origin_count")
            ),
            "reason": (
                "x is the generic finite(v) converter argument and is used "
                "for bid/ask/delta/IV/Greeks/volume/OI, not observation time"
            ),
        },
        "partition_envelope_evidence": envelope_ev,
        "anchors": ANCHORS,
        "candidate_weekday_count": len(candidate_days),
        "years": sorted(by_year),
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
        "prior_reference_date_count": REFERENCE_HISTORICAL_QUOTE_DATE_COUNT,
        "calendar": str(calendar_path),
        "weekends_probed": False,
        "full_authority_walk_used": False,
        "raw_timestamp_parsing_used": False,
    }
    evidence_path = out_dir / "exact_loader_oracle_calendar_evidence_v1206.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_exact_loader_oracle_observation_calendar_contract",
        "runtime_version": VERSION,
        "loader_membership_rule": (
            "weekday is an observation date iff accepted merge_symbol returns "
            "a nonempty chain for at least one anchor in SPY,QQQ,AAXJ order"
        ),
        "candidate_date_envelope_source": (
            "v1.0.199 exact loader partition/path family"
        ),
        "weekend_candidate_dates_allowed": False,
        "raw_timestamp_calendar_parsing_allowed": False,
        "broad_authority_file_scan_allowed": False,
        "search_request_allowed": False,
        "opportunity_population_restriction_allowed": False,
        "strategy_family_eligibility_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "exact_loader_oracle_calendar_contract_v1206.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_exact_loader_oracle_observation_calendar_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "partition_first_date": first.isoformat(),
        "partition_last_date": last.isoformat(),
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
        "prior_reference_date_count": REFERENCE_HISTORICAL_QUOTE_DATE_COUNT,
        "date_count_difference_vs_reference": (
            len(dates) - REFERENCE_HISTORICAL_QUOTE_DATE_COUNT
        ),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "calendar": str(calendar_path),
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "exact_loader_oracle_calendar_summary_v1206.json"
    write_json(summary_path, summary)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"partition_first_date:         {first.isoformat()}")
    print(f"partition_last_date:          {last.isoformat()}")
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
        f"{len(dates)} ({summary['date_count_difference_vs_reference']:+d})"
    )
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"calendar:                     {calendar_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
