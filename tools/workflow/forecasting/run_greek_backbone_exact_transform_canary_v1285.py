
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

VERSION = "1.0.285"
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

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_greek_backbone_exact_transform_canary_v1285"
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


def greek_day_worker(payload):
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


def collect_v1195_input_keys(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    tree = ast.parse(text, filename=str(path))
    funcs = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }
    reachable = set()
    queue = ["surface_from_rows"]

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

    keys = set()
    for name in reachable:
        node = funcs[name]
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                if (
                    isinstance(child.func, ast.Attribute)
                    and child.func.attr == "get"
                    and child.args
                    and isinstance(child.args[0], ast.Constant)
                    and isinstance(child.args[0].value, str)
                ):
                    keys.add(child.args[0].value)
            if isinstance(child, ast.Subscript):
                sl = child.slice
                if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                    keys.add(sl.value)

    return {
        "reachable_functions": sorted(reachable),
        "keys": sorted(keys),
    }


def extract_v1120_target_snippets(path: Path, targets: list[str]) -> dict[str, list[str]]:
    lines = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    ).splitlines()
    out = {}
    for target in targets:
        hits = []
        for idx, line in enumerate(lines):
            if target.lower() in line.lower():
                lo = max(0, idx - 4)
                hi = min(len(lines), idx + 5)
                hits.append(
                    "\n".join(
                        f"{j+1:05d}: {lines[j]}"
                        for j in range(lo, hi)
                    )
                )
        out[target] = hits[:20]
    return out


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


def evaluate_direct_path(target, raw_path, pairs, limit=None):
    compared = equal = 0
    n = len(pairs) if limit is None else min(limit, len(pairs))
    for merged, raw, _ in pairs[:n]:
        if target not in merged or raw_path not in raw:
            continue
        a = merged.get(target)
        b = raw.get(raw_path)
        if a is None and b is None:
            continue
        compared += 1
        if values_equal(a, b):
            equal += 1
    return {
        "kind": "direct_path",
        "raw_path": raw_path,
        "compared": compared,
        "equal": equal,
        "ratio": equal / compared if compared else 0.0,
    }


def evaluate_scaled_numeric(target, raw_path, scale, offset, pairs, limit=None):
    compared = equal = 0
    n = len(pairs) if limit is None else min(limit, len(pairs))
    for merged, raw, _ in pairs[:n]:
        if target not in merged or raw_path not in raw:
            continue
        y = numeric(merged.get(target))
        x = numeric(raw.get(raw_path))
        if y is None or x is None:
            continue
        compared += 1
        candidate = x * scale + offset
        if abs(y - candidate) <= NUM_TOL:
            equal += 1
    return {
        "kind": "scaled_numeric",
        "raw_path": raw_path,
        "scale": scale,
        "offset": offset,
        "compared": compared,
        "equal": equal,
        "ratio": equal / compared if compared else 0.0,
    }


def evaluate_categorical_map(target, raw_path, pairs):
    mapping_counts = defaultdict(Counter)
    compared = 0
    for merged, raw, _ in pairs:
        if target not in merged or raw_path not in raw:
            continue
        tv = merged.get(target)
        rv = raw.get(raw_path)
        if tv is None or rv is None:
            continue
        compared += 1
        mapping_counts[str(rv)][str(tv)] += 1

    mapping = {}
    deterministic = 0
    for raw_value, counts in mapping_counts.items():
        best, count = counts.most_common(1)[0]
        mapping[raw_value] = best
        deterministic += count

    return {
        "kind": "categorical_map",
        "raw_path": raw_path,
        "mapping": mapping,
        "compared": compared,
        "equal": deterministic,
        "ratio": deterministic / compared if compared else 0.0,
        "raw_cardinality": len(mapping_counts),
    }


def occ_candidates(key: tuple[Any, ...]) -> dict[str, str]:
    symbol, expiration, strike, side = key
    d = date.fromisoformat(expiration)
    strike_int = int(round(float(strike) * 1000))
    body = f"{d:%y%m%d}{side}{strike_int:08d}"
    return {
        "occ_padded": f"{symbol:<6}{body}",
        "occ_compact": f"{symbol}{body}",
        "occ_padded_nospace": f"{symbol:<6}{body}".replace(" ", ""),
    }


def evaluate_occ(target, variant, pairs):
    compared = equal = 0
    for merged, raw, key in pairs:
        if target not in merged:
            continue
        tv = merged.get(target)
        if tv in (None, ""):
            continue
        compared += 1
        if str(tv) == occ_candidates(key)[variant]:
            equal += 1
    return {
        "kind": "occ_formula",
        "variant": variant,
        "compared": compared,
        "equal": equal,
        "ratio": equal / compared if compared else 0.0,
    }


