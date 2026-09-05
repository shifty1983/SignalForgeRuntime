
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

VERSION = "1.0.287"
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
    "04_contract_id_constructor_recovery_canary_v1287"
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


def row_symbol(row: dict[str, Any]) -> str | None:
    for key in ("symbol", "underlying_symbol", "underlying", "ticker", "__file_symbol"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip().upper()
    return None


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
        return round(x, 8) if math.isfinite(x) else None
    except Exception:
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
    if any(f[k] is None for k in ("symbol", "expiration", "strike", "side")):
        return None
    return (
        f["symbol"],
        f["expiration"],
        f["strike"],
        f["side"],
    )


def source_contract_id_trace(path: Path) -> dict[str, Any]:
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

    records = []
    helper_names = set()

    for fname in sorted(reachable):
        node = funcs[fname]
        lo = node.lineno - 1
        hi = getattr(node, "end_lineno", node.lineno)

        for child in ast.walk(node):
            hit = False
            hit_kind = None
            expression = None

            if isinstance(child, ast.Dict):
                for key, value in zip(child.keys, child.values):
                    if (
                        isinstance(key, ast.Constant)
                        and key.value == "contract_id"
                    ):
                        hit = True
                        hit_kind = "dict_value"
                        expression = ast.unparse(value)

            elif isinstance(child, ast.Assign):
                targets = [ast.unparse(t) for t in child.targets]
                if any("contract_id" in t for t in targets):
                    hit = True
                    hit_kind = "assignment"
                    expression = ast.unparse(child.value)

            elif isinstance(child, ast.AnnAssign):
                target = ast.unparse(child.target)
                if "contract_id" in target:
                    hit = True
                    hit_kind = "annotated_assignment"
                    expression = ast.unparse(child.value) if child.value else None

            elif isinstance(child, ast.Call):
                if (
                    isinstance(child.func, ast.Attribute)
                    and child.func.attr == "get"
                    and child.args
                    and isinstance(child.args[0], ast.Constant)
                    and child.args[0].value == "contract_id"
                ):
                    hit = True
                    hit_kind = "read_get"
                    expression = ast.unparse(child)

            if hit:
                lineno = getattr(child, "lineno", node.lineno)
                a = max(lo, lineno - 1 - 7)
                b = min(hi, lineno - 1 + 8)

                called = []
                for sub in ast.walk(child):
                    if isinstance(sub, ast.Call):
                        try:
                            called.append(ast.unparse(sub.func))
                        except Exception:
                            pass
                        if isinstance(sub.func, ast.Name):
                            helper_names.add(sub.func.id)

                records.append(
                    {
                        "function": fname,
                        "kind": hit_kind,
                        "lineno": lineno,
                        "expression": expression,
                        "called_functions": sorted(set(called)),
                        "source": "\n".join(
                            f"{j+1:05d}: {lines[j]}"
                            for j in range(a, b)
                        ),
                    }
                )

    helper_sources = {}

    for name in sorted(helper_names):
        node = funcs.get(name)
        if node is None:
            continue
        lo = node.lineno - 1
        hi = getattr(node, "end_lineno", node.lineno)
        helper_sources[name] = {
            "signature": (
                f"{name}{inspect_signature_from_ast(node)}"
            ),
            "source": "\n".join(
                f"{j+1:05d}: {lines[j]}"
                for j in range(lo, min(hi, len(lines)))
            ),
        }

    return {
        "reachable_functions": sorted(reachable),
        "records": records,
        "helper_sources": helper_sources,
    }


def inspect_signature_from_ast(node: ast.FunctionDef) -> str:
    args = []
    positional = list(node.args.posonlyargs) + list(node.args.args)
    defaults = [None] * (len(positional) - len(node.args.defaults)) + list(node.args.defaults)

    for arg, default in zip(positional, defaults):
        s = arg.arg
        if default is not None:
            s += "=" + ast.unparse(default)
        args.append(s)

    if node.args.vararg:
        args.append("*" + node.args.vararg.arg)
    elif node.args.kwonlyargs:
        args.append("*")

    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        s = arg.arg
        if default is not None:
            s += "=" + ast.unparse(default)
        args.append(s)

    if node.args.kwarg:
        args.append("**" + node.args.kwarg.arg)

    return "(" + ", ".join(args) + ")"


def format_variants(key: tuple[Any, ...]) -> dict[str, str]:
    symbol, expiration, strike, side = key
    d = date.fromisoformat(expiration)
    strike_f = float(strike)

    strike_variants = {
        "g": f"{strike_f:g}",
        "1f": f"{strike_f:.1f}",
        "2f": f"{strike_f:.2f}",
        "3f": f"{strike_f:.3f}",
        "4f": f"{strike_f:.4f}",
        "milli": str(int(round(strike_f * 1000))),
        "milli8": f"{int(round(strike_f * 1000)):08d}",
    }

    date_variants = {
        "iso": expiration,
        "compact": d.strftime("%Y%m%d"),
        "yymmdd": d.strftime("%y%m%d"),
    }

    side_variants = {
        "cp": side,
        "lower": side.lower(),
        "word_upper": "CALL" if side == "C" else "PUT",
        "word_lower": "call" if side == "C" else "put",
    }

    out = {}

    orders = [
        ("symbol", "date", "strike", "side"),
        ("symbol", "date", "side", "strike"),
        ("symbol", "side", "date", "strike"),
        ("date", "symbol", "strike", "side"),
    ]

    separators = ("|", ":", "_", "-", "/", "~", ",")

    for order in orders:
        for dname, dval in date_variants.items():
            for sname, sval in strike_variants.items():
                for rname, rval in side_variants.items():
                    parts_map = {
                        "symbol": symbol,
                        "date": dval,
                        "strike": sval,
                        "side": rval,
                    }
                    parts = [parts_map[item] for item in order]

                    for sep in separators:
                        name = (
                            f"join:{','.join(order)}:"
                            f"date={dname}:strike={sname}:side={rname}:sep={repr(sep)}"
                        )
                        out[name] = sep.join(parts)

    # OCC variants retained.
    strike_int = int(round(strike_f * 1000))
    body = f"{d:%y%m%d}{side}{strike_int:08d}"
    out["occ_padded"] = f"{symbol:<6}{body}"
    out["occ_compact"] = f"{symbol}{body}"

    return out


def discover_formula(
    rows: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    samples = []
    for row in rows:
        key = identity(row)
        cid = row.get("contract_id")
        if key is not None and cid not in (None, ""):
            samples.append((key, str(cid)))

    if not samples:
        return None, []

    sample = samples[:500]
    first_variants = format_variants(sample[0][0])
    survivors = []

    for name in first_variants:
        equal = 0

        for key, target in sample:
            candidate = format_variants(key).get(name)
            if candidate == target:
                equal += 1

        ratio = equal / len(sample)
        if ratio > 0:
            survivors.append(
                {
                    "formula": name,
                    "sample_equal": equal,
                    "sample_count": len(sample),
                    "sample_ratio": ratio,
                }
            )

    survivors.sort(
        key=lambda rec: rec["sample_ratio"],
        reverse=True,
    )

    validated = []

    for rec in survivors[:20]:
        name = rec["formula"]
        equal = 0

        for key, target in samples:
            if format_variants(key).get(name) == target:
                equal += 1

        full = {
            **rec,
            "full_equal": equal,
            "full_count": len(samples),
            "full_ratio": equal / len(samples),
        }
        validated.append(full)

    validated.sort(
        key=lambda rec: rec["full_ratio"],
        reverse=True,
    )

    best = validated[0] if validated else None

    if best and best["full_ratio"] == 1.0:
        return best, validated

    return None, validated


def candidate_helpers(trace: dict[str, Any]) -> list[str]:
    names = set()

    for record in trace["records"]:
        for called in record["called_functions"]:
            base = called.split(".")[-1]
            names.add(base)

    for name in trace["helper_sources"]:
        names.add(name)

    return sorted(
        name for name in names
        if any(token in name.lower() for token in ("contract", "id", "key", "option"))
    )


def dynamic_helper_tests(
    mod,
    helper_names: list[str],
    rows: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    samples = []
    for row in rows[:5000]:
        key = identity(row)
        cid = row.get("contract_id")
        if key is not None and cid not in (None, ""):
            samples.append((row, key, str(cid)))
        if len(samples) >= 300:
            break

    results = []

    for name in helper_names:
        fn = getattr(mod, name, None)
        if not callable(fn):
            continue

        try:
            sig = inspect.signature(fn)
        except Exception:
            continue

        mapped = True
        compared = 0
        equal = 0
        errors = 0

        for row, key, target in samples:
            symbol, expiration, strike, side = key
            kwargs = {}

            for pname, param in sig.parameters.items():
                low = pname.lower()

                if low in ("symbol", "ticker", "underlying", "root"):
                    kwargs[pname] = symbol
                elif low in ("expiration", "expiry", "expiration_date", "expiry_date"):
                    kwargs[pname] = expiration
                elif low in ("strike", "strike_price"):
                    kwargs[pname] = strike
                elif low in ("right", "side", "option_type", "cp", "put_call"):
                    kwargs[pname] = side
                elif low in ("row", "record", "contract", "item", "data"):
                    kwargs[pname] = row
                elif low in ("day", "date", "quote_date", "decision_date", "as_of"):
                    kwargs[pname] = DAY
                elif param.default is inspect._empty:
                    mapped = False
                    break

            if not mapped:
                break

            try:
                value = fn(**kwargs)
            except Exception:
                errors += 1
                continue

            if value is None:
                continue

            compared += 1
            if str(value) == target:
                equal += 1

        if not mapped:
            continue

        results.append(
            {
                "helper": name,
                "signature": str(sig),
                "compared": compared,
                "equal": equal,
                "errors": errors,
                "ratio": equal / compared if compared else 0.0,
            }
        )

    results.sort(
        key=lambda rec: (rec["ratio"], rec["compared"]),
        reverse=True,
    )

    best = results[0] if results else None

    if best and best["ratio"] == 1.0 and best["compared"] >= 100:
        return best, results

    return None, results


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
        raise RuntimeError(f"no date path in {path}")
    ranked = sorted(
        scores.items(),
        key=lambda kv: (kv[0][1], kv[1]),
        reverse=True,
    )
    return ranked[0][0][0]


def greek_worker(payload):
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


def numeric(value: Any) -> float | None:
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except Exception:
        return None


def apply_transform(transform, raw_flat, key):
    kind = transform["kind"]

    if kind == "direct_path":
        return raw_flat.get(transform["raw_path"])
    if kind == "scaled_numeric":
        x = numeric(raw_flat.get(transform["raw_path"]))
        return None if x is None else x * transform["scale"] + transform["offset"]
    if kind == "categorical_map":
        rv = raw_flat.get(transform["raw_path"])
        return None if rv is None else transform["mapping"].get(str(rv))
    if kind == "dte_calendar_formula":
        return (date.fromisoformat(key[1]) - date.fromisoformat(DAY)).days
    if kind == "occ_formula":
        return format_variants(key)[transform["variant"]]
    raise RuntimeError(f"unsupported transform: {transform}")


def constructor_value(
    constructor: dict[str, Any],
    mod,
    row: dict[str, Any],
    key: tuple[Any, ...],
):
    kind = constructor["kind"]

    if kind == "formula":
        return format_variants(key)[constructor["formula"]]

    if kind == "helper":
        fn = getattr(mod, constructor["helper"])
        sig = inspect.signature(fn)
        symbol, expiration, strike, side = key
        kwargs = {}

        for pname, param in sig.parameters.items():
            low = pname.lower()

            if low in ("symbol", "ticker", "underlying", "root"):
                kwargs[pname] = symbol
            elif low in ("expiration", "expiry", "expiration_date", "expiry_date"):
                kwargs[pname] = expiration
            elif low in ("strike", "strike_price"):
                kwargs[pname] = strike
            elif low in ("right", "side", "option_type", "cp", "put_call"):
                kwargs[pname] = side
            elif low in ("row", "record", "contract", "item", "data"):
                kwargs[pname] = row
            elif low in ("day", "date", "quote_date", "decision_date", "as_of"):
                kwargs[pname] = DAY
            elif param.default is inspect._empty:
                raise RuntimeError(
                    f"cannot map helper constructor arg {pname}: {sig}"
                )

        return fn(**kwargs)

    raise RuntimeError(f"unknown constructor: {constructor}")


def call_surface(fn, rows, symbol):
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
            f"unmapped required surface_from_rows args {unknown}; signature={sig}"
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


def values_equal(a, b):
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

    merged_rows = read_jsonl(merged_path)
    reference_rows = read_jsonl(reference_path)
    transform_contract = json.loads(transform_path.read_text(encoding="utf-8"))

    if transform_contract.get("unresolved") != ["contract_id"]:
        raise RuntimeError(
            "v1287 expects v1285 unresolved=['contract_id']; "
            f"found {transform_contract.get('unresolved')}"
        )

    transforms = dict(transform_contract.get("transforms") or {})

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
        raise RuntimeError(f"surface reference != 193: {len(reference)}")

    print("--- exact v1120 contract_id constructor recovery v1.0.287 ---")
    print(f"repository root:              {repo}")
    print(f"accepted merged rows:         {len(merged_rows)}")
    print(f"v1285 resolved fields:        {sorted(transforms)}")
    print("remaining field:              contract_id")
    print("source mutation:              NO")
    print()

    started = time.perf_counter()

    trace = source_contract_id_trace(v1120_path)

    print("--- contract_id source trace ---")
    print(f"reachable functions:          {trace['reachable_functions']}")
    print(f"contract_id records:          {len(trace['records'])}")

    for rec in trace["records"]:
        print(
            f"[{rec['function']}:{rec['lineno']}] "
            f"{rec['kind']} expr={rec['expression']}"
        )
        print(rec["source"])

    print()

    formula, formula_rankings = discover_formula(merged_rows)

    v1120 = load_module("sf_v1120_contract_ctor", v1120_path)
    helpers = candidate_helpers(trace)
    helper, helper_rankings = dynamic_helper_tests(
        v1120,
        helpers,
        merged_rows,
    )

    constructor = None

    if helper is not None:
        constructor = {
            "kind": "helper",
            "helper": helper["helper"],
            "signature": helper["signature"],
            "sample_ratio": helper["ratio"],
        }
    elif formula is not None:
        constructor = {
            "kind": "formula",
            "formula": formula["formula"],
            "full_ratio": formula["full_ratio"],
        }

    print("--- constructor discovery ---")
    print(f"helper candidates:            {helpers}")
    print(f"best helper:                  {helper}")
    print(f"best formula:                 {formula}")
    print(f"selected constructor:         {constructor}")
    print()

    # Full exact constructor validation against accepted IDs.
    constructor_exact = False
    constructor_equal = 0

    if constructor is not None:
        for row in merged_rows:
            key = identity(row)
            target = row.get("contract_id")

            if key is None or target in (None, ""):
                continue

            value = constructor_value(
                constructor,
                v1120,
                row,
                key,
            )

            if str(value) == str(target):
                constructor_equal += 1

        constructor_exact = constructor_equal == len(merged_rows)

    candidate = {}
    generation_errors = {}
    greek_row_count = 0

    if constructor_exact:
        greek_root = authority / "normalized" / "greeks_eod"
        sample = greek_root / "symbol=SPY" / "year=2026" / "q=3.ndjson.zst"
        date_path = discover_date_path(sample)
        symbols = sorted(reference)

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
                pool.imap_unordered(greek_worker, tasks, chunksize=1),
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

        greek_row_count = sum(len(v) for v in greek_by_symbol.values())

        if greek_row_count != 174036:
            raise RuntimeError(
                f"Greek row count != 174036: {greek_row_count}"
            )

        v1195 = load_module(
            "sf_v1195_contract_ctor_surface",
            v1195_path,
        )

        for idx, symbol in enumerate(symbols, start=1):
            projected = []

            for raw_row in greek_by_symbol[symbol]:
                key = identity(raw_row)

                if key is None:
                    continue

                raw_flat = flatten_paths(raw_row)
                row = dict(raw_row)
                row.setdefault("symbol", symbol)

                for target, transform in transforms.items():
                    row[target] = apply_transform(
                        transform,
                        raw_flat,
                        key,
                    )

                row["contract_id"] = constructor_value(
                    constructor,
                    v1120,
                    row,
                    key,
                )

                projected.append(row)

            try:
                value = call_surface(
                    v1195.surface_from_rows,
                    projected,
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

    if constructor is None:
        blockers.append("contract_id_constructor_not_discovered")
    elif not constructor_exact:
        blockers.append(
            f"contract_id_constructor_not_exact:{constructor_equal}/174036"
        )

    if constructor_exact:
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
        decision = "CONTRACT_ID_EXACT_CONSTRUCTOR_AND_GREEK_SURFACE_PARITY_PROVEN"
        conclusion = (
            "The accepted v1120 contract_id constructor is exactly recovered and "
            "reproduces all 174,036 July10 contract IDs. Combined with the six "
            "already-proven v1285 Greek transforms, the unchanged v1195 surface "
            "logic reproduces all 193 July10 physical surfaces with zero mismatches. "
            "The historical rebuild is authorized as a Greek-only symbol-quarter "
            "architecture with zero quote/OI reads and zero merge_symbol calls."
        )
        next_gate = (
            "BUILD_GREEK_ONLY_QUARTER_NATIVE_FULL_SURFACE_TARGET_REBUILD"
        )
    else:
        ready = False
        decision = "CONTRACT_ID_EXACT_CONSTRUCTOR_RECOVERY_HAS_REPORTED_BLOCKER"
        conclusion = (
            "The architecture remains narrowed to contract_id only. Use the printed "
            "v1120 assignment expression/helper source and constructor rankings to "
            "implement only that exact constructor. Do not revert to the date-symbol "
            "merge architecture."
        )
        next_gate = "RECONCILE_ONLY_CONTRACT_ID_CONSTRUCTOR_BLOCKER"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    constructor_path = (
        out_dir
        / "contract_id_exact_constructor_contract_v1287.json"
    )

    constructor_path.write_text(
        json.dumps(
            {
                "runtime_version": VERSION,
                "constructor": constructor,
                "constructor_exact": constructor_exact,
                "constructor_equal_count": constructor_equal,
                "formula_rankings": formula_rankings[:20],
                "helper_rankings": helper_rankings[:20],
                "source_trace": trace,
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
        / "Greek_only_exact_constructor_surface_candidate_v1287.jsonl"
    )

    with candidate_path.open("w", encoding="utf-8", newline="\n") as fh:
        for symbol in sorted(candidate):
            fh.write(
                json.dumps(candidate[symbol], sort_keys=True, default=str)
                + "\n"
            )

    runtime = time.perf_counter() - started

    summary = {
        "artifact_type": "signalforge_contract_id_constructor_recovery_canary_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "accepted_merged_rows": len(merged_rows),
        "constructor": constructor,
        "constructor_exact": constructor_exact,
        "constructor_equal_count": constructor_equal,
        "Greek_rows": greek_row_count,
        "candidate_surface_symbols": len(candidate),
        "comparison": comparison,
        "generation_error_count": len(generation_errors),
        "generation_errors": generation_errors,
        "quote_files_read": 0,
        "open_interest_files_read": 0,
        "merge_symbol_call_count": 0,
        "runtime_seconds": runtime,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    summary_path = (
        out_dir
        / "contract_id_constructor_recovery_canary_summary_v1287.json"
    )
    evidence_path = (
        out_dir
        / "contract_id_constructor_recovery_canary_evidence_v1287.json"
    )

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(
            {
                **summary,
                "formula_rankings": formula_rankings[:20],
                "helper_rankings": helper_rankings[:20],
                "source_trace": trace,
            },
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
    print(f"selected_constructor:         {constructor}")
    print(f"constructor_exact:            {constructor_exact}")
    print(f"constructor_equal_count:      {constructor_equal}/174036")
    print(f"Greek_rows:                   {greek_row_count}")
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
    print("quote_files_read:             0")
    print("open_interest_files_read:     0")
    print("merge_symbol_call_count:      0")
    print(f"runtime_seconds:              {runtime:.3f}")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"constructor_contract:         {constructor_path}")
    print(f"candidate:                    {candidate_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
