
from __future__ import annotations

import argparse
import ast
import importlib.util
import inspect
import io
import itertools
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

VERSION = "1.0.284"
DAY = "2026-07-10"
NUM_TOL = 1e-12

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_normalized/options_data/"
    "thetadata_option_normalized_authority_v1576"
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
    "04_greek_backbone_schema_projection_canary_v1284"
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
        text = io.TextIOWrapper(
            reader,
            encoding="utf-8-sig",
            errors="ignore",
        )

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
        ivalue = int(value)

        if 20000101 <= ivalue <= 20991231:
            s = str(ivalue)

            try:
                return date(
                    int(s[0:4]),
                    int(s[4:6]),
                    int(s[6:8]),
                ).isoformat()
            except Exception:
                return None

        return None

    s = str(value).strip()

    if len(s) >= 10:
        candidate = s[:10]

        try:
            return date.fromisoformat(candidate).isoformat()
        except Exception:
            pass

    m = re.match(
        r"^(20\d{2})([01]\d)([0-3]\d)(?:\D|$)",
        s,
    )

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
            yield from scalar_paths(
                value,
                prefix + (str(key),),
            )

    elif isinstance(obj, list):
        return

    else:
        yield prefix, obj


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

            for scalar_path, value in scalar_paths(obj):
                day = normalize_day(value)

                if day is None:
                    continue

                text = ".".join(scalar_path).lower()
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
                    scores[(scalar_path, score)] += 1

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

                if normalize_day(
                    get_path(
                        obj,
                        tuple(date_path),
                    )
                ) == DAY:
                    rows.append(obj)

        return {
            "symbol": symbol,
            "rows": rows,
            "error": None,
        }

    except Exception as exc:
        return {
            "symbol": symbol,
            "rows": [],
            "error": f"{type(exc).__name__}:{exc}",
        }


def row_symbol(row: dict[str, Any]) -> str | None:
    for key in (
        "symbol",
        "underlying_symbol",
        "underlying",
        "ticker",
    ):
        value = row.get(key)

        if value not in (None, ""):
            return str(value).strip().upper()

    return None


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()

            if not s:
                continue

            obj = json.loads(s)

            if isinstance(obj, dict):
                rows.append(obj)

    return rows


def flatten_top(row: dict[str, Any]) -> dict[str, Any]:
    # Preserve top-level keys. Also expose nested scalar leaves using leaf names
    # only when the leaf name is not already present at top level.
    out = dict(row)

    for path, value in scalar_paths(row):
        if not path:
            continue

        leaf = path[-1]

        if leaf not in out:
            out[leaf] = value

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


def identity_candidates(row: dict[str, Any]) -> dict[str, Any]:
    flat = flatten_top(row)

    expiration = None
    strike = None
    side = None
    contract = None

    for key, value in flat.items():
        low = str(key).lower()

        if expiration is None and (
            "expir" in low
            or low in ("expiry", "expiration")
        ):
            d = normalize_day(value)

            if d is not None:
                expiration = d

        if strike is None and "strike" in low:
            x = norm_strike(value)

            if x is not None:
                strike = x

        if side is None and (
            low in (
                "option_type",
                "right",
                "side",
                "call_put",
                "put_call",
                "cp",
            )
            or "option_type" in low
        ):
            s = norm_side(value)

            if s is not None:
                side = s

        if contract is None and (
            low in (
                "contract_id",
                "contract",
                "option_symbol",
                "occ_symbol",
            )
            or "contract_id" in low
        ):
            if value not in (None, ""):
                contract = str(value).strip()

    return {
        "expiration": expiration,
        "strike": strike,
        "side": side,
        "contract": contract,
    }


def build_identity(row: dict[str, Any]) -> tuple[Any, ...] | None:
    symbol = row_symbol(row)
    parts = identity_candidates(row)

    if symbol is None:
        # Greek files may omit symbol inside row; caller injects it.
        symbol = row.get("__file_symbol")

    if (
        symbol is None
        or parts["expiration"] is None
        or parts["strike"] is None
        or parts["side"] is None
    ):
        return None

    base = (
        str(symbol).upper(),
        parts["expiration"],
        parts["strike"],
        parts["side"],
    )

    return base


