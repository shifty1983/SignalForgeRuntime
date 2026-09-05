
from __future__ import annotations

import argparse
import builtins
import collections
import csv
import datetime as dt
import gzip
import importlib
import io
import json
import math
import os
import re
import shutil
import sys
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.199"
MAX_DATE = dt.date(2026, 8, 27)

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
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
    "artifacts/current_run/04_exact_partition_calendar_enumerator_v1199"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

PROBE_DATES = [
    "2026-08-27",
    "2026-07-10",
    "2026-04-15",
    "2026-01-15",
    "2025-10-15",
    "2025-07-15",
    "2025-04-15",
    "2025-01-15",
]

MAX_ENUMERATED_FILES = 5000
PROVEN_TEMPORAL_KEYS = {"timestamp", "at_time_quote"}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                yield obj


def nk(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(v).strip().lower()).strip("_")


def row_symbol(row: dict[str, Any]) -> str | None:
    for key, value in row.items():
        if nk(key) in {"symbol", "ticker", "underlying"} and value not in (None, ""):
            return str(value).upper().strip()
    return None


def current_symbols(path: Path) -> list[str]:
    symbols = set()
    rows = 0
    for row in iter_jsonl(path):
        rows += 1
        sym = row_symbol(row)
        if sym:
            symbols.add(sym)
    if rows != 168416:
        raise RuntimeError(f"accepted current chain row count changed: {rows}")
    if len(symbols) != 193:
        raise RuntimeError(f"accepted current chain symbol count changed: {len(symbols)}")
    return sorted(symbols)


def choose_anchor_symbols(symbols: list[str]) -> list[str]:
    preferred = ["SPY", "QQQ", "AAPL"]
    selected = [s for s in preferred if s in symbols]
    for s in symbols:
        if len(selected) >= 3:
            break
        if s not in selected:
            selected.append(s)
    return selected[:3]


def parse_temporal_value(v: Any) -> dt.date | None:
    if v is None:
        return None

    if isinstance(v, (int, float)) and not isinstance(v, bool):
        x = float(v)
        if not math.isfinite(x):
            return None
        ax = abs(x)
        try:
            if ax >= 1e17:
                ts = x / 1e9
            elif ax >= 1e14:
                ts = x / 1e6
            elif ax >= 1e11:
                ts = x / 1e3
            elif ax >= 1e8:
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

    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", s):
        try:
            d = parse_temporal_value(float(s))
            if d:
                return d
        except Exception:
            pass

    try:
        cand = s[:-1] + "+00:00" if s.endswith("Z") else s
        d = dt.datetime.fromisoformat(cand).date()
        if dt.date(1990, 1, 1) <= d <= MAX_DATE:
            return d
    except Exception:
        pass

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
            k2 = nk(k)
            if k2 in keys:
                yield k2, v
            if isinstance(v, (dict, list, tuple)):
                yield from nested_values_for_keys(v, keys)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            yield from nested_values_for_keys(item, keys)


class PathTrace:
    def __init__(self, authority_root: Path):
        self.authority_root = authority_root.resolve()
        self.current_probe = None
        self.records = []

    def record(self, kind: str, value: Any):
        try:
            if isinstance(value, os.PathLike):
                value = os.fspath(value)
            if not isinstance(value, str):
                return
            p = Path(value)
            if not p.is_absolute():
                return
            try:
                resolved = p.resolve()
            except Exception:
                resolved = p

            # Keep only paths under the normalized option authority.
            try:
                resolved.relative_to(self.authority_root)
            except Exception:
                return

            # IMPORTANT: trace_paths() monkey-patches Path.exists() and
            # Path.is_file(). Calling those methods from inside the recorder
            # recursively re-enters the recorder. Use os.path directly here.
            resolved_text = os.fspath(resolved)
            self.records.append({
                "probe": self.current_probe,
                "kind": kind,
                "path": str(resolved),
                "exists": os.path.exists(resolved_text),
                "is_file": os.path.isfile(resolved_text),
            })
        except Exception:
            pass


