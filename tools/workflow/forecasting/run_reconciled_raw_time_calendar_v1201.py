
from __future__ import annotations

import argparse
import ast
import collections
import csv
import datetime as dt
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.201"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V1200_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_reader_schema_trace_v1200/"
    "exact_reader_schema_trace_evidence_v1200.json"
)
V1200_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_reader_schema_trace_v1200/"
    "exact_reader_schema_trace_summary_v1200.json"
)
V192_SUMMARY_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_chain_loader_parity_pilot_summary_v1192.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_reconciled_raw_time_calendar_v1201"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

KNOWN_PROVEN_DATES = {
    "2026-07-10",
    "2026-08-27",
}
EXPECTED_RAW_TIME_FIELDS = {"x", "xt"}
MAX_ALLOWED_DATE = dt.date(2026, 8, 27)
MIN_ALLOWED_DATE = dt.date(1990, 1, 1)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(v).strip().lower()).strip("_")


def parse_epoch_numeric(x: float) -> dt.datetime | None:
    if not math.isfinite(x):
        return None

    ax = abs(x)
    try:
        if ax >= 1e17:
            seconds = x / 1e9       # ns
        elif ax >= 1e14:
            seconds = x / 1e6       # us
        elif ax >= 1e11:
            seconds = x / 1e3       # ms
        elif ax >= 1e8:
            seconds = x             # sec
        else:
            return None

        value = dt.datetime.fromtimestamp(
            seconds,
            tz=dt.timezone.utc,
        )
        if MIN_ALLOWED_DATE <= value.date() <= MAX_ALLOWED_DATE:
            return value
    except Exception:
        return None

    return None


def parse_temporal(v: Any) -> dt.datetime | None:
    if v in (None, ""):
        return None

    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return parse_epoch_numeric(float(v))

    s = str(v).strip()
    if not s:
        return None

    # numeric epoch text
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", s):
        try:
            value = parse_epoch_numeric(float(s))
            if value is not None:
                return value
        except Exception:
            pass

    # ISO-like
    candidates = [s]
    if s.endswith("Z"):
        candidates.append(s[:-1] + "+00:00")

    for cand in candidates:
        try:
            value = dt.datetime.fromisoformat(cand)
            if value.tzinfo is None:
                value = value.replace(tzinfo=dt.timezone.utc)
            if MIN_ALLOWED_DATE <= value.date() <= MAX_ALLOWED_DATE:
                return value
        except Exception:
            pass

    # YYYY-MM-DD with optional suffix
    m = re.search(
        r"(?<!\d)(20\d{2})[-/](\d{2})[-/](\d{2})"
        r"(?:[ T](\d{2}):?(\d{2})?:?(\d{2})?)?",
        s,
    )
    if m:
        try:
            value = dt.datetime(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
                int(m.group(4) or 0),
                int(m.group(5) or 0),
                int(m.group(6) or 0),
                tzinfo=dt.timezone.utc,
            )
            if MIN_ALLOWED_DATE <= value.date() <= MAX_ALLOWED_DATE:
                return value
        except Exception:
            pass

    # compact YYYYMMDD[HHMMSS]
    m = re.search(
        r"(?<!\d)(20\d{2})(\d{2})(\d{2})"
        r"(?:(\d{2})(\d{2})(\d{2}))?(?!\d)",
        s,
    )
    if m:
        try:
            value = dt.datetime(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
                int(m.group(4) or 0),
                int(m.group(5) or 0),
                int(m.group(6) or 0),
                tzinfo=dt.timezone.utc,
            )
            if MIN_ALLOWED_DATE <= value.date() <= MAX_ALLOWED_DATE:
                return value
        except Exception:
            pass

    return None


