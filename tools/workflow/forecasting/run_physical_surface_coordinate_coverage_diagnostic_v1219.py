
from __future__ import annotations

import argparse
import collections
import json
import math
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.219"

ROWS_REL = Path(
    "artifacts/current_run/04_historical_surface_offset_coverage_canary_v1218/"
    "historical_surface_offset_coverage_canary_rows_v1218.jsonl"
)
SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_surface_offset_coverage_canary_v1218/"
    "historical_surface_offset_coverage_canary_summary_v1218.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_physical_surface_coordinate_coverage_diagnostic_v1219"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

SKEW_ERROR_THRESHOLDS = [0.025, 0.05, 0.075, 0.10, 0.15, 0.20]

TERM_QUALITY_TIERS = [
    ("tight", 5, 10),
    ("moderate", 10, 20),
    ("broad", 15, 30),
    ("permissive", 30, 60),
]

ATM_NEAR_DTE_THRESHOLDS = [5, 10, 15, 20, 30]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def finite(v: Any) -> float | None:
    try:
        x = float(v)
    except Exception:
        return None
    return x if math.isfinite(x) else None


def frac(n: int, d: int) -> float:
    return n / d if d else 0.0


def percentile(values: list[float], q: float) -> float | None:
    vals = sorted(x for x in values if x is not None and math.isfinite(x))
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    p = (len(vals) - 1) * q
    lo = int(math.floor(p))
    hi = int(math.ceil(p))
    if lo == hi:
        return vals[lo]
    w = p - lo
    return vals[lo] * (1 - w) + vals[hi] * w