@contextmanager
def trace_paths(trace: PathTrace):
    orig_open = builtins.open
    orig_path_open = Path.open
    orig_exists = Path.exists
    orig_is_file = Path.is_file

    def wrapped_open(file, *args, **kwargs):
        trace.record("builtins.open", file)
        return orig_open(file, *args, **kwargs)

    def wrapped_path_open(self, *args, **kwargs):
        trace.record("Path.open", self)
        return orig_path_open(self, *args, **kwargs)

    def wrapped_exists(self):
        trace.record("Path.exists", self)
        return orig_exists(self)

    def wrapped_is_file(self):
        trace.record("Path.is_file", self)
        return orig_is_file(self)

    builtins.open = wrapped_open
    Path.open = wrapped_path_open
    Path.exists = wrapped_exists
    Path.is_file = wrapped_is_file

    patched = []

    def patch_attr(module_name: str, attr: str, kind: str):
        try:
            module = importlib.import_module(module_name)
        except Exception:
            return
        if not hasattr(module, attr):
            return
        original = getattr(module, attr)

        def wrapper(path, *args, **kwargs):
            trace.record(kind, path)
            return original(path, *args, **kwargs)

        setattr(module, attr, wrapper)
        patched.append((module, attr, original))

    # Common readers used by normalized data loaders.
    for mod, attr, kind in [
        ("pandas", "read_parquet", "pandas.read_parquet"),
        ("pandas", "read_csv", "pandas.read_csv"),
        ("pandas", "read_json", "pandas.read_json"),
        ("pyarrow.parquet", "read_table", "pyarrow.parquet.read_table"),
        ("pyarrow.parquet", "ParquetFile", "pyarrow.parquet.ParquetFile"),
        ("polars", "read_parquet", "polars.read_parquet"),
        ("polars", "read_csv", "polars.read_csv"),
    ]:
        patch_attr(mod, attr, kind)

    try:
        yield
    finally:
        builtins.open = orig_open
        Path.open = orig_path_open
        Path.exists = orig_exists
        Path.is_file = orig_is_file
        for module, attr, original in reversed(patched):
            setattr(module, attr, original)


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


def run_path_probes(
    repo: Path,
    authority: Path,
    anchors: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    trace = PathTrace(authority)
    results = []

    total = len(anchors) * len(PROBE_DATES)
    completed = 0

    with trace_paths(trace):
        for symbol in anchors:
            mod = import_producer(repo)
            for day in PROBE_DATES:
                probe_number = completed + 1
                trace.current_probe = {
                    "symbol": symbol,
                    "day": day,
                }
                mod.DAY = day

                print(
                    f"probe {probe_number}/{total} START "
                    f"symbol={symbol} DAY={day}",
                    flush=True,
                )

                try:
                    result = mod.merge_symbol(str(repo), symbol)
                    row_count = None
                    if isinstance(result, dict):
                        for key in ("rows", "records", "data", "merged_rows", "chain_rows"):
                            if isinstance(result.get(key), list):
                                row_count = len(result[key])
                                break
                    results.append({
                        "symbol": symbol,
                        "day": day,
                        "status": "ok",
                        "row_count": row_count,
                    })
                    print(
                        f"probe {probe_number}/{total} DONE  "
                        f"symbol={symbol} DAY={day} rows={row_count}",
                        flush=True,
                    )
                except Exception:
                    # The path construction itself can still be useful for dates
                    # without data. Record the failure but do not abort probing.
                    results.append({
                        "symbol": symbol,
                        "day": day,
                        "status": "error",
                        "traceback": traceback.format_exc(),
                    })
                    print(
                        f"probe {probe_number}/{total} ERROR "
                        f"symbol={symbol} DAY={day}",
                        flush=True,
                    )

                completed += 1

    # Deduplicate trace records.
    seen = set()
    records = []
    for rec in trace.records:
        key = (
            json.dumps(rec.get("probe"), sort_keys=True),
            rec["kind"],
            rec["path"],
        )
        if key not in seen:
            seen.add(key)
            records.append(rec)

    return records, results


def date_tokens(day: str) -> list[str]:
    d = dt.date.fromisoformat(day)
    q = (d.month - 1) // 3 + 1
    return [
        d.strftime("%Y-%m-%d"),
        d.strftime("%Y_%m_%d"),
        d.strftime("%Y%m%d"),
        d.strftime("%Y-%m"),
        d.strftime("%Y_%m"),
        d.strftime("%Y%m"),
        f"{d.year}Q{q}",
        f"{d.year}_Q{q}",
        f"{d.year}-Q{q}",
        f"Q{q}_{d.year}",
        f"Q{q}-{d.year}",
        str(d.year),
    ]


def token_regex(token: str) -> str:
    if re.fullmatch(r"\d{4}Q[1-4]", token):
        return r"\d{4}Q[1-4]"
    if re.fullmatch(r"\d{4}_Q[1-4]", token):
        return r"\d{4}_Q[1-4]"
    if re.fullmatch(r"\d{4}-Q[1-4]", token):
        return r"\d{4}-Q[1-4]"
    if re.fullmatch(r"Q[1-4]_\d{4}", token):
        return r"Q[1-4]_\d{4}"
    if re.fullmatch(r"Q[1-4]-\d{4}", token):
        return r"Q[1-4]-\d{4}"
    if re.fullmatch(r"\d{8}", token):
        return r"\d{8}"
    if re.fullmatch(r"\d{6}", token):
        return r"\d{6}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", token):
        return r"\d{4}-\d{2}-\d{2}"
    if re.fullmatch(r"\d{4}_\d{2}_\d{2}", token):
        return r"\d{4}_\d{2}_\d{2}"
    if re.fullmatch(r"\d{4}-\d{2}", token):
        return r"\d{4}-\d{2}"
    if re.fullmatch(r"\d{4}_\d{2}", token):
        return r"\d{4}_\d{2}"
    if re.fullmatch(r"\d{4}", token):
        return r"\d{4}"
    return re.escape(token)


