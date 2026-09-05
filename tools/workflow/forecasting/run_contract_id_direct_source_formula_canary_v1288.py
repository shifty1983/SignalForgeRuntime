
from __future__ import annotations

import argparse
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

VERSION = "1.0.288"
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

V1285_TRANSFORM_REL = Path(
    "artifacts/current_run/04_greek_backbone_exact_transform_canary_v1285/"
    "Greek_backbone_exact_transform_contract_v1285.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_contract_id_direct_source_formula_canary_v1288"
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
        f[key] is None
        for key in ("symbol", "expiration", "strike", "side")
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


def apply_transform(
    transform: dict[str, Any],
    raw_flat: dict[str, Any],
    key: tuple[Any, ...],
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


def direct_contract_id(
    symbol: str,
    expiration: str,
    right: str,
    strike: float,
) -> str:
    # Exact accepted v1120 line 201:
    # contract_id = f"{symbol}|{exp}|{right}|{strike:.8f}"
    return f"{symbol}|{expiration}|{right}|{strike:.8f}"


def validate_contract_ids(rows: list[dict[str, Any]]) -> dict[str, Any]:
    compared = 0
    equal = 0
    mismatch_sample = []

    for row in rows:
        symbol = row.get("symbol")
        expiration = row.get("expiration")
        right = row.get("right")
        strike = numeric(row.get("strike"))
        target = row.get("contract_id")

        if (
            symbol in (None, "")
            or expiration in (None, "")
            or right in (None, "")
            or strike is None
            or target in (None, "")
        ):
            continue

        candidate = direct_contract_id(
            str(symbol),
            str(expiration),
            str(right),
            strike,
        )

        compared += 1

        if candidate == str(target):
            equal += 1
        elif len(mismatch_sample) < 20:
            mismatch_sample.append(
                {
                    "symbol": symbol,
                    "expiration": expiration,
                    "right": right,
                    "strike": strike,
                    "candidate": candidate,
                    "target": target,
                }
            )

    return {
        "compared": compared,
        "equal": equal,
        "ratio": equal / compared if compared else 0.0,
        "mismatch_sample": mismatch_sample,
    }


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
    v1195_path = repo / V1195_REL
    merged_path = repo / V192_CHAIN_REL
    reference_path = repo / V1281_REFERENCE_REL
    transform_path = repo / V1285_TRANSFORM_REL

    for label, path, is_dir in (
        ("authority", authority, True),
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
    transform_contract = json.loads(
        transform_path.read_text(encoding="utf-8")
    )

    if len(merged_rows) != 174036:
        raise RuntimeError(
            f"accepted merged row count != 174036: {len(merged_rows)}"
        )

    if transform_contract.get("unresolved") != ["contract_id"]:
        raise RuntimeError(
            "v1288 expects unresolved=['contract_id']; "
            f"found {transform_contract.get('unresolved')}"
        )

    transforms = dict(transform_contract.get("transforms") or {})

    reference = {
        row_symbol(row): row
        for row in reference_rows
        if row_symbol(row)
    }

    if len(reference) != 193:
        raise RuntimeError(f"reference surface != 193 symbols: {len(reference)}")

    print("--- direct v1120 contract_id formula canary v1.0.288 ---")
    print(f"repository root:              {repo}")
    print(f"accepted merged rows:         {len(merged_rows)}")
    print(
        'accepted formula:             '
        'f"{symbol}|{exp}|{right}|{strike:.8f}"'
    )
    print(f"v1285 transforms:             {sorted(transforms)}")
    print("source mutation:              NO")
    print()

    started = time.perf_counter()

    formula_validation = validate_contract_ids(merged_rows)

    print("--- exact accepted contract_id validation ---")
    print(f"compared:                     {formula_validation['compared']}")
    print(f"equal:                        {formula_validation['equal']}")
    print(f"ratio:                        {formula_validation['ratio']:.12f}")

    if (
        formula_validation["compared"] != 174036
        or formula_validation["equal"] != 174036
    ):
        raise RuntimeError(
            "direct accepted contract_id formula did not reproduce all rows: "
            f"{formula_validation}"
        )

    greek_root = authority / "normalized" / "greeks_eod"
    sample = (
        greek_root
        / "symbol=SPY"
        / "year=2026"
        / "q=3.ndjson.zst"
    )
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

    greek_row_count = sum(
        len(rows)
        for rows in greek_by_symbol.values()
    )

    if greek_row_count != 174036:
        raise RuntimeError(
            f"Greek July10 rows != 174036: {greek_row_count}"
        )

    v1195 = load_module(
        "sf_v1195_direct_contract_id_canary",
        v1195_path,
    )

    candidate = {}
    generation_errors = {}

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

            # Use the already proven transformed canonical fields.
            exp = str(row["expiration"])
            right = str(row["right"])
            strike = float(row["strike"])

            row["contract_id"] = direct_contract_id(
                symbol,
                exp,
                right,
                strike,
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
            generation_errors[symbol] = (
                f"{type(exc).__name__}:{exc}"
            )

        if idx % 25 == 0 or idx == len(symbols):
            print(
                f"surface: {idx:03d}/{len(symbols)} "
                f"ready={len(candidate)} "
                f"errors={len(generation_errors)}",
                flush=True,
            )

    comparison = compare_surfaces(
        candidate,
        reference,
    )

    blockers = []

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
            f"physical_surface_mismatches:"
            f"{comparison['physical_mismatch_count']}"
        )

    if comparison["exact_physical_symbol_count"] != 193:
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
            "CONTRACT_ID_DIRECT_FORMULA_AND_GREEK_SURFACE_PARITY_PROVEN"
        )
        conclusion = (
            "The exact accepted v1120 contract_id expression reproduces all "
            "174,036 accepted July10 contract IDs. Combined with the six v1285 "
            "Greek field transforms, the unchanged accepted v1195 surface logic "
            "reproduces all 193 July10 physical surfaces exactly. The optimized "
            "Greek-only symbol-quarter historical architecture is authorized."
        )
        next_gate = (
            "BUILD_GREEK_ONLY_QUARTER_NATIVE_FULL_SURFACE_TARGET_REBUILD"
        )
    else:
        ready = False
        decision = (
            "CONTRACT_ID_DIRECT_FORMULA_SURFACE_PARITY_HAS_REPORTED_BLOCKER"
        )
        conclusion = (
            "The contract_id constructor itself is exact. Reconcile only the "
            "reported projected-row surface parity blocker; do not reopen "
            "contract_id provenance or the old merged historical architecture."
        )
        next_gate = (
            "RECONCILE_ONLY_PROJECTED_GREEK_SURFACE_PARITY_BLOCKER"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    candidate_path = (
        out_dir
        / "Greek_only_direct_contract_id_surface_candidate_v1288.jsonl"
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
            "signalforge_contract_id_direct_source_formula_canary_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "accepted_contract_id_formula": (
            'f"{symbol}|{exp}|{right}|{strike:.8f}"'
        ),
        "formula_validation": formula_validation,
        "v1285_transforms": transforms,
        "Greek_rows": greek_row_count,
        "candidate_surface_symbols": len(candidate),
        "comparison": comparison,
        "generation_error_count": len(generation_errors),
        "generation_errors": generation_errors,
        "Greek_file_count": len(tasks),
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
        / "contract_id_direct_source_formula_canary_summary_v1288.json"
    )
    evidence_path = (
        out_dir
        / "contract_id_direct_source_formula_canary_evidence_v1288.json"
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
    print(
        f"contract_id_equal_count:      "
        f"{formula_validation['equal']}/{formula_validation['compared']}"
    )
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
    print(f"candidate:                    {candidate_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