def collect_reachable_input_keys(v1195_path: Path) -> dict[str, Any]:
    text = v1195_path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(text, filename=str(v1195_path))

    funcs = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }

    roots = ("surface_from_rows",)

    reachable = set()
    queue = list(roots)

    while queue:
        name = queue.pop()

        if name in reachable:
            continue

        node = funcs.get(name)

        if node is None:
            continue

        reachable.add(name)

        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                if isinstance(child.func, ast.Name):
                    called = child.func.id

                    if called in funcs and called not in reachable:
                        queue.append(called)

    keys = set()
    usages = []

    for name in sorted(reachable):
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
                    key = child.args[0].value
                    keys.add(key)
                    usages.append(
                        {
                            "function": name,
                            "kind": "get",
                            "key": key,
                            "lineno": getattr(child, "lineno", None),
                        }
                    )

            elif isinstance(child, ast.Subscript):
                sl = child.slice

                if (
                    isinstance(sl, ast.Constant)
                    and isinstance(sl.value, str)
                ):
                    key = sl.value
                    keys.add(key)
                    usages.append(
                        {
                            "function": name,
                            "kind": "subscript",
                            "key": key,
                            "lineno": getattr(child, "lineno", None),
                        }
                    )

    return {
        "reachable_functions": sorted(reachable),
        "key_literals": sorted(keys),
        "usages": usages,
    }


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


def mapping_score(
    merged_key: str,
    raw_key: str,
    pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    limit: int = 4000,
) -> tuple[int, int, float]:
    compared = 0
    equal = 0

    for merged, raw in pairs[:limit]:
        if merged_key not in merged or raw_key not in raw:
            continue

        a = merged.get(merged_key)
        b = raw.get(raw_key)

        if a is None and b is None:
            continue

        compared += 1

        if values_equal(a, b):
            equal += 1

    ratio = (
        equal / compared
        if compared
        else 0.0
    )

    return compared, equal, ratio


def discover_projection(
    required_keys: list[str],
    pairs: list[tuple[dict[str, Any], dict[str, Any]]],
) -> tuple[dict[str, str], list[str], dict[str, Any]]:
    if not pairs:
        return {}, required_keys, {}

    merged_key_set = set()
    raw_key_set = set()

    for merged, raw in pairs[:1000]:
        merged_key_set.update(merged.keys())
        raw_key_set.update(raw.keys())

    projection = {}
    diagnostics = {}
    unmapped = []

    for key in required_keys:
        if key not in merged_key_set:
            # Literal may be an output/status key rather than input row key.
            continue

        candidates = []

        if key in raw_key_set:
            candidates.append(key)

        low = key.lower()

        for raw_key in raw_key_set:
            rlow = raw_key.lower()

            if raw_key == key:
                continue

            if (
                rlow == low
                or rlow.endswith(low)
                or low.endswith(rlow)
                or (
                    any(
                        token in low
                        for token in (
                            "expiry",
                            "expiration",
                            "strike",
                            "delta",
                            "iv",
                            "volatility",
                            "option_type",
                            "right",
                            "side",
                            "dte",
                        )
                    )
                    and any(
                        token in rlow
                        for token in (
                            "expiry",
                            "expiration",
                            "strike",
                            "delta",
                            "iv",
                            "volatility",
                            "option_type",
                            "right",
                            "side",
                            "dte",
                        )
                    )
                )
            ):
                candidates.append(raw_key)

        ranked = []

        for raw_key in sorted(set(candidates)):
            compared, equal, ratio = mapping_score(
                key,
                raw_key,
                pairs,
            )

            if compared:
                ranked.append(
                    (
                        ratio,
                        compared,
                        raw_key,
                        equal,
                    )
                )

        ranked.sort(
            reverse=True
        )

        diagnostics[key] = [
            {
                "raw_key": raw_key,
                "compared": compared,
                "equal": equal,
                "ratio": ratio,
            }
            for ratio, compared, raw_key, equal
            in ranked[:10]
        ]

        if ranked:
            ratio, compared, raw_key, equal = ranked[0]

            if ratio >= 0.9999 and compared >= min(100, len(pairs)):
                projection[key] = raw_key
                continue

        unmapped.append(key)

    return projection, unmapped, diagnostics