def find_partition_token(component: str, day: str) -> tuple[str, str] | None:
    # Prefer the most specific date/quarter forms; year alone only when it is
    # the entire path component or a clearly delimited token.
    tokens = date_tokens(day)
    for token in tokens[:-1]:
        if token.lower() in component.lower():
            return token, token_regex(token)

    year = tokens[-1]
    if component == year or re.search(rf"(^|[^0-9]){year}([^0-9]|$)", component):
        return year, r"\d{4}"

    return None


def enumerate_from_traced_path(
    traced: Path,
    day: str,
    authority: Path,
) -> list[dict[str, Any]]:
    try:
        rel = traced.resolve().relative_to(authority.resolve())
    except Exception:
        return []

    parts = list(rel.parts)
    families = []

    for idx, component in enumerate(parts):
        match = find_partition_token(component, day)
        if not match:
            continue

        token, regex_token = match
        component_regex = re.compile(
            "^" + re.escape(component).replace(re.escape(token), regex_token) + "$",
            re.IGNORECASE,
        )

        prefix = authority.joinpath(*parts[:idx]) if idx > 0 else authority
        tail = parts[idx + 1:]

        if not prefix.exists() or not prefix.is_dir():
            continue

        matches = []
        try:
            siblings = list(prefix.iterdir())
        except Exception:
            continue

        for sibling in siblings:
            if not component_regex.match(sibling.name):
                continue
            candidate = sibling.joinpath(*tail) if tail else sibling
            if candidate.is_file():
                matches.append(candidate.resolve())

        if matches:
            families.append({
                "traced_path": str(traced),
                "probe_day": day,
                "partition_component_index": idx,
                "partition_component": component,
                "partition_token": token,
                "partition_component_regex": component_regex.pattern,
                "prefix": str(prefix),
                "tail": tail,
                "matched_files": [str(x) for x in sorted(set(matches))],
            })

    # Filename-level sibling matching if the date token lives inside the file.
    if traced.parent.is_dir():
        component = traced.name
        match = find_partition_token(component, day)
        if match:
            token, regex_token = match
            pattern = re.compile(
                "^" + re.escape(component).replace(re.escape(token), regex_token) + "$",
                re.IGNORECASE,
            )
            matched = [
                p.resolve()
                for p in traced.parent.iterdir()
                if p.is_file() and pattern.match(p.name)
            ]
            if matched:
                families.append({
                    "traced_path": str(traced),
                    "probe_day": day,
                    "partition_component_index": len(parts) - 1,
                    "partition_component": component,
                    "partition_token": token,
                    "partition_component_regex": pattern.pattern,
                    "prefix": str(traced.parent),
                    "tail": [],
                    "matched_files": [str(x) for x in sorted(set(matched))],
                })

    return families