def combine_x_xt(x: Any, xt: Any) -> list[dict[str, Any]]:
    """
    Produce bounded candidate observation timestamps from reconciled raw inputs.

    We do not assume a single interpretation up front. The clean-loader source
    trace has already proven x/xt as the inputs. This function tests only
    physically plausible combinations and records which mode produced dates.

    Modes:
      x_direct
      xt_direct
      x_date_plus_xt_time
      xt_date_plus_x_time
      x_epoch_plus_xt_offset_seconds
      xt_epoch_plus_x_offset_seconds
    """
    out = []

    px = parse_temporal(x)
    pxt = parse_temporal(xt)

    if px is not None:
        out.append({
            "mode": "x_direct",
            "timestamp": px,
        })

    if pxt is not None:
        out.append({
            "mode": "xt_direct",
            "timestamp": pxt,
        })

    sx = str(x).strip() if x is not None else ""
    sxt = str(xt).strip() if xt is not None else ""

    # date + time-of-day composition
    date_x = None
    date_xt = None

    for s, which in [(sx, "x"), (sxt, "xt")]:
        m = re.fullmatch(r"(20\d{2})[-/]?(\d{2})[-/]?(\d{2})", s)
        if m:
            d = dt.date(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
            )
            if which == "x":
                date_x = d
            else:
                date_xt = d

    def parse_tod(s: str) -> dt.time | None:
        if not s:
            return None

        # HH:MM[:SS[.ffffff]]
        try:
            if ":" in s:
                return dt.time.fromisoformat(s)
        except Exception:
            pass

        # HHMMSS or HHMM
        if re.fullmatch(r"\d{6}", s):
            hh, mm, ss = int(s[:2]), int(s[2:4]), int(s[4:6])
            if hh < 24 and mm < 60 and ss < 60:
                return dt.time(hh, mm, ss)

        if re.fullmatch(r"\d{4}", s):
            hh, mm = int(s[:2]), int(s[2:4])
            if hh < 24 and mm < 60:
                return dt.time(hh, mm)

        # seconds from midnight
        if re.fullmatch(r"\d+(?:\.\d+)?", s):
            try:
                seconds = float(s)
                if 0 <= seconds < 86400:
                    whole = int(seconds)
                    micro = int(round((seconds - whole) * 1_000_000))
                    hh = whole // 3600
                    mm = (whole % 3600) // 60
                    ss = whole % 60
                    if micro >= 1_000_000:
                        ss += 1
                        micro -= 1_000_000
                    return dt.time(hh, mm, ss, micro)
            except Exception:
                pass

        return None

    tod_x = parse_tod(sx)
    tod_xt = parse_tod(sxt)

    if date_x is not None and tod_xt is not None:
        out.append({
            "mode": "x_date_plus_xt_time",
            "timestamp": dt.datetime.combine(
                date_x,
                tod_xt,
                tzinfo=dt.timezone.utc,
            ),
        })

    if date_xt is not None and tod_x is not None:
        out.append({
            "mode": "xt_date_plus_x_time",
            "timestamp": dt.datetime.combine(
                date_xt,
                tod_x,
                tzinfo=dt.timezone.utc,
            ),
        })

    # epoch + second-offset composition
    def as_small_seconds(v: Any) -> float | None:
        try:
            z = float(v)
        except Exception:
            return None
        if math.isfinite(z) and 0 <= z < 86400 * 2:
            return z
        return None

    off_x = as_small_seconds(x)
    off_xt = as_small_seconds(xt)

    if px is not None and off_xt is not None:
        value = px + dt.timedelta(seconds=off_xt)
        if MIN_ALLOWED_DATE <= value.date() <= MAX_ALLOWED_DATE:
            out.append({
                "mode": "x_epoch_plus_xt_offset_seconds",
                "timestamp": value,
            })

    if pxt is not None and off_x is not None:
        value = pxt + dt.timedelta(seconds=off_x)
        if MIN_ALLOWED_DATE <= value.date() <= MAX_ALLOWED_DATE:
            out.append({
                "mode": "xt_epoch_plus_x_offset_seconds",
                "timestamp": value,
            })

    # stable unique
    seen = set()
    rows = []
    for rec in out:
        key = (rec["mode"], rec["timestamp"].isoformat())
        if key not in seen:
            seen.add(key)
            rows.append(rec)
    return rows


