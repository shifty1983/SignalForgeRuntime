
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import io
import json
import math
import os
import re
import shutil
import struct
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.197"
MAX_DATE = dt.date(2026, 8, 27)

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
V196_EVIDENCE_REL = Path(
    "artifacts/current_run/04_clean_loader_day_binding_trace_v1196/"
    "clean_loader_day_binding_trace_evidence_v1196.json"
)
V196_SUMMARY_REL = Path(
    "artifacts/current_run/04_clean_loader_day_binding_trace_v1196/"
    "clean_loader_day_binding_trace_summary_v1196.json"
)
V192_SUMMARY_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_chain_loader_parity_pilot_summary_v1192.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_exact_loader_calendar_derivation_v1197"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

# These are not guessed aliases. v1.0.196 must physically prove them beside DAY
# use before this runner will accept them.
EXPECTED_PROVEN_TEMPORAL_KEYS = {"timestamp", "at_time_quote"}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(v).strip().lower()).strip("_")


def parse_temporal_value(v: Any) -> dt.date | None:
    if v is None:
        return None

    # Numeric epochs. Support seconds/ms/us/ns without guessing calendar fields;
    # the field itself must already be proven by v1.0.196.
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        x = float(v)
        if not math.isfinite(x):
            return None

        ax = abs(x)
        try:
            if ax >= 1e17:      # ns
                ts = x / 1e9
            elif ax >= 1e14:    # us
                ts = x / 1e6
            elif ax >= 1e11:    # ms
                ts = x / 1e3
            elif ax >= 1e8:     # sec
                ts = x
            else:
                return None

            d = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).date()
            if dt.date(1990, 1, 1) <= d <= MAX_DATE:
                return d
        except Exception:
            return None

    s = str(v).strip()
    if not s:
        return None

    # Pure numeric strings may be epochs.
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", s):
        try:
            return parse_temporal_value(float(s))
        except Exception:
            pass

    # ISO-like strings.
    candidates = [s]
    if s.endswith("Z"):
        candidates.append(s[:-1] + "+00:00")

    for cand in candidates:
        try:
            parsed = dt.datetime.fromisoformat(cand)
            d = parsed.date()
            if dt.date(1990, 1, 1) <= d <= MAX_DATE:
                return d
        except Exception:
            pass

    # Extract YYYY-MM-DD or YYYYMMDD from a larger physical timestamp.
    m = re.search(r"(?<!\d)(20\d{2})[-/](\d{2})[-/](\d{2})(?!\d)", s)
    if m:
        try:
            d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if dt.date(1990, 1, 1) <= d <= MAX_DATE:
                return d
        except Exception:
            pass

    m = re.search(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", s)
    if m:
        try:
            d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if dt.date(1990, 1, 1) <= d <= MAX_DATE:
                return d
        except Exception:
            pass

    return None


def nested_values_for_keys(obj: Any, keys: set[str]) -> Iterable[tuple[str, Any]]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            normalized = nk(k)
            if normalized in keys:
                yield normalized, v
            if isinstance(v, (dict, list, tuple)):
                yield from nested_values_for_keys(v, keys)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            yield from nested_values_for_keys(item, keys)


def magic(path: Path, n: int = 8) -> bytes:
    try:
        with path.open("rb") as f:
            return f.read(n)
    except Exception:
        return b""


def suffix_chain(path: Path) -> str:
    return "".join(path.suffixes).lower()


def detect_format(path: Path) -> str:
    m = magic(path, 8)
    suffixes = suffix_chain(path)

    if m.startswith(b"PAR1") or ".parquet" in suffixes or ".pq" in suffixes:
        return "parquet"

    if m.startswith(b"\x1f\x8b") or suffixes.endswith(".gz"):
        return "gzip"

    if suffixes.endswith(".jsonl") or suffixes.endswith(".ndjson"):
        return "jsonl"

    if suffixes.endswith(".json"):
        return "json"

    if suffixes.endswith(".csv") or suffixes.endswith(".tsv") or suffixes.endswith(".txt"):
        return "delimited"

    # Unknown extension: inspect a small textual prefix.
    try:
        with path.open("rb") as f:
            raw = f.read(4096)
        text = raw.decode("utf-8-sig", errors="ignore").lstrip()
        if text.startswith("{") or text.startswith("["):
            return "json_like"
        if "," in text or "\t" in text or "|" in text:
            return "delimited_like"
    except Exception:
        pass

    return "unknown"


def temporal_key_columns(names: Iterable[str], proven_keys: set[str]) -> list[str]:
    return [
        name for name in names
        if nk(name) in proven_keys
    ]


def collect_dates_from_pylist(
    values: Iterable[Any],
    proven_keys: set[str],
) -> tuple[set[str], Counter]:
    dates = set()
    hits = Counter()

    for value in values:
        for key, temporal_value in nested_values_for_keys(value, proven_keys):
            d = parse_temporal_value(temporal_value)
            if d is not None:
                dates.add(d.isoformat())
                hits[key] += 1

    return dates, hits


def scan_parquet(
    path: Path,
    proven_keys: set[str],
) -> dict[str, Any]:
    try:
        import pyarrow.parquet as pq
    except Exception as exc:
        return {
            "format": "parquet",
            "error": f"pyarrow unavailable: {exc}",
            "dates": [],
            "key_hits": {},
        }

    try:
        pf = pq.ParquetFile(path)
        schema = pf.schema_arrow
    except Exception as exc:
        return {
            "format": "parquet",
            "error": f"ParquetFile failed: {exc}",
            "dates": [],
            "key_hits": {},
        }

    top_level = list(schema.names)
    direct_cols = temporal_key_columns(top_level, proven_keys)

    dates = set()
    hits = Counter()

    # Exact top-level proven fields.
    for col in direct_cols:
        try:
            arr = pf.read(columns=[col]).column(0).to_pylist()
        except Exception:
            continue
        for v in arr:
            d = parse_temporal_value(v)
            if d is not None:
                dates.add(d.isoformat())
                hits[nk(col)] += 1

    # If v1.0.195 missed the fields because they are nested structs, inspect
    # only top-level struct/list columns whose schema text contains the proven
    # field names.
    schema_text = str(schema).lower()
    nested_candidate_roots = []
    if any(key in schema_text for key in proven_keys):
        for field in schema:
            ftext = str(field).lower()
            if any(key in ftext for key in proven_keys):
                nested_candidate_roots.append(field.name)

    for root in nested_candidate_roots:
        if root in direct_cols:
            continue
        try:
            values = pf.read(columns=[root]).column(0).to_pylist()
        except Exception:
            continue
        more_dates, more_hits = collect_dates_from_pylist(values, proven_keys)
        dates.update(more_dates)
        hits.update(more_hits)

    return {
        "format": "parquet",
        "top_level_columns": top_level,
        "direct_temporal_columns": direct_cols,
        "nested_candidate_roots": nested_candidate_roots,
        "dates": sorted(dates),
        "key_hits": dict(hits),
    }


def decode_text_stream(raw: io.BufferedReader | gzip.GzipFile) -> io.TextIOWrapper:
    return io.TextIOWrapper(raw, encoding="utf-8-sig", errors="ignore", newline="")


def sniff_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t|;")
        return dialect.delimiter
    except Exception:
        counts = {d: sample.count(d) for d in [",", "\t", "|", ";"]}
        return max(counts, key=counts.get) if counts else ","


def scan_delimited_stream(
    text_stream: io.TextIOBase,
    proven_keys: set[str],
) -> dict[str, Any]:
    # Buffer a sample for delimiter sniffing without relying on extension.
    sample = text_stream.read(8192)
    text_stream.seek(0)
    delimiter = sniff_delimiter(sample)

    reader = csv.DictReader(text_stream, delimiter=delimiter)
    if not reader.fieldnames:
        return {
            "format": "delimited",
            "delimiter": delimiter,
            "columns": [],
            "temporal_columns": [],
            "dates": [],
            "key_hits": {},
        }

    temporal_cols = temporal_key_columns(reader.fieldnames, proven_keys)
    dates = set()
    hits = Counter()

    for row in reader:
        for col in temporal_cols:
            d = parse_temporal_value(row.get(col))
            if d is not None:
                dates.add(d.isoformat())
                hits[nk(col)] += 1

    return {
        "format": "delimited",
        "delimiter": delimiter,
        "columns": list(reader.fieldnames),
        "temporal_columns": temporal_cols,
        "dates": sorted(dates),
        "key_hits": dict(hits),
    }


def scan_json_objects(
    objects: Iterable[Any],
    proven_keys: set[str],
) -> dict[str, Any]:
    dates = set()
    hits = Counter()
    object_count = 0

    for obj in objects:
        object_count += 1
        more_dates, more_hits = collect_dates_from_pylist([obj], proven_keys)
        dates.update(more_dates)
        hits.update(more_hits)

    return {
        "format": "json",
        "object_count": object_count,
        "dates": sorted(dates),
        "key_hits": dict(hits),
    }


def scan_plain_text_path(
    path: Path,
    proven_keys: set[str],
) -> dict[str, Any]:
    fmt = detect_format(path)

    if fmt == "parquet":
        return scan_parquet(path, proven_keys)

    if fmt in {"delimited", "delimited_like"}:
        try:
            with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
                return scan_delimited_stream(f, proven_keys)
        except Exception as exc:
            return {"format": fmt, "error": str(exc), "dates": [], "key_hits": {}}

    if fmt in {"json", "json_like"}:
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
            if isinstance(payload, list):
                objs = payload
            else:
                objs = [payload]
            return scan_json_objects(objs, proven_keys)
        except Exception as exc:
            return {"format": fmt, "error": str(exc), "dates": [], "key_hits": {}}

    if fmt == "jsonl":
        def objects():
            with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        yield json.loads(line)
                    except Exception:
                        continue
        return scan_json_objects(objects(), proven_keys)

    return {"format": fmt, "dates": [], "key_hits": {}}


def scan_gzip(
    path: Path,
    proven_keys: set[str],
) -> dict[str, Any]:
    try:
        with gzip.open(path, "rb") as gz:
            prefix = gz.read(8192)
    except Exception as exc:
        return {
            "format": "gzip",
            "error": str(exc),
            "dates": [],
            "key_hits": {},
        }

    text = prefix.decode("utf-8-sig", errors="ignore").lstrip()

    # JSON / JSONL inside gzip.
    if text.startswith("{") or text.startswith("["):
        # Prefer streaming JSONL when multiple lines each begin with an object.
        try:
            with gzip.open(path, "rt", encoding="utf-8-sig", errors="ignore") as f:
                first_nonempty = None
                lines = []
                for _ in range(5):
                    line = f.readline()
                    if not line:
                        break
                    if line.strip():
                        lines.append(line)
                        if first_nonempty is None:
                            first_nonempty = line.strip()

            if len(lines) >= 2 and all(line.lstrip().startswith("{") for line in lines):
                def objs():
                    with gzip.open(path, "rt", encoding="utf-8-sig", errors="ignore") as f:
                        for line in f:
                            if not line.strip():
                                continue
                            try:
                                yield json.loads(line)
                            except Exception:
                                continue
                rec = scan_json_objects(objs(), proven_keys)
                rec["format"] = "gzip_jsonl"
                return rec
        except Exception:
            pass

        try:
            with gzip.open(path, "rt", encoding="utf-8-sig", errors="ignore") as f:
                payload = json.load(f)
            rec = scan_json_objects(payload if isinstance(payload, list) else [payload], proven_keys)
            rec["format"] = "gzip_json"
            return rec
        except Exception:
            pass

    # Otherwise treat compressed payload as delimited text.
    try:
        with gzip.open(path, "rb") as raw:
            text_stream = decode_text_stream(raw)
            rec = scan_delimited_stream(text_stream, proven_keys)
            rec["format"] = "gzip_delimited"
            return rec
    except Exception as exc:
        return {
            "format": "gzip_unknown",
            "error": str(exc),
            "dates": [],
            "key_hits": {},
        }


def scan_file(
    path: Path,
    proven_keys: set[str],
) -> dict[str, Any]:
    fmt = detect_format(path)
    if fmt == "gzip":
        rec = scan_gzip(path, proven_keys)
    else:
        rec = scan_plain_text_path(path, proven_keys)

    rec.update({
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "suffix_chain": suffix_chain(path),
        "detected_format": fmt,
    })
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "authority": repo / AUTHORITY_REL,
        "v196_evidence": repo / V196_EVIDENCE_REL,
        "v196_summary": repo / V196_SUMMARY_REL,
        "v192_summary": repo / V192_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if label == "authority":
            if not path.is_dir():
                raise RuntimeError(f"missing {label}: {path}")
        elif not path.is_file():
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
        raise RuntimeError("v1.0.192 historical loader parity is not proven")

    v196_summary = read_json(required["v196_summary"])
    if v196_summary.get("decision") != "CLEAN_LOADER_DAY_BINDING_TRACED":
        raise RuntimeError("v1.0.196 DAY binding is not proven")

    proven_keys = {
        nk(x)
        for x in (v196_summary.get("candidate_date_keys") or [])
    }

    if not proven_keys:
        raise RuntimeError("v1.0.196 produced no candidate physical temporal keys")

    if not proven_keys.issubset(EXPECTED_PROVEN_TEMPORAL_KEYS):
        raise RuntimeError(
            f"unexpected v1.0.196 temporal keys {sorted(proven_keys)}; "
            f"expected subset of {sorted(EXPECTED_PROVEN_TEMPORAL_KEYS)}"
        )

    v196_evidence = read_json(required["v196_evidence"])
    day_refs = v196_evidence.get("DAY_references") or []
    day_calls = v196_evidence.get("DAY_consuming_calls") or []

    if len(day_refs) != 7 or len(day_calls) != 5:
        raise RuntimeError(
            f"v1.0.196 binding counts changed: refs={len(day_refs)} calls={len(day_calls)}"
        )

    all_files = sorted(
        p for p in required["authority"].rglob("*")
        if p.is_file()
    )

    if not all_files:
        raise RuntimeError("normalized option authority contains no files")

    print("--- exact loader calendar derivation v1.0.197 ---")
    print("clean loader DAY binding:     PROVEN v1.0.196")
    print(f"proven temporal keys:         {sorted(proven_keys)}")
    print(f"DAY references:               {len(day_refs)}")
    print(f"DAY consuming calls:          {len(day_calls)}")
    print("calendar field guessing:      NO")
    print("expiration fields allowed:    NO")
    print(f"authority physical files:     {len(all_files)}")
    print("file-extension restriction:   NONE")
    print()

    format_counts = Counter()
    suffix_counts = Counter()
    key_hits_total = Counter()
    union_dates = set()
    scans = []

    print("--- scan physical authority using proven DAY-adjacent keys ---")
    for i, path in enumerate(all_files, 1):
        rec = scan_file(path, proven_keys)
        scans.append(rec)
        format_counts[rec.get("format", rec.get("detected_format", "unknown"))] += 1
        suffix_counts[rec.get("suffix_chain") or "<none>"] += 1
        key_hits_total.update(rec.get("key_hits") or {})
        union_dates.update(rec.get("dates") or [])

        if rec.get("dates"):
            print(
                f"{i}/{len(all_files)} dates={len(rec['dates'])} "
                f"format={rec.get('format')} "
                f"file={path.name}"
            )
        elif i % 100 == 0 or i == len(all_files):
            print(
                f"{i}/{len(all_files)} files scanned; "
                f"calendar_dates={len(union_dates)}"
            )

    dates = sorted(
        d for d in union_dates
        if parse_temporal_value(d) is not None
    )

    blockers = []
    warnings = []

    if not dates:
        blockers.append("exact_loader_temporal_keys_produced_zero_observation_dates")

    if len(dates) < 100:
        blockers.append(
            f"exact_loader_calendar_has_fewer_than_100_dates:{len(dates)}"
        )

    if "timestamp" in proven_keys and key_hits_total.get("timestamp", 0) == 0:
        blockers.append("proven_timestamp_key_not_physically_recovered")

    # at_time_quote may be a time-of-day companion rather than date-bearing; it
    # is not required to produce calendar dates.
    date_counts_by_year = Counter(d[:4] for d in dates)
    date_counts_by_month = Counter(d[:7] for d in dates)

    ready = not blockers

    if ready:
        decision = "EXACT_LOADER_OBSERVATION_CALENDAR_PROVEN"
        next_gate = "BUILD_DATE_RANGE_PANEL_USING_PROVEN_LOADER_CALENDAR"
    else:
        decision = "EXACT_LOADER_OBSERVATION_CALENDAR_BLOCKED"
        next_gate = "TRACE_EXACT_PHYSICAL_READER_FORMAT_FOR_PROVEN_TIMESTAMP_KEY"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    calendar_path = out_dir / "exact_loader_observation_calendar_v1197.json"
    write_json(calendar_path, {
        "runtime_version": VERSION,
        "calendar_source": "proven clean-loader DAY-adjacent physical temporal keys",
        "proven_temporal_keys": sorted(proven_keys),
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "dates": dates,
    })

    evidence = {
        "artifact_type": "signalforge_exact_loader_calendar_derivation_evidence",
        "runtime_version": VERSION,
        "authority_root": str(required["authority"]),
        "authority_file_count": len(all_files),
        "proven_temporal_keys": sorted(proven_keys),
        "v196_DAY_reference_count": len(day_refs),
        "v196_DAY_call_count": len(day_calls),
        "v196_DAY_references": day_refs,
        "v196_DAY_consuming_calls": day_calls,
        "format_counts": dict(format_counts),
        "suffix_counts": dict(suffix_counts),
        "physical_key_hits": dict(key_hits_total),
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "date_counts_by_year": dict(date_counts_by_year),
        "date_counts_by_month": dict(date_counts_by_month),
        "file_scans": scans,
        "calendar_path": str(calendar_path),
        "calendar_field_guessing_used": False,
        "expiration_field_used": False,
    }
    evidence_path = out_dir / "exact_loader_calendar_derivation_evidence_v1197.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_exact_loader_calendar_derivation_contract",
        "runtime_version": VERSION,
        "loader_authority": "v1.0.192",
        "DAY_binding_authority": "v1.0.196",
        "calendar_must_come_from_v196_proven_temporal_keys": True,
        "calendar_alias_guessing_allowed": False,
        "expiration_or_expiry_calendar_allowed": False,
        "file_extension_restriction_allowed": False,
        "accepted_source_mutation_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "exact_loader_calendar_derivation_contract_v1197.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_exact_loader_calendar_derivation_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "proven_temporal_keys": sorted(proven_keys),
        "authority_file_count": len(all_files),
        "format_counts": dict(format_counts),
        "physical_key_hits": dict(key_hits_total),
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "calendar": str(calendar_path),
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "exact_loader_calendar_derivation_summary_v1197.json"
    write_json(summary_path, summary)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"proven_temporal_keys:         {sorted(proven_keys)}")
    print(f"authority_file_count:         {len(all_files)}")
    print(f"format_counts:                {dict(format_counts)}")
    print(f"physical_key_hits:            {dict(key_hits_total)}")
    print(f"date_count:                   {len(dates)}")
    print(f"first_date:                   {summary['first_date']}")
    print(f"last_date:                    {summary['last_date']}")
    print(f"warning_count:                {len(warnings)}")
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