def family_candidate_files(
    records: list[dict[str, Any]],
    authority: Path,
) -> tuple[list[Path], list[dict[str, Any]]]:
    existing = []
    families = []

    for rec in records:
        path = Path(rec["path"])
        probe = rec.get("probe") or {}
        day = probe.get("day")

        if rec.get("is_file") and path.is_file():
            existing.append(path.resolve())

        if day:
            families.extend(
                enumerate_from_traced_path(path, day, authority)
            )

    candidates = set(existing)
    for fam in families:
        for p in fam["matched_files"]:
            candidates.add(Path(p))

    return sorted(candidates), families


def detect_format(path: Path) -> str:
    suffixes = "".join(path.suffixes).lower()
    try:
        with path.open("rb") as f:
            m = f.read(8)
    except Exception:
        return "unknown"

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


def collect_nested_dates(values: Iterable[Any]) -> tuple[set[str], collections.Counter]:
    dates = set()
    hits = collections.Counter()
    for value in values:
        for key, temporal in nested_values_for_keys(value, PROVEN_TEMPORAL_KEYS):
            d = parse_temporal_value(temporal)
            if d is not None:
                dates.add(d.isoformat())
                hits[key] += 1
    return dates, hits


def scan_parquet(path: Path) -> dict[str, Any]:
    try:
        import pyarrow.parquet as pq
    except Exception as exc:
        return {"format": "parquet", "error": str(exc), "dates": [], "key_hits": {}}

    try:
        pf = pq.ParquetFile(path)
        schema = pf.schema_arrow
    except Exception as exc:
        return {"format": "parquet", "error": str(exc), "dates": [], "key_hits": {}}

    dates = set()
    hits = collections.Counter()
    roots = []

    for field in schema:
        text = str(field).lower()
        if any(key in text for key in PROVEN_TEMPORAL_KEYS):
            roots.append(field.name)

    for root in sorted(set(roots)):
        try:
            values = pf.read(columns=[root]).column(0).to_pylist()
        except Exception:
            continue
        more_dates, more_hits = collect_nested_dates(values)
        dates.update(more_dates)
        hits.update(more_hits)

        # top-level scalar field
        if nk(root) in PROVEN_TEMPORAL_KEYS:
            for value in values:
                d = parse_temporal_value(value)
                if d is not None:
                    dates.add(d.isoformat())
                    hits[nk(root)] += 1

    return {
        "format": "parquet",
        "candidate_roots": sorted(set(roots)),
        "dates": sorted(dates),
        "key_hits": dict(hits),
    }


