
from __future__ import annotations

import argparse
import importlib.util
import inspect
import io
import json
import math
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.282"
DAY = "2026-07-10"

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_normalized/options_data/"
    "thetadata_option_normalized_authority_v1576"
)

V1195_REL = Path(
    "tools/workflow/forecasting/"
    "run_date_range_historical_surface_panel_v1195.py"
)

V1281_REL = Path(
    "artifacts/current_run/04_q3_normalized_authority_surface_canary_v1281/"
    "q3_july10_normalized_authority_surface_canary_v1281.jsonl"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_greeks_only_surface_source_canary_v1282"
)

PHYSICAL_TOKENS = (
    "atm", "skew", "term", "iv", "vol", "expiry", "expiration",
    "dte", "delta", "contract", "strike", "call", "put", "near", "far",
)

NUM_TOL = 1e-12


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load module: {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def open_zst_text(path: Path):
    try:
        import zstandard as zstd
        raw = path.open("rb")
        reader = zstd.ZstdDecompressor().stream_reader(raw)
        text = io.TextIOWrapper(reader, encoding="utf-8-sig", errors="ignore")

        class Ctx:
            def __enter__(self):
                return text
            def __exit__(self, exc_type, exc, tb):
                try:
                    text.close()
                finally:
                    try:
                        reader.close()
                    finally:
                        raw.close()
        return Ctx()

    except ImportError:
        from compression import zstd
        return zstd.open(
            path,
            mode="rt",
            encoding="utf-8-sig",
            errors="ignore",
        )


def norm_day(value: Any) -> str | None:
    if value in (None, ""):
        return None

    s = str(value).strip()

    if len(s) >= 10 and re.match(r"^20\d{2}-\d{2}-\d{2}", s):
        return s[:10]

    if re.match(r"^20\d{6}$", s):
        try:
            return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
        except Exception:
            return None

    return None


def scalar_paths(obj: Any, prefix=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from scalar_paths(v, prefix + (str(k),))
    elif isinstance(obj, list):
        return
    else:
        yield prefix, obj


def get_path(obj: Any, path: tuple[str, ...]):
    cur = obj
    for p in path:
        if not isinstance(cur, dict) or p not in cur:
            return None
        cur = cur[p]
    return cur


def discover_date_path(path: Path) -> tuple[str, ...]:
    counts = Counter()

    with open_zst_text(path) as fh:
        parsed = 0

        for line in fh:
            s = line.strip()
            if not s:
                continue

            try:
                obj = json.loads(s)
            except Exception:
                continue

            if not isinstance(obj, dict):
                continue

            parsed += 1

            for p, value in scalar_paths(obj):
                d = norm_day(value)

                if d is not None and "2026-07-01" <= d <= "2026-09-30":
                    text = ".".join(p).lower()
                    score = 0

                    for token, weight in (
                        ("quote_date", 1000),
                        ("trade_date", 900),
                        ("date", 800),
                        ("day", 700),
                        ("timestamp", 500),
                    ):
                        if token in text:
                            score += weight

                    counts[(p, score)] += 1

            if parsed >= 100:
                break

    if not counts:
        raise RuntimeError(f"no Q3 date path found in {path}")

    ranked = sorted(
        counts.items(),
        key=lambda kv: (kv[0][1], kv[1]),
        reverse=True,
    )

    return ranked[0][0][0]


def rows_for_day(path: Path, date_path: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []

    with open_zst_text(path) as fh:
        for line in fh:
            s = line.strip()

            if not s:
                continue

            try:
                obj = json.loads(s)
            except Exception:
                continue

            if not isinstance(obj, dict):
                continue

            if norm_day(get_path(obj, date_path)) == DAY:
                out.append(obj)

    return out


def row_symbol(row: dict[str, Any]) -> str | None:
    for key in ("symbol", "underlying_symbol", "underlying", "ticker"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip().upper()
    return None


def read_surface(path: Path) -> dict[str, dict[str, Any]]:
    out = {}

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)

            if not isinstance(obj, dict):
                continue

            symbol = row_symbol(obj)

            if symbol:
                out[symbol] = obj

    return out


def call_surface(fn, rows: list[dict[str, Any]], symbol: str):
    sig = inspect.signature(fn)
    kwargs = {}
    unknown = []

    for name, param in sig.parameters.items():
        low = name.lower()

        if low in (
            "rows", "option_rows", "chain_rows", "merged_rows",
            "contracts", "chain",
        ):
            kwargs[name] = rows

        elif low in ("symbol", "ticker", "underlying"):
            kwargs[name] = symbol

        elif low in ("day", "date", "quote_date", "decision_date", "as_of"):
            kwargs[name] = DAY

        elif param.default is inspect._empty:
            unknown.append(name)

    if unknown:
        raise RuntimeError(
            f"unmapped required surface_from_rows params {unknown}; signature={sig}"
        )

    return fn(**kwargs)


def extract_surface(value: Any, symbol: str) -> dict[str, Any] | None:
    if value is None:
        return None

    if isinstance(value, dict):
        text = " ".join(str(k).lower() for k in value)

        if any(token in text for token in ("atm", "skew", "term", "surface")):
            row = dict(value)
            row.setdefault("symbol", symbol)
            row.setdefault("quote_date", DAY)
            return row

        for key in ("surface", "surface_row", "row", "observation", "result"):
            child = value.get(key)

            if isinstance(child, dict):
                row = dict(child)
                row.setdefault("symbol", symbol)
                row.setdefault("quote_date", DAY)
                return row

    if isinstance(value, (list, tuple)):
        for child in value:
            if isinstance(child, dict):
                row = extract_surface(child, symbol)
                if row is not None:
                    return row

    return None


def flatten(obj: Any, prefix=()):
    out = {}

    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten(v, prefix + (str(k),)))
    elif isinstance(obj, list):
        out[prefix] = obj
    else:
        out[prefix] = obj

    return out


def physical(path: tuple[str, ...]) -> bool:
    text = ".".join(path).lower()
    return any(token in text for token in PHYSICAL_TOKENS)


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def equal(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True

    if finite(a) and finite(b):
        return abs(float(a) - float(b)) <= NUM_TOL

    return a == b


def compare(candidate, reference):
    missing_candidate = sorted(set(reference) - set(candidate))
    missing_reference = sorted(set(candidate) - set(reference))

    mismatch_total = 0
    exact_symbols = 0
    mismatch_paths = Counter()
    common_paths = Counter()
    per_symbol = []

    for symbol in sorted(set(candidate) & set(reference)):
        cf = flatten(candidate[symbol])
        rf = flatten(reference[symbol])

        common = sorted(
            p for p in set(cf) & set(rf)
            if physical(p)
        )

        mismatches = []

        for p in common:
            common_paths[".".join(p)] += 1

            if not equal(cf[p], rf[p]):
                mismatch_total += 1
                mismatch_paths[".".join(p)] += 1

                if len(mismatches) < 20:
                    mismatches.append(
                        {
                            "path": ".".join(p),
                            "candidate": cf[p],
                            "reference": rf[p],
                        }
                    )

        if common and not mismatches:
            exact_symbols += 1

        per_symbol.append(
            {
                "symbol": symbol,
                "common_physical_path_count": len(common),
                "mismatch_count": len(mismatches),
                "mismatch_sample": mismatches,
            }
        )

    names = list(common_paths)

    return {
        "missing_candidate_symbols": missing_candidate,
        "missing_reference_symbols": missing_reference,
        "physical_mismatch_count": mismatch_total,
        "exact_physical_symbol_count": exact_symbols,
        "mismatch_path_counts": mismatch_paths.most_common(100),
        "common_physical_path_counts": common_paths.most_common(100),
        "physical_categories_present": {
            "atm": any("atm" in x.lower() for x in names),
            "skew": any("skew" in x.lower() for x in names),
            "term": any("term" in x.lower() for x in names),
        },
        "per_symbol": per_symbol,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    authority = repo / AUTHORITY_REL
    v1195_path = repo / V1195_REL
    reference_path = repo / V1281_REL

    if not authority.is_dir():
        raise RuntimeError(f"authority missing: {authority}")

    if not v1195_path.is_file():
        raise RuntimeError(f"v1195 missing: {v1195_path}")

    if not reference_path.is_file():
        raise RuntimeError(f"v1281 reference missing: {reference_path}")

    reference = read_surface(reference_path)

    if len(reference) != 193:
        raise RuntimeError(f"v1281 reference not 193 symbols: {len(reference)}")

    v1195 = load_module("sf_v1195_greeks_canary", v1195_path)
    surface_fn = v1195.surface_from_rows

    sample = (
        authority
        / "normalized"
        / "greeks_eod"
        / "symbol=SPY"
        / "year=2026"
        / "q=3.ndjson.zst"
    )

    if not sample.is_file():
        raise RuntimeError(f"sample Greek Q3 missing: {sample}")

    date_path = discover_date_path(sample)

    symbols = sorted(reference)

    print("--- greeks-only physical surface source canary v1.0.282 ---")
    print(f"repository root:              {repo}")
    print(f"decision date:                {DAY}")
    print(f"reference surface:            {reference_path}")
    print(f"Greek source:                 normalized/greeks_eod/year=2026/q=3")
    print(f"date path:                    {'.'.join(date_path)}")
    print(f"symbol count:                 {len(symbols)}")
    print("quote files read:             0")
    print("open-interest files read:     0")
    print("merge_symbol calls:           0")
    print("source mutation:              NO")
    print()

    started = time.perf_counter()

    candidate = {}
    row_counts = {}
    errors = {}

    for idx, symbol in enumerate(symbols, start=1):
        path = (
            authority
            / "normalized"
            / "greeks_eod"
            / f"symbol={symbol}"
            / "year=2026"
            / "q=3.ndjson.zst"
        )

        try:
            rows = rows_for_day(path, date_path)
            row_counts[symbol] = len(rows)

            value = call_surface(surface_fn, rows, symbol)
            surface = extract_surface(value, symbol)

            if surface is None:
                errors[symbol] = (
                    f"surface_from_rows returned {type(value).__name__} "
                    "without extractable surface"
                )
            else:
                candidate[symbol] = surface

        except Exception as exc:
            errors[symbol] = f"{type(exc).__name__}:{exc}"

        if idx % 20 == 0 or idx == len(symbols):
            print(
                f"[{idx:03d}/{len(symbols)}] "
                f"ready={len(candidate)} errors={len(errors)}",
                flush=True,
            )

    elapsed = time.perf_counter() - started

    comparison = compare(candidate, reference)

    blockers = []

    if errors:
        blockers.append(f"surface_generation_errors:{len(errors)}")

    if len(candidate) != 193:
        blockers.append(f"candidate_surface_symbols_not_193:{len(candidate)}")

    if comparison["missing_candidate_symbols"]:
        blockers.append(
            f"missing_candidate_symbols:{len(comparison['missing_candidate_symbols'])}"
        )

    if comparison["physical_mismatch_count"] != 0:
        blockers.append(
            f"physical_surface_mismatches:{comparison['physical_mismatch_count']}"
        )

    if comparison["exact_physical_symbol_count"] != 193:
        blockers.append(
            f"not_all_193_exact:{comparison['exact_physical_symbol_count']}"
        )

    for category, present in comparison["physical_categories_present"].items():
        if not present:
            blockers.append(f"missing_common_{category}_paths")

    if not blockers:
        ready = True
        decision = "GREEKS_ONLY_PHYSICAL_SURFACE_SOURCE_EXACT_PARITY_PROVEN"
        conclusion = (
            "The normalized greeks_eod rows alone reproduce the accepted July10 "
            "193-symbol physical surface exactly. at_time_quote and open_interest "
            "are therefore not required inputs to the physical-surface observation "
            "layer and can be excluded from the full historical surface rebuild."
        )
        next_gate = "BUILD_FULL_22_QUARTER_GREEKS_ONLY_PHYSICAL_SURFACE_AND_TARGET_REBUILD"
    else:
        ready = False
        decision = "GREEKS_ONLY_PHYSICAL_SURFACE_SOURCE_PARITY_NOT_PROVEN"
        conclusion = (
            "Greeks-only surface parity failed. Keep the accepted merged-chain "
            "source path for the full rebuild and reconcile only the reported "
            "Greek-only mismatches if further optimization is desired."
        )
        next_gate = "BUILD_FULL_22_QUARTER_MERGED_NORMALIZED_AUTHORITY_SURFACE_REBUILD"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    candidate_path = (
        out_dir
        / "greeks_only_july10_surface_candidate_v1282.jsonl"
    )

    with candidate_path.open("w", encoding="utf-8", newline="\n") as fh:
        for symbol in sorted(candidate):
            fh.write(
                json.dumps(candidate[symbol], sort_keys=True, default=str)
                + "\n"
            )

    summary = {
        "artifact_type": "signalforge_greeks_only_surface_source_canary_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "decision_date": DAY,
        "greeks_date_path": list(date_path),
        "reference_symbol_count": len(reference),
        "candidate_symbol_count": len(candidate),
        "total_greek_rows_for_day": sum(row_counts.values()),
        "runtime_seconds": elapsed,
        "quote_files_read": 0,
        "open_interest_files_read": 0,
        "merge_symbol_call_count": 0,
        "comparison": {
            key: value
            for key, value in comparison.items()
            if key != "per_symbol"
        },
        "generation_error_count": len(errors),
        "generation_errors": errors,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "row_counts": row_counts,
        "comparison_per_symbol": comparison["per_symbol"],
    }

    summary_path = out_dir / "greeks_only_surface_source_canary_summary_v1282.json"
    evidence_path = out_dir / "greeks_only_surface_source_canary_evidence_v1282.json"

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"reference_surface_symbols:    {len(reference)}")
    print(f"candidate_surface_symbols:    {len(candidate)}")
    print(f"Greek_rows_for_July10:        {sum(row_counts.values())}")
    print(f"runtime_seconds:              {elapsed:.3f}")
    print("quote_files_read:             0")
    print("open_interest_files_read:     0")
    print("merge_symbol_call_count:      0")
    print(
        "physical_mismatch_count:      "
        f"{comparison['physical_mismatch_count']}"
    )
    print(
        "exact_physical_symbol_count:  "
        f"{comparison['exact_physical_symbol_count']}/193"
    )
    print(
        f"physical_categories_present:  "
        f"{comparison['physical_categories_present']}"
    )
    print(f"generation_error_count:       {len(errors)}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"candidate:                    {candidate_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
