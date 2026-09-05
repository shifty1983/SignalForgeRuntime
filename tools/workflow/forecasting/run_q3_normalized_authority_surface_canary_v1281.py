
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import inspect
import json
import math
import multiprocessing as mp
import os
import re
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

VERSION = "1.0.281"
DAY = "2026-07-10"

V1120_REL = Path(
    "tools/workflow/construction/"
    "run_exact_current_option_chain_materialization_v1120.py"
)
V1195_REL = Path(
    "tools/workflow/forecasting/"
    "run_date_range_historical_surface_panel_v1195.py"
)

V192_CHAIN_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_historical_option_chain_20260710_v1192.jsonl"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_q3_normalized_authority_surface_canary_v1281"
)

PHYSICAL_TOKENS = (
    "atm",
    "skew",
    "term",
    "iv",
    "vol",
    "expiry",
    "expiration",
    "dte",
    "delta",
    "contract",
    "strike",
    "call",
    "put",
    "near",
    "far",
)

NUM_TOL = 1e-12


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load module: {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def row_symbol(row: dict[str, Any]) -> str | None:
    for key in ("symbol", "underlying_symbol", "underlying", "ticker"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip().upper()
    return None


def row_day(row: dict[str, Any]) -> str | None:
    for key in ("quote_date", "decision_date", "date", "trade_date", "day"):
        value = row.get(key)
        if value in (None, ""):
            continue
        s = str(value)
        if len(s) >= 10 and re.match(r"^20\d{2}-\d{2}-\d{2}", s):
            return s[:10]
    return None


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if isinstance(obj, dict):
                out.append(obj)
    return out


def accepted_symbols(path: Path) -> list[str]:
    return sorted(
        {
            symbol
            for row in read_jsonl(path)
            if (symbol := row_symbol(row))
        }
    )


def function_signature(fn) -> str:
    try:
        return str(inspect.signature(fn))
    except Exception:
        return "<unknown>"


def normalize_merge_result(fn, result, symbol: str) -> list[dict[str, Any]]:
    sig = inspect.signature(fn)
    kwargs = {}

    for name, param in sig.parameters.items():
        low = name.lower()
        if low in ("result", "merge_result", "merged", "value", "raw_result"):
            kwargs[name] = result
        elif low in ("symbol", "ticker", "underlying"):
            kwargs[name] = symbol
        elif low in ("day", "date", "quote_date", "decision_date", "as_of"):
            kwargs[name] = DAY
        elif param.default is inspect._empty:
            # Most accepted versions expose normalize_merge_result(result).
            # If a required unknown parameter appears, stop with the exact contract.
            raise RuntimeError(
                f"unmapped required normalize_merge_result parameter "
                f"{name}; signature={sig}"
            )

    try:
        normalized = fn(**kwargs)
    except TypeError:
        # Canonical simple form.
        normalized = fn(result)

    if normalized is None:
        return []

    if isinstance(normalized, dict):
        for key in ("rows", "contracts", "data", "merged_rows"):
            value = normalized.get(key)
            if isinstance(value, list):
                return [r for r in value if isinstance(r, dict)]
        # A dict may itself be a single row.
        if row_symbol(normalized):
            return [normalized]

    if isinstance(normalized, (list, tuple)):
        return [r for r in normalized if isinstance(r, dict)]

    raise RuntimeError(
        f"normalize_merge_result returned unsupported type: {type(normalized).__name__}"
    )


def call_surface_from_rows(fn, rows: list[dict[str, Any]], symbol: str):
    sig = inspect.signature(fn)
    kwargs = {}
    unknown_required = []

    for name, param in sig.parameters.items():
        low = name.lower()

        if low in (
            "rows",
            "option_rows",
            "chain_rows",
            "merged_rows",
            "contracts",
            "chain",
        ):
            kwargs[name] = rows

        elif low in ("symbol", "ticker", "underlying"):
            kwargs[name] = symbol

        elif low in ("day", "quote_date", "decision_date", "as_of"):
            kwargs[name] = DAY

        elif low == "date":
            # Most historical helpers accept an ISO string; if annotated as date,
            # use an actual datetime.date.
            annotation = str(param.annotation)
            kwargs[name] = (
                date.fromisoformat(DAY)
                if "date" in annotation.lower()
                and "str" not in annotation.lower()
                else DAY
            )

        elif param.default is inspect._empty:
            unknown_required.append(name)

    if unknown_required:
        raise RuntimeError(
            "unmapped required surface_from_rows parameters "
            f"{unknown_required}; signature={sig}"
        )

    return fn(**kwargs)


def extract_surface_dict(value: Any, symbol: str) -> dict[str, Any] | None:
    if value is None:
        return None

    if isinstance(value, dict):
        # Direct surface row.
        if any(
            token in ".".join(value.keys()).lower()
            for token in ("atm", "skew", "term", "surface")
        ):
            row = dict(value)
            row.setdefault("symbol", symbol)
            row.setdefault("quote_date", DAY)
            return row

        # Common wrapper keys.
        for key in (
            "surface",
            "surface_row",
            "row",
            "observation",
            "result",
        ):
            child = value.get(key)
            if isinstance(child, dict):
                row = dict(child)
                row.setdefault("symbol", symbol)
                row.setdefault("quote_date", DAY)
                return row

    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, dict):
                row = extract_surface_dict(item, symbol)
                if row is not None:
                    return row

    return None


def merge_worker(payload):
    repo_text, v1120_text, symbol = payload
    repo = Path(repo_text)
    mod = load_module(
        f"sf_v1120_worker_{os.getpid()}_{symbol}",
        Path(v1120_text),
    )
    if not hasattr(mod, "merge_symbol"):
        raise RuntimeError("v1120 merge_symbol missing")
    setattr(mod, "DAY", DAY)
    started = time.perf_counter()
    result = mod.merge_symbol(repo_text, symbol)
    elapsed = time.perf_counter() - started
    return symbol, result, elapsed


def discover_reference_surface(repo: Path) -> Path:
    candidates = []

    for path in (repo / "artifacts/current_run").rglob("*.jsonl"):
        low = str(path).lower()

        if path == repo / V192_CHAIN_REL:
            continue
        if "full_physical_surface_targets_v1220" in low:
            continue
        if not (
            "physical_surface" in low
            or "surface_observation" in low
            or "v1193" in low
        ):
            continue

        try:
            count = 0
            symbols = set()
            sample_keys = set()

            with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
                for line in fh:
                    s = line.strip()
                    if not s:
                        continue
                    obj = json.loads(s)
                    if not isinstance(obj, dict):
                        continue
                    if row_day(obj) != DAY:
                        continue
                    sym = row_symbol(obj)
                    if not sym:
                        continue
                    symbols.add(sym)
                    count += 1
                    if len(sample_keys) < 100:
                        sample_keys.update(str(k) for k in obj.keys())

            if len(symbols) != 193:
                continue

            key_text = " ".join(sample_keys).lower()
            physical_hits = sum(
                1
                for token in ("atm", "skew", "term")
                if token in key_text
            )

            score = len(symbols) * 1000 + physical_hits * 10000
            if "v1193" in low:
                score += 100000

            candidates.append((score, path))

        except Exception:
            continue

    if not candidates:
        raise RuntimeError(
            "No accepted 193-symbol July10 physical-surface reference JSONL found"
        )

    candidates.sort(
        key=lambda item: (item[0], str(item[1])),
        reverse=True,
    )
    return candidates[0][1]


def read_day_surface(path: Path) -> dict[str, dict[str, Any]]:
    out = {}

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue
            if row_day(obj) != DAY:
                continue
            sym = row_symbol(obj)
            if sym:
                out[sym] = obj

    return out


def flatten(obj: Any, prefix: tuple[str, ...] = ()) -> dict[tuple[str, ...], Any]:
    out = {}

    if isinstance(obj, dict):
        for key, value in obj.items():
            out.update(flatten(value, prefix + (str(key),)))
    elif isinstance(obj, list):
        out[prefix] = obj
    else:
        out[prefix] = obj

    return out


def physical_path(path: tuple[str, ...]) -> bool:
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


def compare_surfaces(
    candidate: dict[str, dict[str, Any]],
    reference: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    symbols = sorted(set(candidate) | set(reference))
    missing_candidate = sorted(set(reference) - set(candidate))
    missing_reference = sorted(set(candidate) - set(reference))

    mismatch_counts = Counter()
    common_path_counts = Counter()
    mismatch_total = 0
    exact_symbols = 0

    per_symbol = []

    for symbol in symbols:
        if symbol not in candidate or symbol not in reference:
            continue

        cf = flatten(candidate[symbol])
        rf = flatten(reference[symbol])

        common = sorted(
            p
            for p in set(cf) & set(rf)
            if physical_path(p)
        )

        mismatches = []

        for p in common:
            common_path_counts[".".join(p)] += 1

            if not equal(cf[p], rf[p]):
                mismatch_total += 1
                mismatch_counts[".".join(p)] += 1

                if len(mismatches) < 30:
                    mismatches.append(
                        {
                            "path": ".".join(p),
                            "candidate": cf[p],
                            "reference": rf[p],
                        }
                    )

        if not mismatches and common:
            exact_symbols += 1

        per_symbol.append(
            {
                "symbol": symbol,
                "common_physical_path_count": len(common),
                "mismatch_count": len(mismatches),
                "mismatch_sample": mismatches,
            }
        )

    paths = list(common_path_counts)
    categories = {
        "atm": any("atm" in p.lower() for p in paths),
        "skew": any("skew" in p.lower() for p in paths),
        "term": any("term" in p.lower() for p in paths),
    }

    return {
        "candidate_symbol_count": len(candidate),
        "reference_symbol_count": len(reference),
        "missing_candidate_symbols": missing_candidate,
        "missing_reference_symbols": missing_reference,
        "common_physical_path_counts": common_path_counts.most_common(100),
        "physical_categories_present": categories,
        "physical_mismatch_count": mismatch_total,
        "mismatch_path_counts": mismatch_counts.most_common(100),
        "exact_physical_symbol_count": exact_symbols,
        "per_symbol": per_symbol,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1120_path = repo / V1120_REL
    v1195_path = repo / V1195_REL
    v192_chain = repo / V192_CHAIN_REL

    for label, path in (
        ("v1120", v1120_path),
        ("v1195", v1195_path),
        ("v192 July10 chain", v192_chain),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    symbols = accepted_symbols(v192_chain)

    if len(symbols) != 193:
        raise RuntimeError(f"accepted July10 symbol count != 193: {len(symbols)}")

    reference_path = discover_reference_surface(repo)
    reference = read_day_surface(reference_path)

    if len(reference) != 193:
        raise RuntimeError(
            f"selected reference does not have 193 July10 symbols: {len(reference)}"
        )

    v1195 = load_module("sf_v1195_surface_canary", v1195_path)

    if not hasattr(v1195, "normalize_merge_result"):
        raise RuntimeError("v1195 normalize_merge_result missing")
    if not hasattr(v1195, "surface_from_rows"):
        raise RuntimeError("v1195 surface_from_rows missing")

    norm_fn = v1195.normalize_merge_result
    surface_fn = v1195.surface_from_rows

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    print("--- Q3 normalized-authority physical-surface canary v1.0.281 ---")
    print(f"repository root:              {repo}")
    print(f"decision date:                {DAY}")
    print(f"accepted symbols:             {len(symbols)}")
    print(f"merge authority:              {V1120_REL}::merge_symbol")
    print(f"surface authority:            {V1195_REL}::surface_from_rows")
    print(f"reference surface:            {reference_path}")
    print(f"workers:                      {args.workers}")
    print("source mutation:              NO")
    print()

    print("--- accepted function contracts ---")
    print(f"normalize_merge_result:       {function_signature(norm_fn)}")
    print(f"surface_from_rows:            {function_signature(surface_fn)}")
    print()

    tasks = [
        (str(repo), str(v1120_path), symbol)
        for symbol in symbols
    ]

    merge_started = time.perf_counter()
    merged_results = {}
    merge_elapsed = {}
    errors = {}

    ctx = mp.get_context("spawn")

    with ctx.Pool(processes=max(1, min(args.workers, len(tasks)))) as pool:
        for idx, item in enumerate(
            pool.imap_unordered(merge_worker, tasks),
            start=1,
        ):
            symbol, result, elapsed = item
            merged_results[symbol] = result
            merge_elapsed[symbol] = elapsed

            if idx % 20 == 0 or idx == len(tasks):
                print(
                    f"merge: {idx}/{len(tasks)} "
                    f"latest={symbol} elapsed={elapsed:.3f}s",
                    flush=True,
                )

    merge_seconds = time.perf_counter() - merge_started

    candidate = {}
    merged_row_counts = {}

    for idx, symbol in enumerate(symbols, start=1):
        try:
            rows = normalize_merge_result(
                norm_fn,
                merged_results[symbol],
                symbol,
            )

            merged_row_counts[symbol] = len(rows)

            value = call_surface_from_rows(
                surface_fn,
                rows,
                symbol,
            )

            surface = extract_surface_dict(
                value,
                symbol,
            )

            if surface is None:
                errors[symbol] = (
                    "surface_from_rows returned no extractable surface dict; "
                    f"type={type(value).__name__}"
                )
                continue

            candidate[symbol] = surface

        except Exception as exc:
            errors[symbol] = f"{type(exc).__name__}:{exc}"

        if idx % 25 == 0 or idx == len(symbols):
            print(
                f"surface: {idx}/{len(symbols)} "
                f"ready={len(candidate)} errors={len(errors)}",
                flush=True,
            )

    candidate_path = out_dir / "q3_july10_normalized_authority_surface_canary_v1281.jsonl"

    with candidate_path.open("w", encoding="utf-8", newline="\n") as fh:
        for symbol in sorted(candidate):
            fh.write(
                json.dumps(candidate[symbol], sort_keys=True, default=str)
                + "\n"
            )

    comparison = compare_surfaces(candidate, reference)

    total_merged_rows = sum(merged_row_counts.values())

    blockers = []

    if errors:
        blockers.append(f"surface_generation_errors:{len(errors)}")

    if len(candidate) != 193:
        blockers.append(f"candidate_surface_symbols_not_193:{len(candidate)}")

    if total_merged_rows != 174036:
        blockers.append(
            f"candidate_merged_row_count_not_accepted_174036:{total_merged_rows}"
        )

    if comparison["missing_candidate_symbols"]:
        blockers.append(
            f"reference_symbols_missing_from_candidate:"
            f"{len(comparison['missing_candidate_symbols'])}"
        )

    if comparison["physical_mismatch_count"] != 0:
        blockers.append(
            f"physical_surface_mismatches:{comparison['physical_mismatch_count']}"
        )

    if comparison["exact_physical_symbol_count"] != 193:
        blockers.append(
            "not_all_193_symbols_exact_on_common_physical_fields:"
            f"{comparison['exact_physical_symbol_count']}"
        )

    for category, present in comparison["physical_categories_present"].items():
        if not present:
            blockers.append(f"missing_common_{category}_physical_paths")

    if not blockers:
        ready = True
        decision = "Q3_NORMALIZED_AUTHORITY_JULY10_SURFACE_PARITY_PROVEN"
        conclusion = (
            "Using the accepted v1120 normalized merge and v1195 surface semantics, "
            "the repaired normalized Q3 authority reproduces the accepted July10 "
            "193-symbol physical surface exactly. Full normalized-authority surface "
            "rebuild implementation is authorized."
        )
        next_gate = "BUILD_FULL_22_QUARTER_NORMALIZED_AUTHORITY_SURFACE_AND_TARGET_REBUILD"
    else:
        ready = False
        decision = "Q3_NORMALIZED_AUTHORITY_SURFACE_CANARY_HAS_REPORTED_BLOCKERS"
        conclusion = (
            "Reconcile only the reported July10 merge/surface parity blocker before "
            "attempting the full 22-quarter rebuild."
        )
        next_gate = "RECONCILE_ONLY_Q3_SURFACE_CANARY_BLOCKERS"

    summary = {
        "artifact_type": "signalforge_q3_normalized_authority_surface_canary_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "decision_date": DAY,
        "merge_authority": {
            "path": str(v1120_path),
            "sha256": sha256_file(v1120_path),
            "function": "merge_symbol",
        },
        "surface_authority": {
            "path": str(v1195_path),
            "sha256": sha256_file(v1195_path),
            "normalize_signature": function_signature(norm_fn),
            "surface_signature": function_signature(surface_fn),
        },
        "reference_surface": {
            "path": str(reference_path),
            "sha256": sha256_file(reference_path),
            "symbol_count": len(reference),
        },
        "candidate_surface": {
            "path": str(candidate_path),
            "symbol_count": len(candidate),
            "merged_row_count": total_merged_rows,
        },
        "runtime": {
            "workers": args.workers,
            "merge_seconds": merge_seconds,
            "merge_symbol_call_count": len(symbols),
            "slowest_merge_symbols": sorted(
                merge_elapsed.items(),
                key=lambda kv: kv[1],
                reverse=True,
            )[:20],
        },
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
        "merged_row_counts": merged_row_counts,
        "comparison_per_symbol": comparison["per_symbol"],
    }

    summary_path = out_dir / "q3_normalized_authority_surface_canary_summary_v1281.json"
    evidence_path = out_dir / "q3_normalized_authority_surface_canary_evidence_v1281.json"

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
    print(f"accepted_symbol_count:        {len(symbols)}")
    print(f"candidate_surface_symbols:    {len(candidate)}")
    print(f"reference_surface_symbols:    {len(reference)}")
    print(f"candidate_merged_rows:        {total_merged_rows}")
    print(f"accepted_merged_rows:         174036")
    print(f"merge_symbol_calls:           {len(symbols)}")
    print(f"merge_seconds:                {merge_seconds:.3f}")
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
    mp.freeze_support()
    raise SystemExit(main())