def call_surface(fn, rows: list[dict[str, Any]], symbol: str):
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

        elif low in (
            "symbol",
            "ticker",
            "underlying",
        ):
            kwargs[name] = symbol

        elif low in (
            "day",
            "date",
            "quote_date",
            "decision_date",
            "as_of",
        ):
            kwargs[name] = DAY

        elif param.default is inspect._empty:
            unknown.append(name)

    if unknown:
        raise RuntimeError(
            f"unmapped required surface_from_rows parameters "
            f"{unknown}; signature={sig}"
        )

    return fn(**kwargs)


def extract_surface(value: Any, symbol: str):
    if value is None:
        return None

    if isinstance(value, dict):
        text = " ".join(
            str(k).lower()
            for k in value
        )

        if any(
            token in text
            for token in (
                "atm",
                "skew",
                "term",
                "surface",
            )
        ):
            row = dict(value)
            row.setdefault("symbol", symbol)
            row.setdefault("quote_date", DAY)
            return row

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
        for child in value:
            if isinstance(child, dict):
                row = extract_surface(
                    child,
                    symbol,
                )

                if row is not None:
                    return row

    return None


def flatten(obj: Any, prefix: tuple[str, ...] = ()):
    out = {}

    if isinstance(obj, dict):
        for key, value in obj.items():
            out.update(
                flatten(
                    value,
                    prefix + (str(key),),
                )
            )

    elif isinstance(obj, list):
        out[prefix] = obj

    else:
        out[prefix] = obj

    return out


def physical(path: tuple[str, ...]) -> bool:
    text = ".".join(path).lower()

    return any(
        token in text
        for token in PHYSICAL_TOKENS
    )