def load_rows(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def coordinate_presence(row: dict[str, Any]) -> dict[str, bool]:
    return {
        "atm": finite(row.get("atm_iv_30d")) is not None,
        "skew": finite(row.get("skew_25delta")) is not None,
        "term": finite(row.get("atm_term_slope")) is not None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "rows": repo / ROWS_REL,
        "summary": repo / SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1218 = read_json(required["summary"])
    if s1218.get("decision") != "OFFSET_PRIMARY_HISTORICAL_SURFACE_COVERAGE_CANARY_BLOCKED":
        raise RuntimeError("v1.0.218 is not in expected blocked state")

    rows = load_rows(required["rows"])

    if len(rows) != int(s1218.get("surface_row_count") or 0):
        raise RuntimeError(
            f"v1218 row count mismatch: rows={len(rows)} "
            f"summary={s1218.get('surface_row_count')}"
        )

    print("--- physical surface coordinate coverage diagnostic v1.0.219 ---")
    print(f"input rows:                   {len(rows)}")
    print(f"input dates:                  {len(set(r.get('quote_date') for r in rows))}")
    print("new option-data reads:        NO")
    print("new source-offset seeks:      NO")
    print("purpose:                      split ATM/skew/term coverage")
    print()

    total = len(rows)
    dates = sorted(set(str(r.get("quote_date")) for r in rows if r.get("quote_date")))
    symbols = sorted(set(str(r.get("symbol")) for r in rows if r.get("symbol")))

    presence_counts = collections.Counter()
    date_presence = {
        d: collections.Counter()
        for d in dates
    }
    symbol_presence = {
        s: collections.Counter()
        for s in symbols
    }

    blocker_counts = collections.Counter()

    near_dte_errors = []
    far_dte_errors = []
    call25_errors = []
    put25_errors = []

    for row in rows:
        p = coordinate_presence(row)
        d = str(row.get("quote_date"))
        s = str(row.get("symbol"))

        for coord, ok in p.items():
            if ok:
                presence_counts[coord] += 1
                date_presence[d][coord] += 1
                symbol_presence[s][coord] += 1

        if all(p.values()):
            presence_counts["all_three"] += 1
            date_presence[d]["all_three"] += 1
            symbol_presence[s]["all_three"] += 1

        blocker = row.get("blocker")
        if blocker:
            for part in str(blocker).split(";"):
                if part:
                    blocker_counts[part] += 1

        for key, target in (
            ("near_dte_error", near_dte_errors),
            ("far_dte_error", far_dte_errors),
            ("call25_delta_error", call25_errors),
            ("put25_delta_error", put25_errors),
        ):
            v = finite(row.get(key))
            if v is not None:
                target.append(v)

    coordinate_summary = {}
    for coord in ("atm", "skew", "term", "all_three"):
        count = presence_counts[coord]
        dates_any = sum(
            1 for d in dates
            if date_presence[d][coord] > 0
        )
        symbols_any = sum(
            1 for s in symbols
            if symbol_presence[s][coord] > 0
        )
        coordinate_summary[coord] = {
            "row_count": count,
            "row_fraction": frac(count, total),
            "dates_with_any": dates_any,
            "date_fraction_with_any": frac(dates_any, len(dates)),
            "symbols_with_any": symbols_any,
            "symbol_fraction_with_any": frac(symbols_any, len(symbols)),
        }

    skew_quality = {}
    for threshold in SKEW_ERROR_THRESHOLDS:
        count = 0
        dates_ok = collections.Counter()
        symbols_ok = collections.Counter()

        for row in rows:
            if finite(row.get("skew_25delta")) is None:
                continue
            c = finite(row.get("call25_delta_error"))
            p = finite(row.get("put25_delta_error"))
            if c is None or p is None:
                continue
            if c <= threshold and p <= threshold:
                count += 1
                dates_ok[str(row.get("quote_date"))] += 1
                symbols_ok[str(row.get("symbol"))] += 1

        key = f"{threshold:.3f}"
        skew_quality[key] = {
            "max_each_wing_delta_error": threshold,
            "row_count": count,
            "row_fraction_all_rows": frac(count, total),
            "fraction_of_raw_skew_rows": frac(
                count,
                coordinate_summary["skew"]["row_count"],
            ),
            "dates_with_any": sum(1 for d in dates if dates_ok[d] > 0),
            "date_fraction_with_any": frac(
                sum(1 for d in dates if dates_ok[d] > 0),
                len(dates),
            ),
            "symbols_with_any": sum(1 for s in symbols if symbols_ok[s] > 0),
        }

    term_quality = {}
    for name, near_max, far_max in TERM_QUALITY_TIERS:
        count = 0
        dates_ok = collections.Counter()
        symbols_ok = collections.Counter()

        for row in rows:
            if finite(row.get("atm_term_slope")) is None:
                continue
            near_err = finite(row.get("near_dte_error"))
            far_err = finite(row.get("far_dte_error"))
            if near_err is None or far_err is None:
                continue
            if near_err <= near_max and far_err <= far_max:
                count += 1
                dates_ok[str(row.get("quote_date"))] += 1
                symbols_ok[str(row.get("symbol"))] += 1

        term_quality[name] = {
            "near_dte_error_max": near_max,
            "far_dte_error_max": far_max,
            "row_count": count,
            "row_fraction_all_rows": frac(count, total),
            "fraction_of_raw_term_rows": frac(
                count,
                coordinate_summary["term"]["row_count"],
            ),
            "dates_with_any": sum(1 for d in dates if dates_ok[d] > 0),
            "date_fraction_with_any": frac(
                sum(1 for d in dates if dates_ok[d] > 0),
                len(dates),
            ),
            "symbols_with_any": sum(1 for s in symbols if symbols_ok[s] > 0),
        }

    atm_quality = {}
    for near_max in ATM_NEAR_DTE_THRESHOLDS:
        count = 0
        dates_ok = collections.Counter()

        for row in rows:
            if finite(row.get("atm_iv_30d")) is None:
                continue
            near_err = finite(row.get("near_dte_error"))
            if near_err is None:
                continue
            if near_err <= near_max:
                count += 1
                dates_ok[str(row.get("quote_date"))] += 1

        atm_quality[str(near_max)] = {
            "near_dte_error_max": near_max,
            "row_count": count,
            "row_fraction_all_rows": frac(count, total),
            "fraction_of_raw_atm_rows": frac(
                count,
                coordinate_summary["atm"]["row_count"],
            ),
            "dates_with_any": sum(1 for d in dates if dates_ok[d] > 0),
        }

    # Decide whether the problem is joint-row gating or genuinely inadequate
    # coordinate coverage. These are diagnostic thresholds, not final model
    # acceptance thresholds.
    skew_raw_fraction = coordinate_summary["skew"]["row_fraction"]
    term_raw_fraction = coordinate_summary["term"]["row_fraction"]

    skew_10 = skew_quality["0.100"]
    term_moderate = term_quality["moderate"]

    blockers = []
    warnings = []

    if coordinate_summary["skew"]["date_fraction_with_any"] < 0.95:
        blockers.append(
            "skew_coordinate_missing_on_too_many_sample_dates:"
            f"{coordinate_summary['skew']['date_fraction_with_any']}"
        )

    if coordinate_summary["term"]["date_fraction_with_any"] < 0.95:
        blockers.append(
            "term_coordinate_missing_on_too_many_sample_dates:"
            f"{coordinate_summary['term']['date_fraction_with_any']}"
        )

    # We do not demand 60% joint rows. Instead look for useful independent
    # samples. 25% of symbol-date rows across all 55 dates is already enough
    # to justify building full panels and then measuring forward-target counts.
    if skew_raw_fraction < 0.25:
        blockers.append(
            f"raw_skew_row_fraction_below_0_25:{skew_raw_fraction}"
        )
    if term_raw_fraction < 0.25:
        blockers.append(
            f"raw_term_row_fraction_below_0_25:{term_raw_fraction}"
        )

    # Quality warnings tell us whether interpolation should replace nearest
    # delta / nearest expiry before training.
    if skew_10["fraction_of_raw_skew_rows"] < 0.50:
        warnings.append(
            "less_than_half_raw_skew_rows_have_both_wings_within_0_10_delta;"
            "test_delta_interpolation_before_training"
        )

    if term_moderate["fraction_of_raw_term_rows"] < 0.50:
        warnings.append(
            "less_than_half_raw_term_rows_meet_near10_far20_dte_quality;"
            "test_maturity_interpolation_before_training"
        )

    ready = not blockers

    if ready:
        decision = "INDEPENDENT_PHYSICAL_SURFACE_COORDINATE_COVERAGE_PROVEN"
        next_gate = (
            "BUILD_FULL_INDEPENDENT_ATM_SKEW_TERM_PANELS_AND_FORWARD_TARGET_COVERAGE"
        )
    else:
        decision = "PHYSICAL_SURFACE_COORDINATE_COVERAGE_REQUIRES_INTERPOLATION"
        next_gate = (
            "TEST_DELTA_AND_MATURITY_INTERPOLATION_ON_EXISTING_CANARY_DATES"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_physical_surface_coordinate_coverage_diagnostic_evidence"
        ),
        "runtime_version": VERSION,
        "input_row_count": total,
        "date_count": len(dates),
        "symbol_count": len(symbols),
        "coordinate_summary": coordinate_summary,
        "atm_quality": atm_quality,
        "skew_quality": skew_quality,
        "term_quality": term_quality,
        "blocker_counts_from_v1218_rows": dict(blocker_counts),
        "raw_error_distributions": {
            "near_dte_error_median": percentile(near_dte_errors, 0.50),
            "near_dte_error_p95": percentile(near_dte_errors, 0.95),
            "far_dte_error_median": percentile(far_dte_errors, 0.50),
            "far_dte_error_p95": percentile(far_dte_errors, 0.95),
            "call25_delta_error_median": percentile(call25_errors, 0.50),
            "call25_delta_error_p95": percentile(call25_errors, 0.95),
            "put25_delta_error_median": percentile(put25_errors, 0.50),
            "put25_delta_error_p95": percentile(put25_errors, 0.95),
        },
        "joint_all_three_row_gate_required": False,
        "new_option_data_read": False,
    }
    evidence_path = (
        out_dir / "physical_surface_coordinate_coverage_diagnostic_evidence_v1219.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_physical_surface_coordinate_coverage_diagnostic_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "input_row_count": total,
        "date_count": len(dates),
        "symbol_count": len(symbols),
        "coordinate_summary": coordinate_summary,
        "skew_quality_at_0_10": skew_10,
        "term_quality_moderate": term_moderate,
        "blocker_counts_from_v1218_rows": dict(blocker_counts),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir / "physical_surface_coordinate_coverage_diagnostic_summary_v1219.json"
    )
    write_json(summary_path, summary)

    print("--- raw coordinate coverage ---")
    for coord in ("atm", "skew", "term", "all_three"):
        rec = coordinate_summary[coord]
        print(
            f"{coord:10s}: rows={rec['row_count']} "
            f"fraction={rec['row_fraction']:.6f} "
            f"dates_any={rec['dates_with_any']}/{len(dates)} "
            f"symbols_any={rec['symbols_with_any']}/{len(symbols)}"
        )
    print()

    print("--- skew quality thresholds ---")
    for key, rec in skew_quality.items():
        print(
            f"max_delta_err={key}: rows={rec['row_count']} "
            f"all_frac={rec['row_fraction_all_rows']:.6f} "
            f"raw_skew_frac={rec['fraction_of_raw_skew_rows']:.6f} "
            f"dates_any={rec['dates_with_any']}/{len(dates)}"
        )
    print()

    print("--- term quality tiers ---")
    for key, rec in term_quality.items():
        print(
            f"{key}: near<={rec['near_dte_error_max']} "
            f"far<={rec['far_dte_error_max']} "
            f"rows={rec['row_count']} "
            f"all_frac={rec['row_fraction_all_rows']:.6f} "
            f"raw_term_frac={rec['fraction_of_raw_term_rows']:.6f} "
            f"dates_any={rec['dates_with_any']}/{len(dates)}"
        )
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"input_row_count:              {total}")
    print(f"date_count:                   {len(dates)}")
    print(f"symbol_count:                 {len(symbols)}")
    print(
        f"atm_raw_fraction:             "
        f"{coordinate_summary['atm']['row_fraction']:.6f}"
    )
    print(
        f"skew_raw_fraction:            "
        f"{coordinate_summary['skew']['row_fraction']:.6f}"
    )
    print(
        f"term_raw_fraction:            "
        f"{coordinate_summary['term']['row_fraction']:.6f}"
    )
    print(
        f"all_three_fraction:           "
        f"{coordinate_summary['all_three']['row_fraction']:.6f}"
    )
    print(
        f"skew_0_10_quality_fraction:   "
        f"{skew_10['fraction_of_raw_skew_rows']:.6f}"
    )
    print(
        f"term_moderate_quality_frac:   "
        f"{term_moderate['fraction_of_raw_term_rows']:.6f}"
    )
    print(f"v1218_blocker_counts:         {dict(blocker_counts)}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
