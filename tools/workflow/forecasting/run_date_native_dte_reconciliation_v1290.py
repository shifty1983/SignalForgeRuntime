
from __future__ import annotations

import argparse
import ast
import importlib.util
import inspect
import io
import json
import math
import multiprocessing as mp
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.290"
JULY10 = "2026-07-10"
AUG27 = "2026-08-27"
NUM_TOL = 1e-12
CONSUMED = (
    "contract_id",
    "delta",
    "dte",
    "expiration",
    "implied_volatility",
    "right",
    "strike",
)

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
V1285_TRANSFORM_REL = Path(
    "artifacts/current_run/04_greek_backbone_exact_transform_canary_v1285/"
    "Greek_backbone_exact_transform_contract_v1285.json"
)
V1281_REFERENCE_REL = Path(
    "artifacts/current_run/04_q3_normalized_authority_surface_canary_v1281/"
    "q3_july10_normalized_authority_surface_canary_v1281.jsonl"
)
CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_date_native_dte_reconciliation_v1290"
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
        iv = int(value)
        if 20000101 <= iv <= 20991231:
            s = str(iv)
            try:
                return date(
                    int(s[:4]), int(s[4:6]), int(s[6:8])
                ).isoformat()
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
    for p, value in scalar_paths(row):
        if p:
            out[".".join(p)] = value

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
    parsed = 0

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

            parsed += 1

            for p, value in scalar_paths(obj):
                day = normalize_day(value)
                if day is None:
                    continue

                text = ".".join(p).lower()
                score = 0
                for token, weight in (
                    ("observation_date", 1200),
                    ("quote_date", 1000),
                    ("trade_date", 900),
                    ("date", 800),
                    ("day", 700),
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


def q3_two_day_worker(payload):
    path_text, date_path = payload
    path = Path(path_text)
    symbol = None

    for part in path.parts:
        if part.startswith("symbol="):
            symbol = part.split("=", 1)[1].upper()
            break

    rows_by_day = {JULY10: [], AUG27: []}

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

                day = normalize_day(get_path(obj, tuple(date_path)))
                if day in rows_by_day:
                    obj["__file_symbol"] = symbol
                    rows_by_day[day].append(obj)

        return symbol, rows_by_day, None

    except Exception as exc:
        return symbol, rows_by_day, f"{type(exc).__name__}:{exc}"


def row_symbol(row: dict[str, Any]) -> str | None:
    for key in (
        "symbol",
        "underlying_symbol",
        "underlying",
        "ticker",
        "__file_symbol",
    ):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip().upper()
    return None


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

    if any(
        f[k] is None
        for k in ("symbol", "expiration", "strike", "side")
    ):
        return None

    return (
        f["symbol"],
        f["expiration"],
        f["strike"],
        f["side"],
    )


def numeric(value: Any) -> float | None:
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except Exception:
        return None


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


def apply_transform(
    transform: dict[str, Any],
    raw_flat: dict[str, Any],
    key: tuple[Any, ...],
    decision_day: str,
):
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
            - date.fromisoformat(decision_day)
        ).days

    if kind == "occ_formula":
        symbol, expiration, strike, side = key
        expiry = date.fromisoformat(expiration)
        strike_int = int(round(float(strike) * 1000))
        body = f"{expiry:%y%m%d}{side}{strike_int:08d}"
        variant = transform["variant"]

        if variant == "occ_padded":
            return f"{symbol:<6}{body}"
        if variant == "occ_compact":
            return f"{symbol}{body}"
        if variant == "occ_padded_nospace":
            return f"{symbol:<6}{body}".replace(" ", "")

    raise RuntimeError(f"unsupported transform: {transform}")


def direct_contract_id(
    symbol: str,
    expiration: str,
    right: str,
    strike: float,
) -> str:
    return f"{symbol}|{expiration}|{right}|{strike:.8f}"


def project_row(
    raw: dict[str, Any],
    transforms: dict[str, Any],
    decision_day: str,
) -> dict[str, Any] | None:
    key = identity(raw)
    if key is None:
        return None

    raw_flat = flatten_paths(raw)
    symbol = key[0]
    projected = dict(raw)
    projected.setdefault("symbol", symbol)

    for target, transform in transforms.items():
        projected[target] = apply_transform(
            transform,
            raw_flat,
            key,
            decision_day,
        )

    projected["contract_id"] = direct_contract_id(
        symbol,
        str(projected["expiration"]),
        str(projected["right"]),
        float(projected["strike"]),
    )
    projected["decision_date"] = decision_day
    projected["quote_date"] = decision_day

    return projected


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            row = json.loads(s)
            if isinstance(row, dict):
                out.append(row)

    return out