def read_delimited_x_xt(
    path: Path,
    expected_fields: set[str],
) -> dict[str, Any]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
        newline="",
    ) as f:
        sample = f.read(32768)
        f.seek(0)

        try:
            delimiter = csv.Sniffer().sniff(
                sample,
                delimiters=",\t|;",
            ).delimiter
        except Exception:
            counts = {
                d: sample.count(d)
                for d in [",", "\t", "|", ";"]
            }
            delimiter = max(counts, key=counts.get)

        reader = csv.reader(f, delimiter=delimiter)
        header = next(reader, None)

        if not header:
            return {
                "path": str(path),
                "delimiter": delimiter,
                "header": [],
                "raw_field_indices": {},
                "row_count": 0,
                "candidate_mode_counts": {},
                "candidate_dates_by_mode": {},
                "blocker": "empty_file",
            }

        norm_header = [nk(x) for x in header]

        indices = {}
        for wanted in sorted(expected_fields):
            for idx, norm in enumerate(norm_header):
                if norm == wanted:
                    indices[wanted] = idx
                    break

        # If x/xt are not literal headers, do not invent positional bindings.
        if not indices:
            return {
                "path": str(path),
                "delimiter": delimiter,
                "header": header,
                "normalized_header": norm_header,
                "raw_field_indices": {},
                "row_count": 0,
                "candidate_mode_counts": {},
                "candidate_dates_by_mode": {},
                "blocker": "reconciled_raw_fields_not_literal_in_header",
            }

        mode_counts = collections.Counter()
        mode_dates = collections.defaultdict(set)
        value_examples = {
            "x": [],
            "xt": [],
        }

        row_count = 0
        for row in reader:
            row_count += 1

            x = (
                row[indices["x"]]
                if "x" in indices and indices["x"] < len(row)
                else None
            )
            xt = (
                row[indices["xt"]]
                if "xt" in indices and indices["xt"] < len(row)
                else None
            )

            for key, value in [("x", x), ("xt", xt)]:
                if (
                    value not in (None, "")
                    and len(value_examples[key]) < 10
                ):
                    value_examples[key].append(value)

            for rec in combine_x_xt(x, xt):
                mode = rec["mode"]
                timestamp = rec["timestamp"]
                mode_counts[mode] += 1
                mode_dates[mode].add(timestamp.date().isoformat())

        return {
            "path": str(path),
            "delimiter": delimiter,
            "header": header,
            "normalized_header": norm_header,
            "raw_field_indices": indices,
            "row_count": row_count,
            "candidate_mode_counts": dict(mode_counts),
            "candidate_dates_by_mode": {
                mode: sorted(dates)
                for mode, dates in mode_dates.items()
            },
            "value_examples": value_examples,
            "blocker": None,
        }


def source_target_assignment(
    source_path: Path,
) -> list[dict[str, Any]]:
    source = source_path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source, filename=str(source_path))

    rows = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.Assign, ast.AnnAssign, ast.AugAssign),
        ):
            continue

        try:
            segment = ast.get_source_segment(source, node) or ast.unparse(node)
        except Exception:
            segment = ""

        lower = segment.lower()
        if "timestamp" in lower or "at_time_quote" in lower:
            rows.append({
                "line": getattr(node, "lineno", None),
                "source": segment,
            })

    return rows