def evaluate_dte_formula(target, pairs):
    compared = equal = 0
    qd = date.fromisoformat(DAY)
    for merged, raw, key in pairs:
        if target not in merged:
            continue
        y = numeric(merged.get(target))
        if y is None:
            continue
        candidate = (date.fromisoformat(key[1]) - qd).days
        compared += 1
        if abs(y - candidate) <= NUM_TOL:
            equal += 1
    return {
        "kind": "dte_calendar_formula",
        "compared": compared,
        "equal": equal,
        "ratio": equal / compared if compared else 0.0,
    }


def discover_transform(target, pairs, raw_paths):
    probes = []

    for raw_path in raw_paths:
        rec = evaluate_direct_path(
            target,
            raw_path,
            pairs,
            limit=20000,
        )
        if rec["compared"] >= 100:
            probes.append(rec)

    merged_numeric = any(
        numeric(merged.get(target)) is not None
        for merged, _, _ in pairs[:1000]
        if target in merged
    )

    if merged_numeric:
        for raw_path in raw_paths:
            for scale in (1.0, 0.01, 100.0, 0.001, 1000.0):
                rec = evaluate_scaled_numeric(
                    target,
                    raw_path,
                    scale,
                    0.0,
                    pairs,
                    limit=20000,
                )
                if rec["compared"] >= 100:
                    probes.append(rec)

    for raw_path in raw_paths:
        rec = evaluate_categorical_map(
            target,
            raw_path,
            pairs,
        )
        if rec["compared"] >= 100 and rec["raw_cardinality"] <= 10000:
            probes.append(rec)

    if target == "dte":
        probes.append(evaluate_dte_formula(target, pairs))

    if target == "contract_id":
        for variant in ("occ_padded", "occ_compact", "occ_padded_nospace"):
            probes.append(evaluate_occ(target, variant, pairs))

    probes.sort(
        key=lambda rec: (
            rec.get("ratio", 0.0),
            rec.get("compared", 0),
            1 if rec.get("kind") == "direct_path" else 0,
        ),
        reverse=True,
    )

    validated = []

    for rec in probes[:30]:
        kind = rec["kind"]

        if kind == "direct_path":
            full = evaluate_direct_path(
                target,
                rec["raw_path"],
                pairs,
                limit=None,
            )
        elif kind == "scaled_numeric":
            full = evaluate_scaled_numeric(
                target,
                rec["raw_path"],
                rec["scale"],
                rec["offset"],
                pairs,
                limit=None,
            )
        elif kind == "categorical_map":
            full = evaluate_categorical_map(
                target,
                rec["raw_path"],
                pairs,
            )
        else:
            full = rec

        validated.append(full)

    validated.sort(
        key=lambda rec: (
            rec.get("ratio", 0.0),
            rec.get("compared", 0),
            1 if rec.get("kind") == "direct_path" else 0,
        ),
        reverse=True,
    )

    best = validated[0] if validated else None

    if (
        best is not None
        and best.get("ratio", 0.0) >= 0.99999
        and best.get("compared", 0) >= int(len(pairs) * 0.95)
    ):
        return best, validated[:20]

    return None, validated[:20]