def field_parity(
    candidate_rows: list[dict[str, Any]],
    reference_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    candidate = {}
    reference = {}

    for row in candidate_rows:
        key = identity(row)
        if key is not None:
            candidate[key] = row

    for row in reference_rows:
        key = identity(row)
        if key is not None:
            reference[key] = row

    common = sorted(set(candidate) & set(reference))
    field_mismatches = {}
    mismatch_samples = {}

    for field in CONSUMED:
        mismatches = 0
        samples = []

        for key in common:
            a = candidate[key].get(field)
            b = reference[key].get(field)

            if not values_equal(a, b):
                mismatches += 1

                if len(samples) < 10:
                    samples.append(
                        {
                            "identity": list(key),
                            "candidate": a,
                            "reference": b,
                        }
                    )

        field_mismatches[field] = mismatches
        mismatch_samples[field] = samples

    return {
        "candidate_identity_count": len(candidate),
        "reference_identity_count": len(reference),
        "common_identity_count": len(common),
        "missing_candidate_identity_count": len(set(reference) - set(candidate)),
        "extra_candidate_identity_count": len(set(candidate) - set(reference)),
        "field_mismatch_counts": field_mismatches,
        "field_mismatch_samples": mismatch_samples,
    }


def dte_formula_tests(
    greek_rows: list[dict[str, Any]],
    current_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    current = {}
    for row in current_rows:
        key = identity(row)
        if key is not None:
            current[key] = row

    raw_paths = set()
    for row in greek_rows[:5000]:
        raw_paths.update(flatten_paths(row).keys())

    results = []

    def score(name, fn):
        compared = 0
        equal = 0
        diffs = Counter()

        for raw in greek_rows:
            key = identity(raw)

            if key is None or key not in current:
                continue

            target = numeric(current[key].get("dte"))
            if target is None:
                continue

            try:
                candidate = fn(raw, key)
            except Exception:
                continue

            candidate_num = numeric(candidate)
            if candidate_num is None:
                continue

            compared += 1

            if abs(candidate_num - target) <= NUM_TOL:
                equal += 1
            else:
                diffs[
                    round(candidate_num - target, 8)
                ] += 1

        results.append(
            {
                "name": name,
                "compared": compared,
                "equal": equal,
                "ratio": equal / compared if compared else 0.0,
                "difference_counts": diffs.most_common(20),
            }
        )

    score(
        "calendar_expiration_minus_decision_date",
        lambda raw, key: (
            date.fromisoformat(key[1])
            - date.fromisoformat(AUG27)
        ).days,
    )

    score(
        "calendar_expiration_minus_decision_date_plus1",
        lambda raw, key: (
            date.fromisoformat(key[1])
            - date.fromisoformat(AUG27)
        ).days + 1,
    )

    score(
        "calendar_max0_expiration_minus_decision_date",
        lambda raw, key: max(
            0,
            (
                date.fromisoformat(key[1])
                - date.fromisoformat(AUG27)
            ).days,
        ),
    )

    for raw_path in sorted(raw_paths):
        low = raw_path.lower()

        if (
            "dte" not in low
            and "day" not in low
            and "expir" not in low
        ):
            continue

        score(
            f"raw_path:{raw_path}",
            lambda raw, key, raw_path=raw_path: (
                flatten_paths(raw).get(raw_path)
            ),
        )

    results.sort(
        key=lambda rec: (rec["ratio"], rec["compared"]),
        reverse=True,
    )

    exact = [
        rec
        for rec in results
        if rec["ratio"] == 1.0
        and rec["compared"] == len(current)
    ]

    return {
        "current_identity_count": len(current),
        "best": results[:30],
        "exact": exact,
    }


def v1120_dte_trace(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    lines = text.splitlines()
    tree = ast.parse(text, filename=str(path))
    funcs = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }

    node = funcs.get("merge_symbol")
    if node is None:
        raise RuntimeError("merge_symbol not found in v1120")

    records = []

    for child in ast.walk(node):
        hit = False
        expression = None
        kind = None

        if isinstance(child, ast.Assign):
            targets = [ast.unparse(t) for t in child.targets]

            if any(
                target == "dte"
                or target.endswith(".dte")
                or "['dte']" in target
                or '["dte"]' in target
                for target in targets
            ):
                hit = True
                expression = ast.unparse(child.value)
                kind = "assignment"

        elif isinstance(child, ast.Dict):
            for key, value in zip(child.keys, child.values):
                if (
                    isinstance(key, ast.Constant)
                    and key.value == "dte"
                ):
                    hit = True
                    expression = ast.unparse(value)
                    kind = "dict_value"

        if hit:
            lineno = getattr(child, "lineno", node.lineno)
            lo = max(node.lineno - 1, lineno - 1 - 8)
            hi = min(
                getattr(node, "end_lineno", lineno),
                lineno - 1 + 9,
            )

            records.append(
                {
                    "kind": kind,
                    "lineno": lineno,
                    "expression": expression,
                    "source": "\n".join(
                        f"{idx+1:05d}: {lines[idx]}"
                        for idx in range(lo, hi)
                    ),
                }
            )

    return {"records": records}


def call_surface(fn, rows, symbol, decision_day):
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

        elif low in (
            "day",
            "date",
            "quote_date",
            "decision_date",
            "as_of",
        ):
            kwargs[name] = decision_day

        elif param.default is inspect._empty:
            unknown.append(name)

    if unknown:
        raise RuntimeError(
            f"unmapped surface args {unknown}; signature={sig}"
        )

    return fn(**kwargs)


def extract_surface(value, symbol, decision_day):
    if value is None:
        return None

    if isinstance(value, dict):
        text = " ".join(str(k).lower() for k in value)

        if any(
            token in text
            for token in ("atm", "skew", "term", "surface")
        ):
            row = dict(value)
            row.setdefault("symbol", symbol)
            row.setdefault("quote_date", decision_day)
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
                row.setdefault("quote_date", decision_day)
                return row

    if isinstance(value, (list, tuple)):
        for child in value:
            if isinstance(child, dict):
                row = extract_surface(child, symbol, decision_day)
                if row is not None:
                    return row

    return None


def surface_map_from_rows(
    rows: list[dict[str, Any]],
    v1195,
    decision_day: str,
) -> dict[str, dict[str, Any]]:
    grouped = defaultdict(list)

    for row in rows:
        symbol = row_symbol(row)
        if symbol:
            grouped[symbol].append(row)

    out = {}

    for symbol in sorted(grouped):
        value = call_surface(
            v1195.surface_from_rows,
            grouped[symbol],
            symbol,
            decision_day,
        )

        surface = extract_surface(
            value,
            symbol,
            decision_day,
        )

        if surface is not None:
            out[symbol] = surface

    return out


def flatten_surface(obj, prefix=()):
    out = {}

    if isinstance(obj, dict):
        for key, value in obj.items():
            out.update(
                flatten_surface(
                    value,
                    prefix + (str(key),),
                )
            )
    elif isinstance(obj, list):
        out[prefix] = obj
    else:
        out[prefix] = obj

    return out


def physical(path):
    text = ".".join(path).lower()
    return any(
        token in text
        for token in PHYSICAL_TOKENS
    )


def compare_surfaces(candidate, reference):
    mismatch_total = 0
    exact_symbols = 0
    mismatch_paths = Counter()
    common_paths = Counter()

    for symbol in sorted(set(candidate) & set(reference)):
        cf = flatten_surface(candidate[symbol])
        rf = flatten_surface(reference[symbol])

        common = [
            p
            for p in set(cf) & set(rf)
            if physical(p)
        ]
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
        "physical_categories_present": {
            "atm": any("atm" in x.lower() for x in names),
            "skew": any("skew" in x.lower() for x in names),
            "term": any("term" in x.lower() for x in names),
        },
        "mismatch_path_counts": mismatch_paths.most_common(100),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    authority = repo / AUTHORITY_REL
    greek_root = authority / "normalized" / "greeks_eod"
    v1120_path = repo / V1120_REL
    v1195_path = repo / V1195_REL
    transform_path = repo / V1285_TRANSFORM_REL
    july_reference_path = repo / V1281_REFERENCE_REL
    current_chain_path = repo / CURRENT_CHAIN_REL

    for label, path, is_dir in (
        ("Greek authority", greek_root, True),
        ("v1120", v1120_path, False),
        ("v1195", v1195_path, False),
        ("v1285 transform contract", transform_path, False),
        ("July10 v1281 reference", july_reference_path, False),
        ("Aug27 current chain", current_chain_path, False),
    ):
        ok = path.is_dir() if is_dir else path.is_file()
        if not ok:
            raise RuntimeError(f"missing {label}: {path}")

    transform_contract = json.loads(
        transform_path.read_text(encoding="utf-8")
    )
    transforms = dict(
        transform_contract.get("transforms") or {}
    )

    print("--- date-native DTE reconciliation v1.0.290 ---")
    print(f"repository root:              {repo}")
    print(f"original dte transform:       {transforms.get('dte')}")
    print("source mutation:              NO")
    print()

    dte_trace = v1120_dte_trace(v1120_path)

    print("--- accepted v1120 DTE source trace ---")
    for rec in dte_trace["records"]:
        print(
            f"[merge_symbol:{rec['lineno']}] "
            f"{rec['kind']} expr={rec['expression']}"
        )
        print(rec["source"])
        print()

    july_reference_rows = read_jsonl(july_reference_path)
    current_rows = read_jsonl(current_chain_path)

    current_symbols = sorted(
        {
            row_symbol(row)
            for row in current_rows
            if row_symbol(row)
        }
    )

    if len(current_symbols) != 193:
        raise RuntimeError(
            f"current-chain symbols !=193: {len(current_symbols)}"
        )

    sample = (
        greek_root
        / "symbol=SPY"
        / "year=2026"
        / "q=3.ndjson.zst"
    )
    date_path = discover_date_path(sample)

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
        for symbol in current_symbols
    ]

    rows_by_day = {
        JULY10: [],
        AUG27: [],
    }
    errors = []

    started = time.perf_counter()
    ctx = mp.get_context("spawn")

    with ctx.Pool(
        processes=max(1, min(args.workers, 16))
    ) as pool:
        for idx, (symbol, result, error) in enumerate(
            pool.imap_unordered(
                q3_two_day_worker,
                tasks,
                chunksize=1,
            ),
            start=1,
        ):
            if error:
                errors.append((symbol, error))

            for day in (JULY10, AUG27):
                rows_by_day[day].extend(result[day])

            if idx % 20 == 0 or idx == len(tasks):
                print(
                    f"Q3 read: {idx:03d}/{len(tasks)} "
                    f"July10={len(rows_by_day[JULY10])} "
                    f"Aug27={len(rows_by_day[AUG27])} "
                    f"errors={len(errors)}",
                    flush=True,
                )

    if errors:
        raise RuntimeError(f"Q3 Greek read errors: {errors[:10]}")

    original_aug = [
        projected
        for raw in rows_by_day[AUG27]
        if (
            projected := project_row(
                raw,
                transforms,
                AUG27,
            )
        )
        is not None
    ]

    original_parity = field_parity(
        original_aug,
        current_rows,
    )

    print()
    print("--- Aug27 consumed-field parity using original v1285 transforms ---")
    print(
        f"candidate identities:         "
        f"{original_parity['candidate_identity_count']}"
    )
    print(
        f"reference identities:         "
        f"{original_parity['reference_identity_count']}"
    )
    print(
        f"field mismatches:             "
        f"{original_parity['field_mismatch_counts']}"
    )

    dte_tests = dte_formula_tests(
        rows_by_day[AUG27],
        current_rows,
    )

    print()
    print("--- Aug27 DTE transform candidates ---")
    for rec in dte_tests["best"][:15]:
        print(
            f"{rec['name']}: "
            f"{rec['equal']}/{rec['compared']} "
            f"ratio={rec['ratio']:.9f} "
            f"diff={rec['difference_counts'][:5]}"
        )

    if not dte_tests["exact"]:
        raise RuntimeError(
            "No exact Aug27 DTE transform found. "
            "Reconcile only DTE using reported v1120 source trace."
        )

    preferred = None

    for rec in dte_tests["exact"]:
        if rec["name"] == "calendar_expiration_minus_decision_date":
            preferred = rec
            break

    if preferred is None:
        preferred = dte_tests["exact"][0]

    corrected_transforms = dict(transforms)

    if preferred["name"] == "calendar_expiration_minus_decision_date":
        corrected_transforms["dte"] = {
            "kind": "dte_calendar_formula"
        }

    elif preferred["name"].startswith("raw_path:"):
        corrected_transforms["dte"] = {
            "kind": "direct_path",
            "raw_path": preferred["name"].split(":", 1)[1],
        }

    else:
        raise RuntimeError(
            "Exact DTE candidate found but not an authorized simple "
            f"date-native transform: {preferred}"
        )

    corrected_aug = [
        projected
        for raw in rows_by_day[AUG27]
        if (
            projected := project_row(
                raw,
                corrected_transforms,
                AUG27,
            )
        )
        is not None
    ]

    corrected_parity = field_parity(
        corrected_aug,
        current_rows,
    )

    print()
    print("--- corrected Aug27 consumed-field parity ---")
    print(
        f"field mismatches:             "
        f"{corrected_parity['field_mismatch_counts']}"
    )

    nonzero_field_mismatches = {
        key: count
        for key, count in corrected_parity[
            "field_mismatch_counts"
        ].items()
        if count
    }

    if nonzero_field_mismatches:
        raise RuntimeError(
            "Corrected row projection still differs from current chain: "
            f"{nonzero_field_mismatches}"
        )

    corrected_july = [
        projected
        for raw in rows_by_day[JULY10]
        if (
            projected := project_row(
                raw,
                corrected_transforms,
                JULY10,
            )
        )
        is not None
    ]

    v1195 = load_module(
        "sf_v1195_date_native_dte",
        v1195_path,
    )

    july_candidate_surface = surface_map_from_rows(
        corrected_july,
        v1195,
        JULY10,
    )
    july_reference_surface = {
        symbol: row
        for row in july_reference_rows
        if (symbol := row_symbol(row))
    }

    july_cmp = compare_surfaces(
        july_candidate_surface,
        july_reference_surface,
    )

    aug_candidate_surface = surface_map_from_rows(
        corrected_aug,
        v1195,
        AUG27,
    )
    aug_reference_surface = surface_map_from_rows(
        current_rows,
        v1195,
        AUG27,
    )

    aug_cmp = compare_surfaces(
        aug_candidate_surface,
        aug_reference_surface,
    )

    print()
    print("--- dual-date corrected surface parity ---")
    print(
        f"July10: candidate={july_cmp['candidate_symbol_count']} "
        f"mismatches={july_cmp['physical_mismatch_count']} "
        f"exact={july_cmp['exact_physical_symbol_count']}/193"
    )
    print(
        f"Aug27:  candidate={aug_cmp['candidate_symbol_count']} "
        f"mismatches={aug_cmp['physical_mismatch_count']} "
        f"exact={aug_cmp['exact_physical_symbol_count']}/193"
    )

    blockers = []

    for label, cmp in (
        ("July10", july_cmp),
        ("Aug27", aug_cmp),
    ):
        if cmp["candidate_symbol_count"] != 193:
            blockers.append(
                f"{label}_candidate_symbols_not_193:"
                f"{cmp['candidate_symbol_count']}"
            )

        if cmp["physical_mismatch_count"] != 0:
            blockers.append(
                f"{label}_surface_mismatches:"
                f"{cmp['physical_mismatch_count']}"
            )

        if cmp["exact_physical_symbol_count"] != 193:
            blockers.append(
                f"{label}_exact_symbols_not_193:"
                f"{cmp['exact_physical_symbol_count']}"
            )

    transform_changed = (
        corrected_transforms.get("dte")
        != transforms.get("dte")
    )

    if not blockers:
        ready = True
        decision = (
            "DATE_NATIVE_DTE_TRANSFORM_AND_DUAL_DATE_SURFACE_PARITY_PROVEN"
        )
        conclusion = (
            "The Aug27 failure was isolated to the historical DTE projection. "
            "Replacing it with an exact date-native DTE transform yields zero "
            "mismatches across all seven v1195-consumed fields and restores exact "
            "193/193 surface parity on both July10 and Aug27. Greek-only "
            "quarter-native architecture remains valid."
        )
        next_gate = (
            "REBUILD_GREEK_ONLY_QUARTERS_WITH_DATE_NATIVE_DTE"
            if transform_changed
            else
            "RECONCILE_V1289_AUG27_REFERENCE_ONLY"
        )

    else:
        ready = False
        decision = (
            "DATE_NATIVE_DTE_RECONCILIATION_HAS_REPORTED_BLOCKERS"
        )
        conclusion = (
            "DTE row semantics were narrowed, but the reported dual-date "
            "surface blocker remains. Reconcile only those mismatches."
        )
        next_gate = (
            "RECONCILE_ONLY_DUAL_DATE_DTE_SURFACE_BLOCKERS"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    corrected_contract_path = (
        out_dir
        / "Greek_backbone_date_native_transform_contract_v1290.json"
    )

    corrected_contract = {
        "artifact_type": (
            "signalforge_Greek_backbone_date_native_transform_contract"
        ),
        "runtime_version": VERSION,
        "source_transform_contract": str(transform_path),
        "original_dte_transform": transforms.get("dte"),
        "corrected_dte_transform": corrected_transforms.get("dte"),
        "transform_changed": transform_changed,
        "transforms": corrected_transforms,
        "contract_id_formula": (
            'f"{symbol}|{exp}|{right}|{strike:.8f}"'
        ),
        "dte_source_trace": dte_trace,
        "dte_candidate_tests": dte_tests,
        "Aug27_original_field_parity": original_parity,
        "Aug27_corrected_field_parity": corrected_parity,
        "July10_surface_parity": july_cmp,
        "Aug27_surface_parity": aug_cmp,
    }

    corrected_contract_path.write_text(
        json.dumps(
            corrected_contract,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": (
            "signalforge_date_native_dte_reconciliation_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "original_dte_transform": transforms.get("dte"),
        "corrected_dte_transform": corrected_transforms.get("dte"),
        "transform_changed": transform_changed,
        "Q3_July10_Greek_rows": len(rows_by_day[JULY10]),
        "Q3_Aug27_Greek_rows": len(rows_by_day[AUG27]),
        "Aug27_current_chain_rows": len(current_rows),
        "Aug27_original_field_mismatches": (
            original_parity["field_mismatch_counts"]
        ),
        "Aug27_corrected_field_mismatches": (
            corrected_parity["field_mismatch_counts"]
        ),
        "July10_surface_parity": july_cmp,
        "Aug27_surface_parity": aug_cmp,
        "runtime_seconds": time.perf_counter() - started,
        "quote_files_read": 0,
        "open_interest_files_read": 0,
        "merge_symbol_call_count": 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    summary_path = (
        out_dir
        / "date_native_dte_reconciliation_summary_v1290.json"
    )
    evidence_path = (
        out_dir
        / "date_native_dte_reconciliation_evidence_v1290.json"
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
            {
                **summary,
                "dte_source_trace": dte_trace,
                "dte_candidate_tests": dte_tests,
                "Aug27_original_field_parity_full": original_parity,
                "Aug27_corrected_field_parity_full": corrected_parity,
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
    print(f"original_dte_transform:       {transforms.get('dte')}")
    print(
        f"corrected_dte_transform:      "
        f"{corrected_transforms.get('dte')}"
    )
    print(f"transform_changed:            {transform_changed}")
    print(f"July10_Greek_rows:            {len(rows_by_day[JULY10])}")
    print(f"Aug27_Greek_rows:             {len(rows_by_day[AUG27])}")
    print(f"Aug27_current_chain_rows:     {len(current_rows)}")
    print(
        f"Aug27_original_field_mismatch:"
        f" {original_parity['field_mismatch_counts']}"
    )
    print(
        f"Aug27_corrected_field_mismatch:"
        f" {corrected_parity['field_mismatch_counts']}"
    )
    print(
        f"July10_surface_mismatches:    "
        f"{july_cmp['physical_mismatch_count']}"
    )
    print(
        f"July10_exact_symbols:         "
        f"{july_cmp['exact_physical_symbol_count']}/193"
    )
    print(
        f"Aug27_surface_mismatches:     "
        f"{aug_cmp['physical_mismatch_count']}"
    )
    print(
        f"Aug27_exact_symbols:          "
        f"{aug_cmp['exact_physical_symbol_count']}/193"
    )
    print("quote_files_read:             0")
    print("open_interest_files_read:     0")
    print("merge_symbol_call_count:      0")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"corrected_contract:           {corrected_contract_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