def choose_mode(
    file_records: list[dict[str, Any]],
) -> tuple[str | None, dict[str, Any]]:
    mode_file_coverage = collections.Counter()
    mode_row_counts = collections.Counter()
    mode_dates = collections.defaultdict(set)

    for rec in file_records:
        for mode, count in (rec.get("candidate_mode_counts") or {}).items():
            if count > 0:
                mode_file_coverage[mode] += 1
                mode_row_counts[mode] += count

        for mode, dates in (rec.get("candidate_dates_by_mode") or {}).items():
            mode_dates[mode].update(dates)

    ranking = []
    for mode in sorted(
        set(mode_file_coverage)
        | set(mode_row_counts)
        | set(mode_dates)
    ):
        dates = mode_dates[mode]
        known_hits = len(KNOWN_PROVEN_DATES & dates)

        score = 0
        reasons = []

        if known_hits == len(KNOWN_PROVEN_DATES):
            score += 100
            reasons.append("contains_both_proven_loader_dates")
        elif known_hits:
            score += 20 * known_hits
            reasons.append(
                f"contains_{known_hits}_proven_loader_dates"
            )

        if len(dates) >= 100:
            score += 30
            reasons.append("calendar_sized_date_set")

        if mode_file_coverage[mode] >= 10:
            score += 10
            reasons.append("multi_file_coverage")

        # Direct decoding is preferred over speculative composition when both
        # satisfy the same physical evidence.
        if mode in {"x_direct", "xt_direct"}:
            score += 5
            reasons.append("direct_raw_field_decode")

        ranking.append({
            "mode": mode,
            "score": score,
            "file_coverage": mode_file_coverage[mode],
            "row_count": mode_row_counts[mode],
            "date_count": len(dates),
            "first_date": min(dates) if dates else None,
            "last_date": max(dates) if dates else None,
            "known_proven_date_hits": sorted(
                KNOWN_PROVEN_DATES & dates
            ),
            "reasons": reasons,
        })

    ranking.sort(
        key=lambda x: (
            -x["score"],
            -x["date_count"],
            -x["file_coverage"],
            x["mode"],
        )
    )

    if not ranking:
        return None, {
            "ranking": [],
            "reason": "no_candidate_temporal_mode",
        }

    winner = ranking[0]

    # Authorization threshold: both known proven dates + real calendar.
    if (
        len(winner["known_proven_date_hits"])
        != len(KNOWN_PROVEN_DATES)
        or winner["date_count"] < 100
    ):
        return None, {
            "ranking": ranking,
            "reason": (
                "no_mode_reproduces_both_proven_loader_dates_"
                "and_calendar_sized_date_set"
            ),
        }

    # Avoid silent ambiguity when another mode has identical evidence/score.
    tied = [
        x for x in ranking
        if x["score"] == winner["score"]
        and x["date_count"] == winner["date_count"]
        and x["file_coverage"] == winner["file_coverage"]
    ]

    return winner["mode"], {
        "ranking": ranking,
        "winner": winner,
        "tied_modes": [x["mode"] for x in tied],
        "ambiguous_tie": len(tied) > 1,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v1200_evidence": repo / V1200_EVIDENCE_REL,
        "v1200_summary": repo / V1200_SUMMARY_REL,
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
        raise RuntimeError("v1.0.192 standalone loader parity is not proven")

    s1200 = read_json(required["v1200_summary"])
    if (
        s1200.get("decision")
        != "EXACT_LOADER_READER_SCHEMA_AND_TIME_DERIVATION_TRACED"
    ):
        raise RuntimeError("v1.0.200 reader/schema trace is not proven")

    raw_candidates = {
        nk(x.get("normalized_name"))
        for x in (
            s1200.get("positive_raw_time_column_candidates") or []
        )
        if isinstance(x, dict)
    }

    if raw_candidates != EXPECTED_RAW_TIME_FIELDS:
        raise RuntimeError(
            f"v1.0.200 raw time fields changed: "
            f"{sorted(raw_candidates)} != {sorted(EXPECTED_RAW_TIME_FIELDS)}"
        )

    ev1200 = read_json(required["v1200_evidence"])
    candidate_files = [
        Path(p)
        for p in (ev1200.get("candidate_files") or [])
    ]

    if len(candidate_files) != 54:
        raise RuntimeError(
            f"v1.0.200 candidate file set changed: {len(candidate_files)} != 54"
        )

    for p in candidate_files:
        if not p.is_file():
            raise RuntimeError(f"missing loader-selected file: {p}")

    source_assignments = source_target_assignment(
        required["source"]
    )

    print("--- reconciled raw-time calendar v1.0.201 ---")
    print("loader partition file set:    PROVEN v1.0.199/v1.0.200")
    print("reader/schema derivation:     PROVEN v1.0.200")
    print(f"loader-selected files:        {len(candidate_files)}")
    print(f"reconciled raw fields:        {sorted(raw_candidates)}")
    print(f"known proof dates:            {sorted(KNOWN_PROVEN_DATES)}")
    print("full authority walk:          NO")
    print("unrelated columns loaded:     NO")
    print("expiration as calendar:       FORBIDDEN")
    print()

    print("--- clean source time assignments ---")
    for rec in source_assignments:
        print(f"line {rec['line']}: {rec['source']}")
    print()

    file_records = []
    print("--- scan only reconciled x/xt fields in 54 loader files ---")
    for i, path in enumerate(candidate_files, 1):
        rec = read_delimited_x_xt(
            path,
            raw_candidates,
        )
        file_records.append(rec)

        if i % 10 == 0 or i == len(candidate_files):
            modes = sorted(
                (rec.get("candidate_mode_counts") or {}).keys()
            )
            print(
                f"{i}/{len(candidate_files)} "
                f"latest_fields={rec.get('raw_field_indices')} "
                f"latest_modes={modes}"
            )

    selected_mode, mode_evidence = choose_mode(file_records)

    print()
    print("--- temporal mode ranking ---")
    for rec in mode_evidence.get("ranking", []):
        print(
            f"{rec['mode']}: score={rec['score']} "
            f"files={rec['file_coverage']} "
            f"dates={rec['date_count']} "
            f"range={rec['first_date']}..{rec['last_date']} "
            f"proof_hits={rec['known_proven_date_hits']}"
        )
    print()

    blockers = []
    warnings = []

    literal_files = [
        rec
        for rec in file_records
        if rec.get("raw_field_indices")
    ]
    header_blocked_files = [
        rec
        for rec in file_records
        if rec.get("blocker")
        == "reconciled_raw_fields_not_literal_in_header"
    ]

    if not literal_files:
        blockers.append(
            "x_xt_are_not_literal_raw_headers_in_any_loader_selected_file"
        )

    if selected_mode is None:
        blockers.append(
            "no_reconciled_x_xt_time_mode_recovers_proven_calendar"
        )

    if (
        selected_mode is not None
        and mode_evidence.get("ambiguous_tie")
    ):
        warnings.append(
            "multiple_time_modes_have_identical_coverage;"
            "selected_highest_ranked_mode_by_stable_order"
        )

    dates = set()
    selected_file_count = 0
    selected_row_count = 0

    if selected_mode is not None:
        for rec in file_records:
            mode_dates = (
                rec.get("candidate_dates_by_mode") or {}
            ).get(selected_mode, [])
            if mode_dates:
                selected_file_count += 1
                dates.update(mode_dates)
                selected_row_count += (
                    rec.get("candidate_mode_counts") or {}
                ).get(selected_mode, 0)

    dates = sorted(dates)

    missing_proof_dates = sorted(
        KNOWN_PROVEN_DATES - set(dates)
    )

    if selected_mode is not None and missing_proof_dates:
        blockers.append(
            "calendar_missing_proven_loader_dates:"
            + ",".join(missing_proof_dates)
        )

    if selected_mode is not None and len(dates) < 100:
        blockers.append(
            f"reconciled_calendar_has_fewer_than_100_dates:{len(dates)}"
        )

    ready = not blockers

    if ready:
        decision = "RECONCILED_RAW_TIME_OBSERVATION_CALENDAR_PROVEN"
        next_gate = "BUILD_DATE_RANGE_PANEL_USING_PROVEN_LOADER_CALENDAR"
    else:
        decision = "RECONCILED_RAW_TIME_OBSERVATION_CALENDAR_BLOCKED"
        next_gate = (
            "TRACE_EXACT_X_XT_READER_POSITIONAL_BINDING"
            if not literal_files
            else "RECONCILE_ONLY_X_XT_TEMPORAL_TRANSFORMATION"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    calendar_path = out_dir / "reconciled_loader_observation_calendar_v1201.json"
    write_json(calendar_path, {
        "runtime_version": VERSION,
        "calendar_source": (
            "v1.0.200 reconciled raw fields x/xt from "
            "v1.0.199 loader-selected 54-file partition set"
        ),
        "selected_temporal_mode": selected_mode,
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "known_proven_dates_required": sorted(KNOWN_PROVEN_DATES),
        "known_proven_dates_present": sorted(
            KNOWN_PROVEN_DATES & set(dates)
        ),
        "dates": dates,
    })

    evidence = {
        "artifact_type": "signalforge_reconciled_raw_time_calendar_evidence",
        "runtime_version": VERSION,
        "candidate_file_count": len(candidate_files),
        "candidate_files": [str(p) for p in candidate_files],
        "reconciled_raw_fields": sorted(raw_candidates),
        "source_time_assignments": source_assignments,
        "file_records": file_records,
        "literal_raw_field_file_count": len(literal_files),
        "header_blocked_file_count": len(header_blocked_files),
        "mode_evidence": mode_evidence,
        "selected_temporal_mode": selected_mode,
        "selected_mode_file_count": selected_file_count,
        "selected_mode_row_count": selected_row_count,
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "known_proven_dates": sorted(KNOWN_PROVEN_DATES),
        "missing_proven_dates": missing_proof_dates,
        "calendar": str(calendar_path),
        "full_authority_walk_used": False,
        "unrelated_column_scan_used": False,
        "expiration_calendar_used": False,
    }
    evidence_path = out_dir / "reconciled_raw_time_calendar_evidence_v1201.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_reconciled_raw_time_calendar_contract",
        "runtime_version": VERSION,
        "partition_authority": "v1.0.199 exact loader-selected 54-file set",
        "reader_schema_authority": "v1.0.200",
        "raw_time_fields": sorted(raw_candidates),
        "known_proven_loader_dates_must_be_present": sorted(
            KNOWN_PROVEN_DATES
        ),
        "minimum_calendar_dates": 100,
        "calendar_alias_guessing_allowed": False,
        "broad_authority_walk_allowed": False,
        "expiration_as_observation_date_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "reconciled_raw_time_calendar_contract_v1201.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_reconciled_raw_time_calendar_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "candidate_file_count": len(candidate_files),
        "literal_raw_field_file_count": len(literal_files),
        "header_blocked_file_count": len(header_blocked_files),
        "selected_temporal_mode": selected_mode,
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "known_proven_dates_present": sorted(
            KNOWN_PROVEN_DATES & set(dates)
        ),
        "missing_proven_dates": missing_proof_dates,
        "mode_ranking": mode_evidence.get("ranking", []),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "calendar": str(calendar_path),
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "reconciled_raw_time_calendar_summary_v1201.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"candidate_files:              {len(candidate_files)}")
    print(f"literal_raw_field_files:      {len(literal_files)}")
    print(f"header_blocked_files:         {len(header_blocked_files)}")
    print(f"selected_temporal_mode:       {selected_mode}")
    print(f"date_count:                   {len(dates)}")
    print(f"first_date:                   {summary['first_date']}")
    print(f"last_date:                    {summary['last_date']}")
    print(
        "known_proven_dates_present:  "
        + str(summary["known_proven_dates_present"])
    )
    print(
        "missing_proven_dates:        "
        + str(missing_proof_dates)
    )
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"calendar:                     {calendar_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