def compare_surfaces(candidate, reference):
    mismatch_total = 0
    exact_symbols = 0
    missing = sorted(
        set(reference)
        - set(candidate)
    )
    extra = sorted(
        set(candidate)
        - set(reference)
    )
    common_paths = Counter()
    mismatch_paths = Counter()

    for symbol in sorted(
        set(candidate)
        & set(reference)
    ):
        cf = flatten(candidate[symbol])
        rf = flatten(reference[symbol])

        common = [
            path
            for path in set(cf) & set(rf)
            if physical(path)
        ]

        mismatches = 0

        for path in common:
            common_paths[
                ".".join(path)
            ] += 1

            if not values_equal(
                cf[path],
                rf[path],
            ):
                mismatches += 1
                mismatch_total += 1
                mismatch_paths[
                    ".".join(path)
                ] += 1

        if common and mismatches == 0:
            exact_symbols += 1

    names = list(common_paths)

    return {
        "candidate_symbol_count": len(candidate),
        "reference_symbol_count": len(reference),
        "missing_candidate_symbols": missing,
        "extra_candidate_symbols": extra,
        "physical_mismatch_count": mismatch_total,
        "exact_physical_symbol_count": exact_symbols,
        "common_physical_path_counts": common_paths.most_common(100),
        "mismatch_path_counts": mismatch_paths.most_common(100),
        "physical_categories_present": {
            "atm": any("atm" in name.lower() for name in names),
            "skew": any("skew" in name.lower() for name in names),
            "term": any("term" in name.lower() for name in names),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    authority = repo / AUTHORITY_REL
    v1195_path = repo / V1195_REL
    merged_path = repo / V192_CHAIN_REL
    reference_path = repo / V1281_REFERENCE_REL

    for label, path, is_dir in (
        ("authority", authority, True),
        ("v1195", v1195_path, False),
        ("v192 merged July10", merged_path, False),
        ("v1281 surface reference", reference_path, False),
    ):
        ok = path.is_dir() if is_dir else path.is_file()

        if not ok:
            raise RuntimeError(f"missing {label}: {path}")

    merged_rows = read_jsonl(merged_path)
    reference_rows = read_jsonl(reference_path)

    if len(merged_rows) != 174036:
        raise RuntimeError(
            f"accepted merged July10 rows != 174036: {len(merged_rows)}"
        )

    reference = {
        row_symbol(row): row
        for row in reference_rows
        if row_symbol(row)
    }

    if len(reference) != 193:
        raise RuntimeError(
            f"accepted surface reference != 193 symbols: {len(reference)}"
        )

    greek_root = (
        authority
        / "normalized"
        / "greeks_eod"
    )

    sample = (
        greek_root
        / "symbol=SPY"
        / "year=2026"
        / "q=3.ndjson.zst"
    )

    if not sample.is_file():
        raise RuntimeError(f"missing sample Greek file: {sample}")

    date_path = discover_date_path(sample)

    greek_files = [
        (
            greek_root
            / f"symbol={symbol}"
            / "year=2026"
            / "q=3.ndjson.zst"
        )
        for symbol in sorted(reference)
    ]

    print(
        "--- Greek-backbone normalized schema projection canary v1.0.284 ---"
    )
    print(f"repository root:              {repo}")
    print(f"decision date:                {DAY}")
    print(f"accepted merged rows:         {len(merged_rows)}")
    print(f"accepted surface symbols:     {len(reference)}")
    print(f"Greek files:                  {len(greek_files)}")
    print(f"Greek date path:              {'.'.join(date_path)}")
    print("quote files read:             0")
    print("open-interest files read:     0")
    print("merge_symbol calls:           0")
    print("source mutation:              NO")
    print()

    started = time.perf_counter()

    greek_rows_by_symbol = {}
    greek_errors = []

    ctx = mp.get_context("spawn")

    with ctx.Pool(
        processes=max(1, min(args.workers, 16))
    ) as pool:
        tasks = [
            (
                str(path),
                list(date_path),
            )
            for path in greek_files
        ]

        for idx, result in enumerate(
            pool.imap_unordered(
                greek_day_worker,
                tasks,
                chunksize=1,
            ),
            start=1,
        ):
            if result["error"] is not None:
                greek_errors.append(result)
            else:
                symbol = result["symbol"]

                for row in result["rows"]:
                    row["__file_symbol"] = symbol

                greek_rows_by_symbol[symbol] = result["rows"]

            if idx % 20 == 0 or idx == len(tasks):
                total = sum(
                    len(rows)
                    for rows in greek_rows_by_symbol.values()
                )

                print(
                    f"Greek read: {idx:03d}/{len(tasks)} "
                    f"rows={total} errors={len(greek_errors)}",
                    flush=True,
                )

    if greek_errors:
        raise RuntimeError(
            f"Greek source read errors: {greek_errors[:10]}"
        )

    greek_rows = [
        row
        for symbol in sorted(greek_rows_by_symbol)
        for row in greek_rows_by_symbol[symbol]
    ]

    print()
    print(
        f"Greek rows loaded:            {len(greek_rows)}"
    )

    if len(greek_rows) != len(merged_rows):
        raise RuntimeError(
            "Greek/merged row cardinality differs: "
            f"{len(greek_rows)} vs {len(merged_rows)}"
        )

    merged_index = {}
    merged_duplicate_keys = 0

    for row in merged_rows:
        key = build_identity(row)

        if key is None:
            continue

        if key in merged_index:
            merged_duplicate_keys += 1
        else:
            merged_index[key] = flatten_top(row)

    greek_index = {}
    greek_duplicate_keys = 0

    for row in greek_rows:
        key = build_identity(row)

        if key is None:
            continue

        if key in greek_index:
            greek_duplicate_keys += 1
        else:
            greek_index[key] = flatten_top(row)

    common_keys = sorted(
        set(merged_index)
        & set(greek_index)
    )

    identity_coverage = (
        len(common_keys)
        / len(merged_rows)
        if merged_rows
        else 0.0
    )

    print()
    print("--- row-backbone identity binding ---")
    print(f"merged unique identities:     {len(merged_index)}")
    print(f"Greek unique identities:      {len(greek_index)}")
    print(f"common identities:            {len(common_keys)}")
    print(f"identity coverage:            {identity_coverage:.6f}")
    print(f"merged duplicate identities:  {merged_duplicate_keys}")
    print(f"Greek duplicate identities:   {greek_duplicate_keys}")

    if identity_coverage < 0.999:
        raise RuntimeError(
            "Greek backbone identity coverage below 99.9%; "
            "do not infer schema projection"
        )

    pairs = [
        (
            merged_index[key],
            greek_index[key],
        )
        for key in common_keys
    ]

    key_contract = collect_reachable_input_keys(
        v1195_path
    )

    merged_top_keys = set()

    for merged, _ in pairs[:1000]:
        merged_top_keys.update(
            merged.keys()
        )

    required_keys = sorted(
        key
        for key in key_contract[
            "key_literals"
        ]
        if key in merged_top_keys
    )

    print()
    print("--- v1195 consumed merged-row key contract ---")
    print(
        f"reachable functions:          "
        f"{key_contract['reachable_functions']}"
    )
    print(
        f"candidate consumed keys:      {len(required_keys)}"
    )
    print(
        f"keys:                         {required_keys}"
    )

    projection, unmapped, diagnostics = discover_projection(
        required_keys,
        pairs,
    )

    print()
    print("--- Greek -> merged schema projection ---")
    print(f"mapped keys:                  {len(projection)}")
    print(f"unmapped consumed keys:       {len(unmapped)}")

    for key in sorted(projection):
        print(
            f"  {key} <- {projection[key]}"
        )

    if unmapped:
        print(
            f"unmapped:                     {unmapped}"
        )

    projected_by_symbol = defaultdict(list)

    for symbol, raw_rows in greek_rows_by_symbol.items():
        for raw_row in raw_rows:
            flat = flatten_top(raw_row)
            projected = dict(raw_row)

            # Inject file symbol if absent.
            projected.setdefault(
                "symbol",
                symbol,
            )

            for merged_key, raw_key in projection.items():
                if raw_key in flat:
                    projected[
                        merged_key
                    ] = flat[
                        raw_key
                    ]

            projected_by_symbol[
                symbol
            ].append(
                projected
            )

    v1195 = load_module(
        "sf_v1195_projection_canary",
        v1195_path,
    )

    surface_fn = v1195.surface_from_rows
    candidate = {}
    generation_errors = {}

    for idx, symbol in enumerate(
        sorted(reference),
        start=1,
    ):
        try:
            value = call_surface(
                surface_fn,
                projected_by_symbol[
                    symbol
                ],
                symbol,
            )

            surface = extract_surface(
                value,
                symbol,
            )

            if surface is None:
                generation_errors[
                    symbol
                ] = (
                    "surface_from_rows returned no extractable surface"
                )
            else:
                candidate[
                    symbol
                ] = surface

        except Exception as exc:
            generation_errors[
                symbol
            ] = f"{type(exc).__name__}:{exc}"

        if idx % 25 == 0 or idx == len(reference):
            print(
                f"surface: {idx:03d}/{len(reference)} "
                f"ready={len(candidate)} "
                f"errors={len(generation_errors)}",
                flush=True,
            )

    comparison = compare_surfaces(
        candidate,
        reference,
    )

    blockers = []

    if identity_coverage < 0.999:
        blockers.append(
            f"Greek_merged_identity_coverage_below_0999:{identity_coverage}"
        )

    if generation_errors:
        blockers.append(
            f"surface_generation_errors:{len(generation_errors)}"
        )

    if len(candidate) != 193:
        blockers.append(
            f"candidate_surface_symbols_not_193:{len(candidate)}"
        )

    if comparison[
        "physical_mismatch_count"
    ] != 0:
        blockers.append(
            f"physical_surface_mismatches:"
            f"{comparison['physical_mismatch_count']}"
        )

    if comparison[
        "exact_physical_symbol_count"
    ] != 193:
        blockers.append(
            f"not_all_193_exact:"
            f"{comparison['exact_physical_symbol_count']}"
        )

    for category, present in comparison[
        "physical_categories_present"
    ].items():
        if not present:
            blockers.append(
                f"missing_common_{category}_paths"
            )

    if not blockers:
        ready = True
        decision = (
            "GREEK_BACKBONE_SCHEMA_PROJECTION_EXACT_SURFACE_PARITY_PROVEN"
        )
        conclusion = (
            "The normalized Greek rows are confirmed as a one-to-one contract "
            "backbone for the accepted July10 merged chain. A deterministic schema "
            "projection of only v1195-consumed merged fields reproduces all 193 "
            "physical surfaces exactly without quote/OI reads or merge_symbol calls. "
            "The full historical rebuild can be redesigned around one-pass Greek "
            "quarter reads plus this proven projection."
        )
        next_gate = (
            "BUILD_QUARTER_NATIVE_GREEK_BACKBONE_FULL_SURFACE_TARGET_REBUILD"
        )

    else:
        ready = False
        decision = (
            "GREEK_BACKBONE_SCHEMA_PROJECTION_PARITY_NOT_PROVEN"
        )
        conclusion = (
            "The Greek backbone was analyzed without mutating accepted logic. "
            "Use the reported unmapped consumed keys and parity evidence to decide "
            "whether quote or OI enrichment is actually required. Do not launch "
            "the 250k-call full merge until the minimum required enrichment source "
            "is identified."
        )
        next_gate = (
            "ADD_ONLY_REQUIRED_QUOTE_OR_OI_ENRICHMENT_TO_QUARTER_NATIVE_BACKBONE"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    candidate_path = (
        out_dir
        / "greek_backbone_projected_surface_candidate_v1284.jsonl"
    )

    with candidate_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        for symbol in sorted(candidate):
            fh.write(
                json.dumps(
                    candidate[symbol],
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )

    runtime = time.perf_counter() - started

    summary = {
        "artifact_type": (
            "signalforge_greek_backbone_schema_projection_canary_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "decision_date": DAY,
        "accepted_merged_row_count": len(
            merged_rows
        ),
        "Greek_row_count": len(
            greek_rows
        ),
        "identity": {
            "merged_unique_identity_count": len(
                merged_index
            ),
            "Greek_unique_identity_count": len(
                greek_index
            ),
            "common_identity_count": len(
                common_keys
            ),
            "coverage": identity_coverage,
            "merged_duplicate_identity_count": merged_duplicate_keys,
            "Greek_duplicate_identity_count": greek_duplicate_keys,
        },
        "v1195_input_contract": key_contract,
        "projection": projection,
        "unmapped_consumed_keys": unmapped,
        "mapping_diagnostics": diagnostics,
        "candidate_surface_symbol_count": len(
            candidate
        ),
        "comparison": comparison,
        "generation_error_count": len(
            generation_errors
        ),
        "generation_errors": generation_errors,
        "runtime_seconds": runtime,
        "quote_files_read": 0,
        "open_interest_files_read": 0,
        "merge_symbol_call_count": 0,
        "Greek_file_count": len(
            greek_files
        ),
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    summary_path = (
        out_dir
        / "greek_backbone_schema_projection_canary_summary_v1284.json"
    )
    evidence_path = (
        out_dir
        / "greek_backbone_schema_projection_canary_evidence_v1284.json"
    )

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    evidence_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"accepted_merged_rows:         {len(merged_rows)}")
    print(f"Greek_rows:                   {len(greek_rows)}")
    print(f"common_contract_identities:   {len(common_keys)}")
    print(f"identity_coverage:            {identity_coverage:.6f}")
    print(f"v1195_consumed_keys:          {len(required_keys)}")
    print(f"projected_keys:               {len(projection)}")
    print(f"unmapped_consumed_keys:       {unmapped}")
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
    print(f"candidate:                    {candidate_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