def apply_transform(transform, raw_flat, key):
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
        return occ_candidates(key)[transform["variant"]]

    raise RuntimeError(f"unsupported transform: {transform}")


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    authority = repo / AUTHORITY_REL
    v1120_path = repo / V1120_REL
    v1195_path = repo / V1195_REL
    merged_path = repo / V192_CHAIN_REL
    reference_path = repo / V1281_REFERENCE_REL

    for label, path, is_dir in (
        ("authority", authority, True),
        ("v1120", v1120_path, False),
        ("v1195", v1195_path, False),
        ("accepted merged July10", merged_path, False),
        ("accepted v1281 surface", reference_path, False),
    ):
        ok = path.is_dir() if is_dir else path.is_file()
        if not ok:
            raise RuntimeError(f"missing {label}: {path}")

    merged_rows = read_jsonl(merged_path)
    reference_rows = read_jsonl(reference_path)

    if len(merged_rows) != 174036:
        raise RuntimeError(
            f"accepted merged row count != 174036: {len(merged_rows)}"
        )

    reference = {
        row_symbol(row): row
        for row in reference_rows
        if row_symbol(row)
    }

    if len(reference) != 193:
        raise RuntimeError(
            f"reference surface != 193 symbols: {len(reference)}"
        )

    greek_root = authority / "normalized" / "greeks_eod"
    sample = greek_root / "symbol=SPY" / "year=2026" / "q=3.ndjson.zst"
    date_path = discover_date_path(sample)
    symbols = sorted(reference)

    print("--- Greek-backbone exact transform canary v1.0.285 ---")
    print(f"repository root:              {repo}")
    print(f"decision date:                {DAY}")
    print(f"accepted merged rows:         {len(merged_rows)}")
    print(f"accepted surface symbols:     {len(reference)}")
    print(f"Greek files:                  {len(symbols)}")
    print(f"Greek date path:              {'.'.join(date_path)}")
    print("source mutation:              NO")
    print()

    started = time.perf_counter()

    tasks = [
        (
            str(
                greek_root
                / f"symbol={symbol}"
                / "year=2026"
                / "q=3.ndjson.zst"
            ),
            list(date_path),
        )
        for symbol in symbols
    ]

    greek_by_symbol = {}
    errors = []

    ctx = mp.get_context("spawn")

    with ctx.Pool(processes=max(1, min(args.workers, 16))) as pool:
        for idx, (symbol, rows, error) in enumerate(
            pool.imap_unordered(greek_day_worker, tasks, chunksize=1),
            start=1,
        ):
            if error:
                errors.append((symbol, error))
            else:
                greek_by_symbol[symbol] = rows

            if idx % 20 == 0 or idx == len(tasks):
                print(
                    f"Greek read: {idx:03d}/{len(tasks)} "
                    f"rows={sum(len(v) for v in greek_by_symbol.values())} "
                    f"errors={len(errors)}",
                    flush=True,
                )

    if errors:
        raise RuntimeError(f"Greek read errors: {errors[:10]}")

    greek_rows = [
        row
        for symbol in sorted(greek_by_symbol)
        for row in greek_by_symbol[symbol]
    ]

    if len(greek_rows) != 174036:
        raise RuntimeError(
            f"Greek July10 rows != accepted 174036: {len(greek_rows)}"
        )

    merged_index = {}
    greek_index = {}

    for row in merged_rows:
        k = identity(row)
        if k is not None:
            merged_index[k] = flatten_paths(row)

    for row in greek_rows:
        k = identity(row)
        if k is not None:
            greek_index[k] = flatten_paths(row)

    common = sorted(set(merged_index) & set(greek_index))

    if len(common) != 174036:
        raise RuntimeError(
            f"contract identity coverage no longer exact: {len(common)}/174036"
        )

    pairs = [
        (merged_index[k], greek_index[k], k)
        for k in common
    ]

    contract = collect_v1195_input_keys(v1195_path)
    merged_keys = set()

    for merged, _, _ in pairs[:5000]:
        merged_keys.update(merged.keys())

    required_keys = sorted(
        key for key in contract["keys"]
        if key in merged_keys
    )

    print("--- accepted v1195 consumed row keys ---")
    print(f"reachable functions:          {contract['reachable_functions']}")
    print(f"consumed merged keys:         {required_keys}")
    print()

    raw_paths = sorted(
        {
            key
            for _, raw, _ in pairs[:5000]
            for key in raw.keys()
            if key != "__file_symbol"
        }
    )

    transforms = {}
    diagnostics = {}
    unresolved = []

    for target in required_keys:
        print(f"discover transform:           {target}", flush=True)

        transform, probes = discover_transform(
            target,
            pairs,
            raw_paths,
        )

        diagnostics[target] = probes

        if transform is None:
            unresolved.append(target)
            print("  result: UNRESOLVED", flush=True)
        else:
            transforms[target] = transform
            print(
                f"  result: {transform['kind']} "
                f"ratio={transform.get('ratio')} "
                f"compared={transform.get('compared')} "
                f"detail={transform}",
                flush=True,
            )

    snippets = extract_v1120_target_snippets(
        v1120_path,
        required_keys,
    )

    print()
    print("--- exact transform contract ---")
    print(f"resolved:                     {len(transforms)}/{len(required_keys)}")
    print(f"unresolved:                   {unresolved}")

    projected_by_symbol = defaultdict(list)

    if not unresolved:
        for symbol, raw_rows in greek_by_symbol.items():
            for raw_row in raw_rows:
                k = identity(raw_row)

                if k is None:
                    continue

                flat = flatten_paths(raw_row)
                projected = dict(raw_row)
                projected.setdefault("symbol", symbol)

                for target, transform in transforms.items():
                    projected[target] = apply_transform(
                        transform,
                        flat,
                        k,
                    )

                projected_by_symbol[symbol].append(projected)

    v1195 = load_module(
        "sf_v1195_exact_transform_canary",
        v1195_path,
    )

    candidate = {}
    generation_errors = {}

    if not unresolved:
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

    if unresolved:
        blockers.append(
            f"unresolved_v1195_consumed_fields:{unresolved}"
        )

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
        decision = "GREEK_BACKBONE_EXACT_TRANSFORM_SURFACE_PARITY_PROVEN"
        conclusion = (
            "All v1195-consumed merged-row fields are exactly recoverable from "
            "the one-to-one normalized Greek contract backbone using validated "
            "direct/derived transforms, and the unchanged accepted v1195 surface "
            "logic reproduces all 193 July10 surfaces with zero mismatches. "
            "The full historical surface rebuild can therefore use one-pass "
            "Greek symbol-quarter reads with zero quote/OI reads and zero "
            "merge_symbol calls."
        )
        next_gate = (
            "BUILD_QUARTER_NATIVE_GREEK_BACKBONE_FULL_SURFACE_TARGET_REBUILD"
        )
    else:
        ready = False
        decision = "GREEK_BACKBONE_EXACT_TRANSFORM_SURFACE_PARITY_NOT_PROVEN"
        conclusion = (
            "The one-to-one Greek backbone remains proven. Only the specifically "
            "reported unresolved merged fields require further source enrichment. "
            "Use the v1120 source snippets and transform diagnostics to add only "
            "the necessary quote/OI fields; do not revert to the 250k-call architecture."
        )
        next_gate = (
            "ADD_ONLY_UNRESOLVED_FIELD_ENRICHMENT_TO_QUARTER_NATIVE_BACKBONE"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    transform_contract_path = (
        out_dir
        / "Greek_backbone_exact_transform_contract_v1285.json"
    )

    transform_contract_path.write_text(
        json.dumps(
            {
                "runtime_version": VERSION,
                "decision_date": DAY,
                "consumed_keys": required_keys,
                "transforms": transforms,
                "unresolved": unresolved,
                "v1120_source_snippets": snippets,
            },
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    candidate_path = (
        out_dir
        / "Greek_backbone_exact_transform_surface_candidate_v1285.jsonl"
    )

    with candidate_path.open("w", encoding="utf-8", newline="\n") as fh:
        for symbol in sorted(candidate):
            fh.write(
                json.dumps(candidate[symbol], sort_keys=True, default=str)
                + "\n"
            )

    runtime = time.perf_counter() - started

    summary = {
        "artifact_type": "signalforge_Greek_backbone_exact_transform_canary_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "decision_date": DAY,
        "accepted_merged_rows": len(merged_rows),
        "Greek_rows": len(greek_rows),
        "common_contract_identities": len(common),
        "identity_coverage": len(common) / len(merged_rows),
        "v1195_consumed_keys": required_keys,
        "resolved_transform_count": len(transforms),
        "transforms": transforms,
        "unresolved_consumed_keys": unresolved,
        "comparison": comparison,
        "generation_error_count": len(generation_errors),
        "generation_errors": generation_errors,
        "runtime_seconds": runtime,
        "Greek_file_count": len(tasks),
        "quote_files_read": 0,
        "open_interest_files_read": 0,
        "merge_symbol_call_count": 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "transform_diagnostics": diagnostics,
        "v1120_source_snippets": snippets,
    }

    summary_path = (
        out_dir
        / "Greek_backbone_exact_transform_canary_summary_v1285.json"
    )
    evidence_path = (
        out_dir
        / "Greek_backbone_exact_transform_canary_evidence_v1285.json"
    )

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
    print(f"accepted_merged_rows:         {len(merged_rows)}")
    print(f"Greek_rows:                   {len(greek_rows)}")
    print(f"common_contract_identities:   {len(common)}")
    print(f"identity_coverage:            {len(common)/len(merged_rows):.6f}")
    print(f"v1195_consumed_keys:          {required_keys}")
    print(f"resolved_transform_count:     {len(transforms)}/{len(required_keys)}")
    print(f"unresolved_consumed_keys:     {unresolved}")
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
    print(f"runtime_seconds:              {runtime:.3f}")
    print("quote_files_read:             0")
    print("open_interest_files_read:     0")
    print("merge_symbol_call_count:      0")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"transform_contract:           {transform_contract_path}")
    print(f"candidate:                    {candidate_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
