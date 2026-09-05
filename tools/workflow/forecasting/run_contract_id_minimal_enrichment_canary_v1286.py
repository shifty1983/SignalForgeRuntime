
from __future__ import annotations

import argparse
import ast
import importlib.util
import inspect
import io
import json
import math
import multiprocessing as mp
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.286"
DAY = "2026-07-10"
NUM_TOL = 1e-12

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_normalized/options_data/"
    "thetadata_option_normalized_authority_v1576"
)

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

V1281_REFERENCE_REL = Path(
    "artifacts/current_run/04_q3_normalized_authority_surface_canary_v1281/"
    "q3_july10_normalized_authority_surface_canary_v1281.jsonl"
)

V1285_TRANSFORM_REL = Path(
    "artifacts/current_run/04_greek_backbone_exact_transform_canary_v1285/"
    "Greek_backbone_exact_transform_contract_v1285.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_contract_id_minimal_enrichment_canary_v1286"
)

PHYSICAL_TOKENS = (
    "atm", "skew", "term", "iv", "vol", "expiry", "expiration",
    "dte", "delta", "contract", "strike", "call", "put", "near", "far",
)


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


def normalize_day(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        v = int(value)
        if 20000101 <= v <= 20991231:
            s = str(v)
            try:
                return date(int(s[:4]), int(s[4:6]), int(s[6:8])).isoformat()
            except Exception:
                return None
        return None
    s = str(value).strip()
    if len(s) >= 10:
        try:
            return date.fromisoformat(s[:10]).isoformat()
        except Exception:
            pass
    m = re.match(r"^(20\d{2})([01]\d)([0-3]\d)(?:\D|$)", s)
    if m:
        try:
            return date(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
            ).isoformat()
        except Exception:
            pass
    return None


def scalar_paths(obj: Any, prefix: tuple[str, ...] = ()):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from scalar_paths(value, prefix + (str(key),))
    elif isinstance(obj, list):
        return
    else:
        yield prefix, obj


def flatten_paths(row: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for path, value in scalar_paths(row):
        if path:
            out[".".join(path)] = value
    for key, value in row.items():
        if not isinstance(value, (dict, list)):
            out.setdefault(str(key), value)
    return out


def get_path(obj: Any, path: tuple[str, ...]):
    cur = obj
    for part in path:
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def discover_date_path(path: Path) -> tuple[str, ...]:
    scores = Counter()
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
                d = normalize_day(value)
                if d is None:
                    continue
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
                if score:
                    scores[(p, score)] += 1
            if parsed >= 100:
                break
    if not scores:
        raise RuntimeError(f"no date path discovered in {path}")
    ranked = sorted(
        scores.items(),
        key=lambda kv: (kv[0][1], kv[1]),
        reverse=True,
    )
    return ranked[0][0][0]


def day_rows_worker(payload):
    path_text, date_path = payload
    path = Path(path_text)
    symbol = None
    for part in path.parts:
        if part.startswith("symbol="):
            symbol = part.split("=", 1)[1].upper()
            break
    rows = []
    try:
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
                if normalize_day(get_path(obj, tuple(date_path))) == DAY:
                    obj["__file_symbol"] = symbol
                    rows.append(obj)
        return symbol, rows, None
    except Exception as exc:
        return symbol, [], f"{type(exc).__name__}:{exc}"


def row_symbol(row: dict[str, Any]) -> str | None:
    for key in ("symbol", "underlying_symbol", "underlying", "ticker", "__file_symbol"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip().upper()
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


def norm_side(value: Any) -> str | None:
    if value in (None, ""):
        return None
    s = str(value).strip().upper()
    if s in ("C", "CALL", "CALLS", "1"):
        return "C"
    if s in ("P", "PUT", "PUTS", "-1"):
        return "P"
    if "CALL" in s:
        return "C"
    if "PUT" in s:
        return "P"
    return None


def norm_strike(value: Any) -> float | None:
    try:
        x = float(value)
        if math.isfinite(x):
            return round(x, 8)
    except Exception:
        pass
    return None


def identity_fields(row: dict[str, Any]) -> dict[str, Any]:
    flat = flatten_paths(row)
    expiration = None
    strike = None
    side = None

    for key, value in flat.items():
        low = key.lower()
        if expiration is None and "expir" in low:
            d = normalize_day(value)
            if d is not None:
                expiration = d
        if strike is None and "strike" in low:
            x = norm_strike(value)
            if x is not None:
                strike = x
        if side is None and any(
            token in low
            for token in ("option_type", "right", "call_put", "put_call")
        ):
            s = norm_side(value)
            if s is not None:
                side = s

    return {
        "symbol": row_symbol(row),
        "expiration": expiration,
        "strike": strike,
        "side": side,
    }


def identity(row: dict[str, Any]) -> tuple[Any, ...] | None:
    f = identity_fields(row)
    if (
        f["symbol"] is None
        or f["expiration"] is None
        or f["strike"] is None
        or f["side"] is None
    ):
        return None
    return (
        f["symbol"],
        f["expiration"],
        f["strike"],
        f["side"],
    )


def values_equal(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True
    try:
        fa = float(a)
        fb = float(b)
        if math.isfinite(fa) and math.isfinite(fb):
            return abs(fa - fb) <= NUM_TOL
    except Exception:
        pass
    return a == b


def numeric(value: Any) -> float | None:
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except Exception:
        return None


def apply_transform(transform: dict[str, Any], raw_flat: dict[str, Any], key):
    kind = transform["kind"]

    if kind == "direct_path":
        return raw_flat.get(transform["raw_path"])

    if kind == "scaled_numeric":
        x = numeric(raw_flat.get(transform["raw_path"]))
        if x is None:
            return None
        return x * transform["scale"] + transform["offset"]

    if kind == "categorical_map":
        rv = raw_flat.get(transform["raw_path"])
        if rv is None:
            return None
        return transform["mapping"].get(str(rv))

    if kind == "dte_calendar_formula":
        return (
            date.fromisoformat(key[1])
            - date.fromisoformat(DAY)
        ).days

    if kind == "occ_formula":
        symbol, expiration, strike, side = key
        d = date.fromisoformat(expiration)
        strike_int = int(round(float(strike) * 1000))
        body = f"{d:%y%m%d}{side}{strike_int:08d}"
        variant = transform["variant"]
        if variant == "occ_padded":
            return f"{symbol:<6}{body}"
        if variant == "occ_compact":
            return f"{symbol}{body}"
        if variant == "occ_padded_nospace":
            return f"{symbol:<6}{body}".replace(" ", "")

    raise RuntimeError(f"unsupported v1285 transform: {transform}")


def source_closure_snippets(path: Path, needle: str) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    lines = text.splitlines()
    tree = ast.parse(text, filename=str(path))

    funcs = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }

    reachable = set()
    queue = ["merge_symbol"]

    while queue:
        name = queue.pop()
        if name in reachable or name not in funcs:
            continue
        reachable.add(name)
        node = funcs[name]

        for child in ast.walk(node):
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Name):
                if child.func.id in funcs and child.func.id not in reachable:
                    queue.append(child.func.id)

    snippets = []

    for name in sorted(reachable):
        node = funcs[name]
        lo = node.lineno - 1
        hi = getattr(node, "end_lineno", node.lineno)

        for idx in range(lo, min(hi, len(lines))):
            if needle.lower() in lines[idx].lower():
                a = max(lo, idx - 6)
                b = min(hi, idx + 7)
                snippets.append(
                    {
                        "function": name,
                        "hit_line": idx + 1,
                        "source": "\n".join(
                            f"{j+1:05d}: {lines[j]}"
                            for j in range(a, b)
                        ),
                    }
                )

    return {
        "reachable_functions": sorted(reachable),
        "snippets": snippets,
    }


def direct_contract_path(
    merged_index: dict[tuple[Any, ...], dict[str, Any]],
    source_index: dict[tuple[Any, ...], dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    common = sorted(set(merged_index) & set(source_index))

    if not common:
        return None, []

    candidate_paths = set()
    for key in common[:5000]:
        candidate_paths.update(source_index[key].keys())

    rankings = []

    for path in sorted(candidate_paths):
        compared = 0
        equal = 0

        for key in common:
            merged = merged_index[key]
            source = source_index[key]

            if "contract_id" not in merged or path not in source:
                continue

            target = merged["contract_id"]
            value = source[path]

            if target is None and value is None:
                continue

            compared += 1

            if str(target) == str(value):
                equal += 1

        if compared:
            rankings.append(
                {
                    "path": path,
                    "compared": compared,
                    "equal": equal,
                    "ratio": equal / compared,
                }
            )

    rankings.sort(
        key=lambda rec: (rec["ratio"], rec["compared"]),
        reverse=True,
    )

    best = rankings[0] if rankings else None

    if (
        best is not None
        and best["ratio"] >= 0.99999
        and best["compared"] >= int(len(merged_index) * 0.95)
    ):
        return best, rankings[:30]

    return None, rankings[:30]


def make_index(rows: list[dict[str, Any]]) -> tuple[dict[tuple[Any, ...], dict[str, Any]], int]:
    out = {}
    duplicates = 0

    for row in rows:
        key = identity(row)
        if key is None:
            continue

        flat = flatten_paths(row)

        if key in out:
            duplicates += 1
        else:
            out[key] = flat

    return out, duplicates


def call_surface(fn, rows, symbol):
    sig = inspect.signature(fn)
    kwargs = {}
    unknown = []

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
        elif low in ("day", "date", "quote_date", "decision_date", "as_of"):
            kwargs[name] = DAY
        elif param.default is inspect._empty:
            unknown.append(name)

    if unknown:
        raise RuntimeError(
            f"unmapped required surface_from_rows params {unknown}; signature={sig}"
        )

    return fn(**kwargs)


def extract_surface(value, symbol):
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


def flatten_surface(obj, prefix=()):
    out = {}

    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten_surface(v, prefix + (str(k),)))
    elif isinstance(obj, list):
        out[prefix] = obj
    else:
        out[prefix] = obj

    return out


def physical(path):
    text = ".".join(path).lower()
    return any(token in text for token in PHYSICAL_TOKENS)


def compare_surfaces(candidate, reference):
    mismatch_total = 0
    exact_symbols = 0
    common_paths = Counter()
    mismatch_paths = Counter()

    for symbol in sorted(set(candidate) & set(reference)):
        cf = flatten_surface(candidate[symbol])
        rf = flatten_surface(reference[symbol])
        common = [p for p in set(cf) & set(rf) if physical(p)]
        mismatches = 0

        for p in common:
            common_paths[".".join(p)] += 1

            if not values_equal(cf[p], rf[p]):
                mismatch_total += 1
                mismatches += 1
                mismatch_paths[".".join(p)] += 1

        if common and mismatches == 0:
            exact_symbols += 1

    names = list(common_paths)

    return {
        "candidate_symbol_count": len(candidate),
        "reference_symbol_count": len(reference),
        "missing_candidate_symbols": sorted(set(reference) - set(candidate)),
        "extra_candidate_symbols": sorted(set(candidate) - set(reference)),
        "physical_mismatch_count": mismatch_total,
        "exact_physical_symbol_count": exact_symbols,
        "common_physical_path_counts": common_paths.most_common(100),
        "mismatch_path_counts": mismatch_paths.most_common(100),
        "physical_categories_present": {
            "atm": any("atm" in x.lower() for x in names),
            "skew": any("skew" in x.lower() for x in names),
            "term": any("term" in x.lower() for x in names),
        },
    }


def read_dataset_day(
    root: Path,
    dataset: str,
    symbols: list[str],
    workers: int,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    sample = (
        root
        / dataset
        / "symbol=SPY"
        / "year=2026"
        / "q=3.ndjson.zst"
    )

    if not sample.is_file():
        raise RuntimeError(f"missing {dataset} sample: {sample}")

    date_path = discover_date_path(sample)

    tasks = [
        (
            str(
                root
                / dataset
                / f"symbol={symbol}"
                / "year=2026"
                / "q=3.ndjson.zst"
            ),
            list(date_path),
        )
        for symbol in symbols
    ]

    out = {}
    errors = []

    ctx = mp.get_context("spawn")

    with ctx.Pool(
        processes=max(1, min(workers, 16))
    ) as pool:
        for idx, (symbol, rows, error) in enumerate(
            pool.imap_unordered(
                day_rows_worker,
                tasks,
                chunksize=1,
            ),
            start=1,
        ):
            if error:
                errors.append((symbol, error))
            else:
                out[symbol] = rows

            if idx % 20 == 0 or idx == len(tasks):
                print(
                    f"{dataset}: {idx:03d}/{len(tasks)} "
                    f"rows={sum(len(v) for v in out.values())} "
                    f"errors={len(errors)}",
                    flush=True,
                )

    if errors:
        raise RuntimeError(f"{dataset} read errors: {errors[:10]}")

    return out, {
        "dataset": dataset,
        "file_count": len(tasks),
        "date_path": list(date_path),
        "row_count": sum(len(v) for v in out.values()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    authority = repo / AUTHORITY_REL
    normalized = authority / "normalized"
    v1120_path = repo / V1120_REL
    v1195_path = repo / V1195_REL
    merged_path = repo / V192_CHAIN_REL
    reference_path = repo / V1281_REFERENCE_REL
    transform_path = repo / V1285_TRANSFORM_REL

    for label, path, is_dir in (
        ("authority", authority, True),
        ("v1120", v1120_path, False),
        ("v1195", v1195_path, False),
        ("merged July10", merged_path, False),
        ("surface reference", reference_path, False),
        ("v1285 transform contract", transform_path, False),
    ):
        ok = path.is_dir() if is_dir else path.is_file()
        if not ok:
            raise RuntimeError(f"missing {label}: {path}")

    transform_contract = json.loads(
        transform_path.read_text(encoding="utf-8")
    )

    unresolved = transform_contract.get("unresolved", [])

    if unresolved != ["contract_id"]:
        raise RuntimeError(
            "v1286 expects exactly contract_id unresolved from v1285; "
            f"found {unresolved}"
        )

    transforms = dict(transform_contract.get("transforms") or {})

    merged_rows = read_jsonl(merged_path)
    reference_rows = read_jsonl(reference_path)

    if len(merged_rows) != 174036:
        raise RuntimeError(
            f"merged July10 row count != 174036: {len(merged_rows)}"
        )

    reference = {
        row_symbol(row): row
        for row in reference_rows
        if row_symbol(row)
    }

    if len(reference) != 193:
        raise RuntimeError(
            f"surface reference != 193 symbols: {len(reference)}"
        )

    symbols = sorted(reference)
    merged_index, merged_duplicates = make_index(merged_rows)

    if len(merged_index) != 174036:
        raise RuntimeError(
            f"merged identity index != 174036: {len(merged_index)}"
        )

    print("--- contract_id minimal enrichment canary v1.0.286 ---")
    print(f"repository root:              {repo}")
    print(f"decision date:                {DAY}")
    print(f"merged contract identities:   {len(merged_index)}")
    print(f"v1285 resolved fields:        {sorted(transforms)}")
    print(f"remaining field:              contract_id")
    print("source mutation:              NO")
    print()

    snippets = source_closure_snippets(
        v1120_path,
        "contract_id",
    )

    print("--- v1120 contract_id source provenance ---")
    print(f"reachable merge functions:    {snippets['reachable_functions']}")
    print(f"contract_id source hits:      {len(snippets['snippets'])}")

    for hit in snippets["snippets"][:8]:
        print(f"[{hit['function']} @ {hit['hit_line']}]")
        print(hit["source"])

    print()

    started = time.perf_counter()

    # Greek backbone is always required.
    greek_by_symbol, greek_meta = read_dataset_day(
        normalized,
        "greeks_eod",
        symbols,
        args.workers,
    )

    greek_rows = [
        row
        for symbol in symbols
        for row in greek_by_symbol.get(symbol, [])
    ]

    if len(greek_rows) != 174036:
        raise RuntimeError(
            f"Greek row count != 174036: {len(greek_rows)}"
        )

    greek_index, greek_duplicates = make_index(greek_rows)

    if set(greek_index) != set(merged_index):
        raise RuntimeError(
            "Greek identity universe no longer exactly equals merged identity universe"
        )

    enrichment_source = None
    enrichment_path = None
    enrichment_index = None
    enrichment_meta = None
    path_rankings = {}
    datasets_read = ["greeks_eod"]

    # Prefer quote: contract identity commonly originates there.
    for dataset in ("at_time_quote", "open_interest"):
        print()
        print(f"--- test {dataset} contract_id provenance ---")

        by_symbol, meta = read_dataset_day(
            normalized,
            dataset,
            symbols,
            args.workers,
        )

        datasets_read.append(dataset)

        rows = [
            row
            for symbol in symbols
            for row in by_symbol.get(symbol, [])
        ]

        source_index, source_duplicates = make_index(rows)

        coverage = (
            len(set(source_index) & set(merged_index))
            / len(merged_index)
        )

        best, rankings = direct_contract_path(
            merged_index,
            source_index,
        )

        path_rankings[dataset] = {
            "row_count": len(rows),
            "identity_count": len(source_index),
            "identity_coverage": coverage,
            "duplicate_identity_count": source_duplicates,
            "best_paths": rankings,
        }

        print(f"rows:                         {len(rows)}")
        print(f"identity coverage:            {coverage:.6f}")
        print(f"best contract path:           {best}")

        if best is not None and coverage >= 0.99999:
            enrichment_source = dataset
            enrichment_path = best
            enrichment_index = source_index
            enrichment_meta = meta
            break

    candidate = {}
    generation_errors = {}

    if enrichment_source is not None:
        v1195 = load_module(
            "sf_v1195_contract_enrichment_canary",
            v1195_path,
        )

        projected_by_symbol = defaultdict(list)

        for symbol in symbols:
            for raw_row in greek_by_symbol[symbol]:
                key = identity(raw_row)
                if key is None:
                    continue

                raw_flat = flatten_paths(raw_row)
                projected = dict(raw_row)
                projected.setdefault("symbol", symbol)

                for target, transform in transforms.items():
                    projected[target] = apply_transform(
                        transform,
                        raw_flat,
                        key,
                    )

                source_flat = enrichment_index.get(key)

                if source_flat is None:
                    continue

                projected["contract_id"] = source_flat.get(
                    enrichment_path["path"]
                )

                projected_by_symbol[symbol].append(projected)

        for idx, symbol in enumerate(symbols, start=1):
            try:
                value = call_surface(
                    v1195.surface_from_rows,
                    projected_by_symbol[symbol],
                    symbol,
                )
                surface = extract_surface(value, symbol)

                if surface is None:
                    generation_errors[symbol] = (
                        "surface_from_rows returned no extractable surface"
                    )
                else:
                    candidate[symbol] = surface

            except Exception as exc:
                generation_errors[symbol] = f"{type(exc).__name__}:{exc}"

            if idx % 25 == 0 or idx == len(symbols):
                print(
                    f"surface: {idx:03d}/{len(symbols)} "
                    f"ready={len(candidate)} errors={len(generation_errors)}",
                    flush=True,
                )

    comparison = compare_surfaces(candidate, reference)

    blockers = []

    if enrichment_source is None:
        blockers.append("contract_id_not_proven_in_quote_or_open_interest")

    if enrichment_source is not None:
        if generation_errors:
            blockers.append(
                f"surface_generation_errors:{len(generation_errors)}"
            )

        if len(candidate) != 193:
            blockers.append(
                f"candidate_surface_symbols_not_193:{len(candidate)}"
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
        decision = "CONTRACT_ID_MINIMAL_ENRICHMENT_EXACT_SURFACE_PARITY_PROVEN"

        if enrichment_source == "at_time_quote":
            full_file_count = 4246 * 2
        else:
            full_file_count = 4246 * 2

        conclusion = (
            f"contract_id is exactly supplied by normalized {enrichment_source} "
            f"field {enrichment_path['path']} across the July10 accepted contract "
            "universe. Combining only that field with the v1285 Greek transforms "
            "reproduces all 193 accepted physical surfaces exactly. The historical "
            "rebuild can therefore use quarter-native Greek backbone plus one "
            f"{enrichment_source} enrichment stream, with no date-symbol merge_symbol calls."
        )
        next_gate = (
            "BUILD_QUARTER_NATIVE_MINIMAL_ENRICHMENT_FULL_SURFACE_TARGET_REBUILD"
        )
    else:
        ready = False
        decision = "CONTRACT_ID_MINIMAL_ENRICHMENT_NOT_YET_PROVEN"
        full_file_count = None
        conclusion = (
            "The one-to-one Greek backbone and six exact transforms remain valid. "
            "Only contract_id provenance remains. Use the captured v1120 source "
            "closure and per-source path rankings to implement its exact construction "
            "rather than reverting to the historical date-symbol merge architecture."
        )
        next_gate = "IMPLEMENT_EXACT_V1120_CONTRACT_ID_CONSTRUCTION_ONLY"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    candidate_path = (
        out_dir
        / "contract_id_minimal_enrichment_surface_candidate_v1286.jsonl"
    )

    with candidate_path.open("w", encoding="utf-8", newline="\n") as fh:
        for symbol in sorted(candidate):
            fh.write(
                json.dumps(candidate[symbol], sort_keys=True, default=str)
                + "\n"
            )

    runtime = time.perf_counter() - started

    summary = {
        "artifact_type": "signalforge_contract_id_minimal_enrichment_canary_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "decision_date": DAY,
        "Greek_identity_count": len(greek_index),
        "merged_identity_count": len(merged_index),
        "identity_coverage": (
            len(set(greek_index) & set(merged_index))
            / len(merged_index)
        ),
        "v1285_transforms": transforms,
        "contract_id_enrichment_source": enrichment_source,
        "contract_id_enrichment_path": enrichment_path,
        "datasets_read": datasets_read,
        "dataset_metadata": {
            "greeks_eod": greek_meta,
            **(
                {enrichment_source: enrichment_meta}
                if enrichment_source is not None
                else {}
            ),
        },
        "contract_id_path_rankings": path_rankings,
        "candidate_surface_symbol_count": len(candidate),
        "comparison": comparison,
        "generation_error_count": len(generation_errors),
        "generation_errors": generation_errors,
        "estimated_full_quarter_file_reads": full_file_count,
        "merge_symbol_call_count": 0,
        "runtime_seconds": runtime,
        "v1120_contract_id_source_closure": snippets,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    summary_path = (
        out_dir
        / "contract_id_minimal_enrichment_canary_summary_v1286.json"
    )
    evidence_path = (
        out_dir
        / "contract_id_minimal_enrichment_canary_evidence_v1286.json"
    )

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"Greek_contract_identities:    {len(greek_index)}")
    print(f"merged_contract_identities:   {len(merged_index)}")
    print(f"identity_coverage:            {len(set(greek_index)&set(merged_index))/len(merged_index):.6f}")
    print(f"contract_id_source:           {enrichment_source}")
    print(f"contract_id_path:             {enrichment_path}")
    print(f"datasets_read:                {datasets_read}")
    print(f"candidate_surface_symbols:    {len(candidate)}")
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
    print(f"merge_symbol_call_count:      0")
    print(f"estimated_full_file_reads:    {full_file_count}")
    print(f"runtime_seconds:              {runtime:.3f}")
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