def sniff_delim(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t|;").delimiter
    except Exception:
        counts = {d: sample.count(d) for d in [",", "\t", "|", ";"]}
        return max(counts, key=counts.get)


def scan_delimited_text(text: io.TextIOBase) -> dict[str, Any]:
    sample = text.read(8192)
    text.seek(0)
    delim = sniff_delim(sample)
    reader = csv.DictReader(text, delimiter=delim)
    cols = [
        c for c in (reader.fieldnames or [])
        if nk(c) in PROVEN_TEMPORAL_KEYS
    ]
    dates = set()
    hits = collections.Counter()
    for row in reader:
        for col in cols:
            d = parse_temporal_value(row.get(col))
            if d is not None:
                dates.add(d.isoformat())
                hits[nk(col)] += 1
    return {
        "format": "delimited",
        "delimiter": delim,
        "temporal_columns": cols,
        "dates": sorted(dates),
        "key_hits": dict(hits),
    }


def scan_json_iter(values: Iterable[Any]) -> dict[str, Any]:
    dates, hits = collect_nested_dates(values)
    return {
        "format": "json",
        "dates": sorted(dates),
        "key_hits": dict(hits),
    }


def scan_file(path: Path) -> dict[str, Any]:
    fmt = detect_format(path)

    if fmt == "parquet":
        rec = scan_parquet(path)
    elif fmt in {"delimited", "delimited_like"}:
        try:
            with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
                rec = scan_delimited_text(f)
        except Exception as exc:
            rec = {"format": fmt, "error": str(exc), "dates": [], "key_hits": {}}
    elif fmt in {"json", "json_like"}:
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
            rec = scan_json_iter(payload if isinstance(payload, list) else [payload])
        except Exception as exc:
            rec = {"format": fmt, "error": str(exc), "dates": [], "key_hits": {}}
    elif fmt == "jsonl":
        def objs():
            with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        yield json.loads(line)
                    except Exception:
                        continue
        rec = scan_json_iter(objs())
    elif fmt == "gzip":
        try:
            with gzip.open(path, "rt", encoding="utf-8-sig", errors="ignore", newline="") as f:
                sample = f.read(8192)
            if sample.lstrip().startswith("{") or sample.lstrip().startswith("["):
                def objs():
                    with gzip.open(path, "rt", encoding="utf-8-sig", errors="ignore") as f:
                        for line in f:
                            if not line.strip():
                                continue
                            try:
                                yield json.loads(line)
                            except Exception:
                                continue
                rec = scan_json_iter(objs())
                rec["format"] = "gzip_jsonl"
            else:
                with gzip.open(path, "rt", encoding="utf-8-sig", errors="ignore", newline="") as f:
                    rec = scan_delimited_text(f)
                    rec["format"] = "gzip_delimited"
        except Exception as exc:
            rec = {"format": "gzip", "error": str(exc), "dates": [], "key_hits": {}}
    else:
        rec = {"format": fmt, "dates": [], "key_hits": {}}

    rec.update({
        "path": str(path),
        "size_bytes": path.stat().st_size,
    })
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "current_chain": repo / CURRENT_CHAIN_REL,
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
    if v192.get("decision") != "DATE_PARAMETERIZED_STANDALONE_CHAIN_LOADER_PARITY_PILOT_PROVEN":
        raise RuntimeError("v1.0.192 standalone loader parity is not proven")

    v196 = read_json(required["v196_summary"])
    if v196.get("decision") != "CLEAN_LOADER_DAY_BINDING_TRACED":
        raise RuntimeError("v1.0.196 DAY binding is not proven")

    proven_keys = {nk(x) for x in v196.get("candidate_date_keys") or []}
    if proven_keys != PROVEN_TEMPORAL_KEYS:
        raise RuntimeError(
            f"v1.0.196 temporal keys changed: {sorted(proven_keys)}"
        )

    symbols = current_symbols(required["current_chain"])
    anchors = choose_anchor_symbols(symbols)

    print("--- exact partition/path calendar enumerator v1.0.199 ---")
    print("loader parity:                PROVEN v1.0.192")
    print("DAY binding:                  PROVEN v1.0.196")
    print(f"anchor symbols:               {anchors}")
    print(f"probe dates:                  {PROBE_DATES}")
    print("full authority walk:          NO")
    print("file-content brute force:     NO")
    print("Search Request:               NOT USED")
    print("Opportunity restriction:      NOT USED")
    print()

    print("--- trace exact loader file/path accesses ---")
    trace_records, probe_results = run_path_probes(
        repo,
        required["authority"],
        anchors,
    )

    existing_traced = sorted({
        rec["path"]
        for rec in trace_records
        if rec.get("is_file")
    })

    print(f"trace records:                {len(trace_records)}")
    print(f"existing traced files:        {len(existing_traced)}")
    for path in existing_traced[:30]:
        print(f"  {path}")
    if len(existing_traced) > 30:
        print(f"  ... {len(existing_traced) - 30} more")
    print()

    candidate_files, families = family_candidate_files(
        trace_records,
        required["authority"],
    )

    if len(candidate_files) > MAX_ENUMERATED_FILES:
        raise RuntimeError(
            f"exact loader partition enumeration produced {len(candidate_files)} "
            f"files > bounded maximum {MAX_ENUMERATED_FILES}; refuse broad scan"
        )

    print("--- exact loader partition families ---")
    print(f"partition families:           {len(families)}")
    print(f"enumerated candidate files:   {len(candidate_files)}")
    for fam in families[:25]:
        print(
            f"  token={fam['partition_token']} "
            f"regex={fam['partition_component_regex']} "
            f"matched={len(fam['matched_files'])} "
            f"prefix={fam['prefix']}"
        )
    if len(families) > 25:
        print(f"  ... {len(families) - 25} more families")
    print()

    blockers = []
    warnings = []

    if not trace_records:
        blockers.append("loader_path_trace_produced_zero_authority_paths")

    if not existing_traced:
        blockers.append("loader_path_trace_produced_zero_existing_authority_files")

    if not candidate_files:
        blockers.append("exact_partition_enumeration_produced_zero_candidate_files")

    scans = []
    union_dates = set()
    key_hits = collections.Counter()
    format_counts = collections.Counter()

    if not blockers:
        print("--- read proven temporal keys from enumerated partition files only ---")
        for i, path in enumerate(candidate_files, 1):
            rec = scan_file(path)
            scans.append(rec)
            format_counts[rec.get("format", "unknown")] += 1
            union_dates.update(rec.get("dates") or [])
            key_hits.update(rec.get("key_hits") or {})

            if rec.get("dates"):
                print(
                    f"{i}/{len(candidate_files)} "
                    f"dates={len(rec['dates'])} "
                    f"format={rec.get('format')} "
                    f"{path.name}"
                )
            elif i % 25 == 0 or i == len(candidate_files):
                print(
                    f"{i}/{len(candidate_files)} enumerated files scanned; "
                    f"calendar_dates={len(union_dates)}"
                )

    dates = sorted(union_dates)

    if not blockers and len(dates) < 100:
        blockers.append(
            f"exact_partition_calendar_has_fewer_than_100_dates:{len(dates)}"
        )

    if not blockers and key_hits.get("timestamp", 0) == 0:
        blockers.append("proven_timestamp_key_not_recovered_from_exact_partitions")

    ready = not blockers

    if ready:
        decision = "EXACT_LOADER_PARTITION_CALENDAR_PROVEN"
        next_gate = "BUILD_DATE_RANGE_PANEL_USING_PROVEN_LOADER_CALENDAR"
    else:
        decision = "EXACT_LOADER_PARTITION_CALENDAR_BLOCKED"
        next_gate = "TRACE_ONLY_EXACT_READER_USED_BY_ENUMERATED_PARTITION_FILES"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    calendar_path = out_dir / "exact_loader_partition_calendar_v1199.json"
    write_json(calendar_path, {
        "runtime_version": VERSION,
        "calendar_source": "exact loader DAY-bound partition/path mechanism",
        "anchor_symbols": anchors,
        "probe_dates": PROBE_DATES,
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "dates": dates,
    })

    evidence = {
        "artifact_type": "signalforge_exact_loader_partition_calendar_evidence",
        "runtime_version": VERSION,
        "anchor_symbols": anchors,
        "probe_dates": PROBE_DATES,
        "probe_results": probe_results,
        "trace_records": trace_records,
        "existing_traced_files": existing_traced,
        "partition_families": families,
        "enumerated_candidate_files": [str(p) for p in candidate_files],
        "candidate_file_count": len(candidate_files),
        "file_scans": scans,
        "format_counts": dict(format_counts),
        "physical_key_hits": dict(key_hits),
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "calendar": str(calendar_path),
        "full_authority_walk_used": False,
        "search_request_used": False,
        "opportunity_population_restriction_used": False,
    }
    evidence_path = out_dir / "exact_loader_partition_calendar_evidence_v1199.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_exact_loader_partition_calendar_contract",
        "runtime_version": VERSION,
        "loader_authority": "v1.0.192",
        "DAY_binding_authority": "v1.0.196",
        "v1198_path_trace_recursion_bug_superseded": True,
        "calendar_source": "exact DAY-bound loader partition/path mechanism",
        "full_authority_file_walk_allowed": False,
        "calendar_alias_guessing_allowed": False,
        "enumerated_file_hard_cap": MAX_ENUMERATED_FILES,
        "search_request_allowed": False,
        "opportunity_population_restriction_allowed": False,
        "strategy_family_eligibility_allowed": False,
        "accepted_source_mutation_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "exact_loader_partition_calendar_contract_v1199.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_exact_loader_partition_calendar_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "anchor_symbols": anchors,
        "trace_record_count": len(trace_records),
        "existing_traced_file_count": len(existing_traced),
        "partition_family_count": len(families),
        "candidate_file_count": len(candidate_files),
        "format_counts": dict(format_counts),
        "physical_key_hits": dict(key_hits),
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
    summary_path = out_dir / "exact_loader_partition_calendar_summary_v1199.json"
    write_json(summary_path, summary)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"anchor_symbols:               {anchors}")
    print(f"trace_records:                {len(trace_records)}")
    print(f"existing_traced_files:        {len(existing_traced)}")
    print(f"partition_families:           {len(families)}")
    print(f"candidate_files:              {len(candidate_files)}")
    print(f"format_counts:                {dict(format_counts)}")
    print(f"physical_key_hits:            {dict(key_hits)}")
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
