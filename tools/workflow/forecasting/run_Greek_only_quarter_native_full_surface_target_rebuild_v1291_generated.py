
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import inspect
import io
import json
import math
import multiprocessing as mp
import os
import re
import shutil
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.291"
MAX_DAY = "2026-08-27"
JULY10 = "2026-07-10"
AUG27 = "2026-08-27"
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
NUM_TOL = 1e-12
HORIZONS = (5, 10, 20, 40, 60)

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_normalized/options_data/"
    "thetadata_option_normalized_authority_v1576"
)

V1195_REL = Path(
    "tools/workflow/forecasting/"
    "run_date_range_historical_surface_panel_v1195.py"
)

V1220_REL = Path(
    "tools/workflow/forecasting/"
    "run_full_physical_surface_targets_v1220.py"
)

V1285_TRANSFORM_REL = Path(
    "artifacts/current_run/04_date_native_dte_reconciliation_v1290/"
    "Greek_backbone_date_native_transform_contract_v1290_compat_for_v1291.json"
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
    "04_Greek_only_quarter_native_full_surface_targets_v1291"
)

PHYSICAL_TOKENS = (
    "atm", "skew", "term", "iv", "vol", "expiry", "expiration",
    "dte", "delta", "contract", "strike", "call", "put", "near", "far",
)

_WORKER_V1195 = None
_WORKER_TRANSFORMS = None
_WORKER_DATE_PATH = None


def disk_guard(repo: Path, phase: str) -> dict[str, Any]:
    free = shutil.disk_usage(repo).free / (1024 ** 3)
    post_reserve = free - DISK_RESERVE_GIB

    record = {
        "phase": phase,
        "disk_free_gib": round(free, 3),
        "reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": round(post_reserve, 3),
        "hard_floor_gib": DISK_FLOOR_GIB,
    }

    print(
        json.dumps(record, sort_keys=True),
        flush=True,
    )

    if post_reserve < DISK_FLOOR_GIB:
        raise RuntimeError(
            f"disk safety floor failed in {phase}: "
            f"{post_reserve:.3f} GiB after reserve"
        )

    return record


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


try:
    import orjson as _orjson

    def json_loads(data):
        return _orjson.loads(data)

    JSON_BACKEND = "orjson"

except Exception:
    def json_loads(data):
        if isinstance(data, bytes):
            data = data.decode("utf-8", errors="ignore")
        return json.loads(data)

    JSON_BACKEND = "stdlib_json"


def open_zst_binary(path: Path):
    try:
        import zstandard as zstd

        raw = path.open("rb")
        reader = zstd.ZstdDecompressor().stream_reader(raw)

        class Ctx:
            def __enter__(self):
                return reader

            def __exit__(self, exc_type, exc, tb):
                try:
                    reader.close()
                finally:
                    raw.close()

        return Ctx()

    except ImportError:
        from compression import zstd
        return zstd.open(path, mode="rb")


def iter_zst_lines(path: Path):
    with open_zst_binary(path) as raw:
        buf = io.BufferedReader(raw)

        for line in buf:
            yield line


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
                return date(
                    int(s[:4]),
                    int(s[4:6]),
                    int(s[6:8]),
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
    parsed = 0

    for line in iter_zst_lines(path):
        s = line.strip()

        if not s:
            continue

        try:
            obj = json_loads(s)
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
        raise RuntimeError(
            f"no date path discovered in {path}"
        )

    ranked = sorted(
        scores.items(),
        key=lambda kv: (kv[0][1], kv[1]),
        reverse=True,
    )

    return ranked[0][0][0]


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
            day = normalize_day(value)

            if day is not None:
                expiration = day

        if strike is None and "strike" in low:
            x = norm_strike(value)

            if x is not None:
                strike = x

        if side is None and any(
            token in low
            for token in (
                "option_type",
                "right",
                "call_put",
                "put_call",
            )
        ):
            value_side = norm_side(value)

            if value_side is not None:
                side = value_side

    return {
        "symbol": row_symbol(row),
        "expiration": expiration,
        "strike": strike,
        "side": side,
    }


def identity(row: dict[str, Any]) -> tuple[Any, ...] | None:
    fields = identity_fields(row)

    if any(
        fields[key] is None
        for key in (
            "symbol",
            "expiration",
            "strike",
            "side",
        )
    ):
        return None

    return (
        fields["symbol"],
        fields["expiration"],
        fields["strike"],
        fields["side"],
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
    decision_day: str,
):
    kind = transform["kind"]

    if kind == "direct_path":
        return raw_flat.get(transform["raw_path"])

    if kind == "scaled_numeric":
        x = numeric(
            raw_flat.get(
                transform["raw_path"]
            )
        )

        if x is None:
            return None

        return (
            x * transform["scale"]
            + transform["offset"]
        )

    if kind == "categorical_map":
        raw_value = raw_flat.get(
            transform["raw_path"]
        )

        if raw_value is None:
            return None

        return transform["mapping"].get(
            str(raw_value)
        )

    if kind == "dte_calendar_formula":
        return (
            date.fromisoformat(key[1])
            - date.fromisoformat(decision_day)
        ).days

    if kind == "occ_formula":
        symbol, expiration, strike, side = key
        expiry = date.fromisoformat(expiration)
        strike_int = int(round(float(strike) * 1000))
        body = (
            f"{expiry:%y%m%d}"
            f"{side}"
            f"{strike_int:08d}"
        )
        variant = transform["variant"]

        if variant == "occ_padded":
            return f"{symbol:<6}{body}"

        if variant == "occ_compact":
            return f"{symbol}{body}"

        if variant == "occ_padded_nospace":
            return (
                f"{symbol:<6}{body}"
            ).replace(" ", "")

    raise RuntimeError(
        f"unsupported v1285 transform: {transform}"
    )


def direct_contract_id(
    symbol: str,
    expiration: str,
    right: str,
    strike: float,
) -> str:
    return (
        f"{symbol}|"
        f"{expiration}|"
        f"{right}|"
        f"{strike:.8f}"
    )


def call_surface(
    fn,
    rows: list[dict[str, Any]],
    symbol: str,
    decision_day: str,
):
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
            "quote_date",
            "decision_date",
            "as_of",
        ):
            kwargs[name] = decision_day

        elif low == "date":
            annotation = str(
                param.annotation
            )

            kwargs[name] = (
                date.fromisoformat(
                    decision_day
                )
                if (
                    "date" in annotation.lower()
                    and "str" not in annotation.lower()
                )
                else decision_day
            )

        elif param.default is inspect._empty:
            unknown.append(name)

    if unknown:
        raise RuntimeError(
            "unmapped required surface_from_rows args "
            f"{unknown}; signature={sig}"
        )

    return fn(**kwargs)


def extract_surface(
    value: Any,
    symbol: str,
    decision_day: str,
) -> dict[str, Any] | None:
    if value is None:
        return None

    if isinstance(value, dict):
        text = " ".join(
            str(key).lower()
            for key in value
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
            row.setdefault(
                "symbol",
                symbol,
            )
            row.setdefault(
                "quote_date",
                decision_day,
            )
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
                row.setdefault(
                    "symbol",
                    symbol,
                )
                row.setdefault(
                    "quote_date",
                    decision_day,
                )
                return row

    if isinstance(value, (list, tuple)):
        for child in value:
            if isinstance(child, dict):
                row = extract_surface(
                    child,
                    symbol,
                    decision_day,
                )

                if row is not None:
                    return row

    return None


def worker_init(
    v1195_text: str,
    transforms: dict[str, Any],
    date_path: list[str],
):
    global _WORKER_V1195
    global _WORKER_TRANSFORMS
    global _WORKER_DATE_PATH

    _WORKER_V1195 = load_module(
        f"sf_v1195_greek_native_worker_{os.getpid()}",
        Path(v1195_text),
    )
    _WORKER_TRANSFORMS = transforms
    _WORKER_DATE_PATH = tuple(date_path)


def process_symbol_quarter(payload):
    path_text, symbol, max_day = payload
    path = Path(path_text)
    rows_by_day = defaultdict(list)
    source_row_count = 0
    projected_row_count = 0
    invalid_identity_count = 0
    json_error_count = 0

    started = time.perf_counter()

    try:
        for line in iter_zst_lines(path):
            s = line.strip()

            if not s:
                continue

            try:
                raw = json_loads(s)
            except Exception:
                json_error_count += 1
                continue

            if not isinstance(raw, dict):
                continue

            decision_day = normalize_day(
                get_path(
                    raw,
                    _WORKER_DATE_PATH,
                )
            )

            if (
                decision_day is None
                or decision_day > max_day
            ):
                continue

            source_row_count += 1
            raw["__file_symbol"] = symbol
            key = identity(raw)

            if key is None:
                invalid_identity_count += 1
                continue

            raw_flat = flatten_paths(raw)
            projected = dict(raw)
            projected.setdefault(
                "symbol",
                symbol,
            )

            for target, transform in _WORKER_TRANSFORMS.items():
                projected[target] = apply_transform(
                    transform,
                    raw_flat,
                    key,
                    decision_day,
                )

            expiration = str(
                projected["expiration"]
            )
            right = str(
                projected["right"]
            )
            strike = float(
                projected["strike"]
            )

            projected["contract_id"] = (
                direct_contract_id(
                    symbol,
                    expiration,
                    right,
                    strike,
                )
            )
            projected["decision_date"] = decision_day
            projected["quote_date"] = decision_day

            rows_by_day[
                decision_day
            ].append(
                projected
            )
            projected_row_count += 1

        surfaces = []
        surface_error_count = 0

        for decision_day in sorted(rows_by_day):
            rows = rows_by_day[
                decision_day
            ]

            try:
                value = call_surface(
                    _WORKER_V1195.surface_from_rows,
                    rows,
                    symbol,
                    decision_day,
                )

                surface = extract_surface(
                    value,
                    symbol,
                    decision_day,
                )

                if surface is not None:
                    surfaces.append(
                        surface
                    )

            except Exception:
                surface_error_count += 1

        return {
            "symbol": symbol,
            "path": path_text,
            "source_row_count": source_row_count,
            "projected_row_count": projected_row_count,
            "invalid_identity_count": invalid_identity_count,
            "json_error_count": json_error_count,
            "surface_error_count": surface_error_count,
            "surface_row_count": len(surfaces),
            "date_count": len(rows_by_day),
            "first_date": (
                min(rows_by_day)
                if rows_by_day
                else None
            ),
            "last_date": (
                max(rows_by_day)
                if rows_by_day
                else None
            ),
            "surfaces": surfaces,
            "elapsed_seconds": (
                time.perf_counter()
                - started
            ),
            "error": None,
        }

    except Exception as exc:
        return {
            "symbol": symbol,
            "path": path_text,
            "source_row_count": source_row_count,
            "projected_row_count": projected_row_count,
            "invalid_identity_count": invalid_identity_count,
            "json_error_count": json_error_count,
            "surface_error_count": 0,
            "surface_row_count": 0,
            "date_count": 0,
            "first_date": None,
            "last_date": None,
            "surfaces": [],
            "elapsed_seconds": (
                time.perf_counter()
                - started
            ),
            "error": f"{type(exc).__name__}:{exc}",
        }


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

            obj = json.loads(s)

            if isinstance(obj, dict):
                out.append(obj)

    return out


def write_jsonl(
    path: Path,
    rows: list[dict[str, Any]],
):
    tmp = path.with_name(
        path.name
        + f".tmp.pid={os.getpid()}"
    )

    if tmp.exists():
        tmp.unlink()

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with tmp.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        for row in rows:
            fh.write(
                json.dumps(
                    row,
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )

    os.replace(
        tmp,
        path,
    )


def accepted_partition(path: Path) -> dict[str, Any] | None:
    meta = path.with_suffix(
        path.suffix
        + ".accepted.json"
    )

    if (
        not path.is_file()
        or not meta.is_file()
    ):
        return None

    try:
        record = json.loads(
            meta.read_text(
                encoding="utf-8",
            )
        )
    except Exception:
        return None

    if record.get("sha256") != sha256_file(path):
        return None

    return record


def parse_quarter_from_path(path: Path) -> tuple[int, int]:
    year = None
    quarter = None

    for part in path.parts:
        if part.startswith("year="):
            year = int(
                part.split("=", 1)[1]
            )
        elif part.startswith("q="):
            name = part.split("=", 1)[1]
            if "." in name:
                name = name.split(".", 1)[0]
            quarter = int(name)

    if year is None or quarter is None:
        raise RuntimeError(
            f"cannot parse quarter from {path}"
        )

    return year, quarter


def inventory_quarters(
    greek_root: Path,
    symbols: list[str],
) -> dict[tuple[int, int], dict[str, Path]]:
    out = defaultdict(dict)

    for symbol in symbols:
        symbol_root = (
            greek_root
            / f"symbol={symbol}"
        )

        files = sorted(
            symbol_root.glob(
                "year=*/q=*.ndjson.zst"
            )
        )

        if len(files) != 22:
            raise RuntimeError(
                f"{symbol} Greek quarter file count != 22: {len(files)}"
            )

        for path in files:
            key = parse_quarter_from_path(
                path
            )

            if symbol in out[key]:
                raise RuntimeError(
                    f"duplicate Greek quarter for {symbol} {key}"
                )

            out[key][symbol] = path

    if len(out) != 22:
        raise RuntimeError(
            f"unique Greek quarter count != 22: {len(out)}"
        )

    for key, mapping in out.items():
        if len(mapping) != 193:
            raise RuntimeError(
                f"{key} Greek symbol coverage != 193: {len(mapping)}"
            )

    return dict(out)


def build_quarter(
    repo: Path,
    v1195_path: Path,
    transforms: dict[str, Any],
    date_path: tuple[str, ...],
    symbol_paths: dict[str, Path],
    year: int,
    quarter: int,
    output_path: Path,
    workers: int,
) -> dict[str, Any]:
    disk_guard(
        repo,
        f"{year}Q{quarter}_start",
    )

    existing = accepted_partition(
        output_path
    )

    if existing is not None:
        print(
            f"{year}Q{quarter}: reuse accepted "
            f"surface_rows={existing['surface_row_count']} "
            f"dates={existing['date_count']}",
            flush=True,
        )
        return {
            **existing,
            "reused": True,
        }

    tasks = [
        (
            str(symbol_paths[symbol]),
            symbol,
            MAX_DAY,
        )
        for symbol in sorted(symbol_paths)
    ]

    ctx = mp.get_context(
        "spawn"
    )
    started = time.perf_counter()
    surfaces = []
    errors = []
    source_rows = 0
    projected_rows = 0
    invalid_identities = 0
    json_errors = 0
    surface_errors = 0
    elapsed_by_symbol = {}
    dates = set()

    with ctx.Pool(
        processes=max(
            1,
            min(
                workers,
                len(tasks),
            ),
        ),
        initializer=worker_init,
        initargs=(
            str(v1195_path),
            transforms,
            list(date_path),
        ),
    ) as pool:
        for idx, result in enumerate(
            pool.imap_unordered(
                process_symbol_quarter,
                tasks,
                chunksize=1,
            ),
            start=1,
        ):
            if result["error"] is not None:
                errors.append(
                    {
                        "symbol": result["symbol"],
                        "error": result["error"],
                    }
                )

            surfaces.extend(
                result["surfaces"]
            )
            source_rows += int(
                result["source_row_count"]
            )
            projected_rows += int(
                result["projected_row_count"]
            )
            invalid_identities += int(
                result["invalid_identity_count"]
            )
            json_errors += int(
                result["json_error_count"]
            )
            surface_errors += int(
                result["surface_error_count"]
            )
            elapsed_by_symbol[
                result["symbol"]
            ] = result[
                "elapsed_seconds"
            ]

            for row in result["surfaces"]:
                day = row_day(row)

                if day:
                    dates.add(day)

            if (
                idx % 20 == 0
                or idx == len(tasks)
            ):
                print(
                    f"{year}Q{quarter}: "
                    f"{idx:03d}/{len(tasks)} files "
                    f"source_rows={source_rows} "
                    f"surface_rows={len(surfaces)} "
                    f"errors={len(errors)}",
                    flush=True,
                )

    if errors:
        raise RuntimeError(
            f"{year}Q{quarter} worker errors: {errors[:20]}"
        )

    if invalid_identities:
        raise RuntimeError(
            f"{year}Q{quarter} invalid identities: {invalid_identities}"
        )

    if json_errors:
        raise RuntimeError(
            f"{year}Q{quarter} JSON errors: {json_errors}"
        )

    if surface_errors:
        raise RuntimeError(
            f"{year}Q{quarter} surface invocation errors: {surface_errors}"
        )

    surfaces.sort(
        key=lambda row: (
            row_day(row) or "",
            row_symbol(row) or "",
            json.dumps(
                row,
                sort_keys=True,
                default=str,
            ),
        )
    )

    write_jsonl(
        output_path,
        surfaces,
    )

    record = {
        "artifact_type": (
            "signalforge_Greek_only_quarter_native_surface_partition"
        ),
        "runtime_version": VERSION,
        "year": year,
        "quarter": quarter,
        "source_file_count": len(tasks),
        "source_row_count": source_rows,
        "projected_row_count": projected_rows,
        "surface_row_count": len(surfaces),
        "date_count": len(dates),
        "first_date": (
            min(dates)
            if dates
            else None
        ),
        "last_date": (
            max(dates)
            if dates
            else None
        ),
        "runtime_seconds": (
            time.perf_counter()
            - started
        ),
        "slowest_symbols": sorted(
            elapsed_by_symbol.items(),
            key=lambda kv: kv[1],
            reverse=True,
        )[:20],
        "invalid_identity_count": invalid_identities,
        "json_error_count": json_errors,
        "surface_error_count": surface_errors,
        "path": str(output_path),
        "sha256": sha256_file(
            output_path
        ),
        "reused": False,
    }

    meta = output_path.with_suffix(
        output_path.suffix
        + ".accepted.json"
    )

    meta.write_text(
        json.dumps(
            record,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    disk_guard(
        repo,
        f"{year}Q{quarter}_end",
    )

    return record


def row_day(row: dict[str, Any]) -> str | None:
    for key in (
        "quote_date",
        "decision_date",
        "date",
        "day",
    ):
        if key in row:
            value = normalize_day(
                row.get(key)
            )

            if value:
                return value

    return None


def flatten_surface(
    obj: Any,
    prefix: tuple[str, ...] = (),
):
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


def values_equal(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True

    try:
        fa = float(a)
        fb = float(b)

        if (
            math.isfinite(fa)
            and math.isfinite(fb)
        ):
            return (
                abs(fa - fb)
                <= NUM_TOL
            )

    except Exception:
        pass

    return a == b


def physical(path: tuple[str, ...]) -> bool:
    text = ".".join(path).lower()

    return any(
        token in text
        for token in PHYSICAL_TOKENS
    )


def compare_surface_maps(
    candidate: dict[str, dict[str, Any]],
    reference: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    mismatch_total = 0
    exact_symbols = 0
    common_paths = Counter()
    mismatch_paths = Counter()

    for symbol in sorted(
        set(candidate)
        & set(reference)
    ):
        cf = flatten_surface(
            candidate[symbol]
        )
        rf = flatten_surface(
            reference[symbol]
        )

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

    names = list(
        common_paths
    )

    return {
        "candidate_symbol_count": len(candidate),
        "reference_symbol_count": len(reference),
        "missing_candidate_symbols": sorted(
            set(reference)
            - set(candidate)
        ),
        "extra_candidate_symbols": sorted(
            set(candidate)
            - set(reference)
        ),
        "physical_mismatch_count": mismatch_total,
        "exact_physical_symbol_count": exact_symbols,
        "physical_categories_present": {
            "atm": any(
                "atm" in value.lower()
                for value in names
            ),
            "skew": any(
                "skew" in value.lower()
                for value in names
            ),
            "term": any(
                "term" in value.lower()
                for value in names
            ),
        },
        "mismatch_path_counts": (
            mismatch_paths.most_common(100)
        ),
    }


def day_surface_map(
    rows: list[dict[str, Any]],
    decision_day: str,
) -> dict[str, dict[str, Any]]:
    return {
        symbol: row
        for row in rows
        if row_day(row) == decision_day
        and (symbol := row_symbol(row))
    }


def current_chain_reference(
    path: Path,
    v1195_path: Path,
) -> dict[str, dict[str, Any]]:
    rows = read_jsonl(
        path
    )
    grouped = defaultdict(
        list
    )

    for row in rows:
        symbol = row_symbol(
            row
        )

        if symbol:
            grouped[
                symbol
            ].append(
                row
            )

    if len(grouped) != 193:
        raise RuntimeError(
            "current-chain reference symbol count "
            f"!=193: {len(grouped)}"
        )

    v1195 = load_module(
        "sf_v1195_aug27_reference",
        v1195_path,
    )
    out = {}

    for symbol in sorted(grouped):
        value = call_surface(
            v1195.surface_from_rows,
            grouped[symbol],
            symbol,
            AUG27,
        )

        surface = extract_surface(
            value,
            symbol,
            AUG27,
        )

        if surface is not None:
            out[
                symbol
            ] = surface

    return out


def assemble_panel(
    partition_paths: list[Path],
    panel_path: Path,
) -> dict[str, Any]:
    tmp = panel_path.with_name(
        panel_path.name
        + f".tmp.pid={os.getpid()}"
    )

    if tmp.exists():
        tmp.unlink()

    row_count = 0
    symbols = set()
    dates = set()
    rows_per_date = Counter()

    with tmp.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as out:
        for path in partition_paths:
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
                    out.write(
                        json.dumps(
                            row,
                            sort_keys=True,
                            default=str,
                        )
                        + "\n"
                    )

                    row_count += 1
                    symbol = row_symbol(
                        row
                    )
                    day = row_day(
                        row
                    )

                    if symbol:
                        symbols.add(
                            symbol
                        )

                    if day:
                        dates.add(
                            day
                        )
                        rows_per_date[
                            day
                        ] += 1

    os.replace(
        tmp,
        panel_path,
    )

    return {
        "row_count": row_count,
        "symbol_count": len(symbols),
        "date_count": len(dates),
        "first_date": (
            min(dates)
            if dates
            else None
        ),
        "last_date": (
            max(dates)
            if dates
            else None
        ),
        "rows_per_date": dict(
            sorted(
                rows_per_date.items()
            )
        ),
        "sha256": sha256_file(
            panel_path
        ),
    }


def build_by_symbol(
    rows: list[dict[str, Any]],
):
    out = defaultdict(list)

    for row in rows:
        symbol = row_symbol(
            row
        )

        if symbol:
            out[
                symbol
            ].append(
                row
            )

    return dict(out)


def call_build_forward_targets(
    mod,
    surface_rows: list[dict[str, Any]],
):
    fn = mod.build_forward_targets
    sig = inspect.signature(fn)
    kwargs = {}

    by_symbol = build_by_symbol(
        surface_rows
    )
    by_date = defaultdict(
        list
    )

    for row in surface_rows:
        day = row_day(
            row
        )

        if day:
            by_date[
                day
            ].append(
                row
            )

    for name, param in sig.parameters.items():
        low = name.lower()

        if low in (
            "rows",
            "surface_rows",
            "panel_rows",
            "surfaces",
            "observations",
            "surface_panel",
        ):
            kwargs[name] = surface_rows

        elif low in (
            "by_symbol",
            "rows_by_symbol",
            "surface_by_symbol",
            "surfaces_by_symbol",
        ):
            kwargs[name] = by_symbol

        elif low in (
            "by_date",
            "rows_by_date",
            "surface_by_date",
            "surfaces_by_date",
        ):
            kwargs[name] = dict(
                by_date
            )

        elif "horizon" in low:
            kwargs[name] = list(
                HORIZONS
            )

        elif "tolerance" in low:
            kwargs[name] = 4

        elif param.default is inspect._empty:
            raise RuntimeError(
                "unmapped required build_forward_targets arg "
                f"{name}; signature={sig}"
            )

    result = fn(
        **kwargs
    )

    if result is None:
        return []

    if isinstance(
        result,
        list,
    ):
        return [
            row
            for row in result
            if isinstance(
                row,
                dict,
            )
        ]

    if isinstance(
        result,
        tuple,
    ):
        for value in result:
            if isinstance(
                value,
                list,
            ):
                rows = [
                    row
                    for row in value
                    if isinstance(
                        row,
                        dict,
                    )
                ]

                if rows:
                    return rows

    if isinstance(
        result,
        dict,
    ):
        for key in (
            "rows",
            "targets",
            "forward_targets",
            "target_rows",
            "data",
        ):
            value = result.get(
                key
            )

            if isinstance(
                value,
                list,
            ):
                return [
                    row
                    for row in value
                    if isinstance(
                        row,
                        dict,
                    )
                ]

    raise RuntimeError(
        "unsupported build_forward_targets result "
        f"type={type(result).__name__}; signature={sig}"
    )


def target_stats(
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    found = 0
    not_found = 0
    coordinates = Counter()
    horizons = Counter()
    decision_dates = set()
    end_dates = set()

    for row in rows:
        target_found = row.get(
            "target_found"
        )

        if target_found is True:
            found += 1
        elif target_found is False:
            not_found += 1

        coordinate = (
            row.get("coordinate")
            or row.get("target_coordinate")
            or row.get("surface_coordinate")
        )

        if coordinate not in (
            None,
            "",
        ):
            coordinates[
                str(coordinate)
            ] += 1

        horizon = (
            row.get("horizon")
            if row.get("horizon") is not None
            else row.get("horizon_days")
        )

        if horizon is not None:
            horizons[
                str(horizon)
            ] += 1

        day = row_day(
            row
        )

        if day:
            decision_dates.add(
                day
            )

        for key in (
            "target_end_date",
            "future_date",
            "target_date",
            "observation_date",
        ):
            value = normalize_day(
                row.get(key)
            )

            if value:
                end_dates.add(
                    value
                )

    return {
        "row_count": len(rows),
        "target_found_true": found,
        "target_found_false": not_found,
        "coordinate_counts": dict(
            coordinates
        ),
        "horizon_counts": dict(
            horizons
        ),
        "decision_date_count": len(
            decision_dates
        ),
        "first_decision_date": (
            min(decision_dates)
            if decision_dates
            else None
        ),
        "last_decision_date": (
            max(decision_dates)
            if decision_dates
            else None
        ),
        "first_target_end_date": (
            min(end_dates)
            if end_dates
            else None
        ),
        "last_target_end_date": (
            max(end_dates)
            if end_dates
            else None
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=8,
    )
    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    authority = (
        repo
        / AUTHORITY_REL
    )
    greek_root = (
        authority
        / "normalized"
        / "greeks_eod"
    )
    v1195_path = (
        repo
        / V1195_REL
    )
    v1220_path = (
        repo
        / V1220_REL
    )
    transform_path = (
        repo
        / V1285_TRANSFORM_REL
    )
    july_reference_path = (
        repo
        / V1281_REFERENCE_REL
    )
    current_chain_path = (
        repo
        / CURRENT_CHAIN_REL
    )

    for label, path, is_dir in (
        (
            "normalized Greek authority",
            greek_root,
            True,
        ),
        (
            "v1195",
            v1195_path,
            False,
        ),
        (
            "v1220",
            v1220_path,
            False,
        ),
        (
            "v1285 transform contract",
            transform_path,
            False,
        ),
        (
            "v1281 July10 reference",
            july_reference_path,
            False,
        ),
        (
            "current Aug27 chain",
            current_chain_path,
            False,
        ),
    ):
        ok = (
            path.is_dir()
            if is_dir
            else path.is_file()
        )

        if not ok:
            raise RuntimeError(
                f"missing {label}: {path}"
            )

    disk_start = disk_guard(
        repo,
        "v1291_start",
    )

    transform_contract = json.loads(
        transform_path.read_text(
            encoding="utf-8",
        )
    )

    if transform_contract.get(
        "unresolved"
    ) != ["contract_id"]:
        raise RuntimeError(
            "v1291 expects v1285 unresolved contract_id only; "
            f"found {transform_contract.get('unresolved')}"
        )

    transforms = dict(
        transform_contract.get(
            "transforms"
        )
        or {}
    )

    expected_fields = {
        "delta",
        "dte",
        "expiration",
        "implied_volatility",
        "right",
        "strike",
    }

    if set(transforms) != expected_fields:
        raise RuntimeError(
            "unexpected v1285 transform set: "
            f"{sorted(transforms)}"
        )

    july_reference_rows = read_jsonl(
        july_reference_path
    )
    july_reference = {
        symbol: row
        for row in july_reference_rows
        if (symbol := row_symbol(row))
    }

    if len(july_reference) != 193:
        raise RuntimeError(
            "July10 reference symbol count !=193: "
            f"{len(july_reference)}"
        )

    symbols = sorted(
        july_reference
    )

    inventory = inventory_quarters(
        greek_root,
        symbols,
    )

    ordered_quarters = sorted(
        inventory
    )

    sample = inventory[
        ordered_quarters[-1]
    ]["SPY"]

    date_path = discover_date_path(
        sample
    )

    out_dir = (
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    partition_root = (
        out_dir
        / "surface_partitions"
    )

    print(
        "--- Greek-only quarter-native full physical surface + targets "
        "v1.0.289 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"Greek authority:              {greek_root}"
    )
    print(
        f"source quarter files:         {sum(len(v) for v in inventory.values())}"
    )
    print(
        f"quarter count:                {len(ordered_quarters)}"
    )
    print(
        f"symbols:                      {len(symbols)}"
    )
    print(
        f"date path:                    {'.'.join(date_path)}"
    )
    print(
        f"max accepted date:            {MAX_DAY}"
    )
    print(
        f"JSON backend:                 {JSON_BACKEND}"
    )
    print(
        f"workers:                      {args.workers}"
    )
    print(
        "quote reads:                  0"
    )
    print(
        "open-interest reads:          0"
    )
    print(
        "merge_symbol calls:           0"
    )
    print(
        "source mutation:              NO"
    )
    print()

    partition_records = []
    partition_paths = []

    q3_2026_rows = None

    for idx, (
        year,
        quarter,
    ) in enumerate(
        ordered_quarters,
        start=1,
    ):
        output_path = (
            partition_root
            / f"year={year}"
            / f"q={quarter}"
            / "Greek_only_physical_surface_rows_v1291.jsonl"
        )

        print(
            f"--- [{idx:02d}/{len(ordered_quarters):02d}] "
            f"{year}Q{quarter} ---",
            flush=True,
        )

        record = build_quarter(
            repo=repo,
            v1195_path=v1195_path,
            transforms=transforms,
            date_path=date_path,
            symbol_paths=inventory[
                (year, quarter)
            ],
            year=year,
            quarter=quarter,
            output_path=output_path,
            workers=args.workers,
        )

        partition_records.append(
            record
        )
        partition_paths.append(
            output_path
        )

        if (
            year,
            quarter,
        ) == (2026, 3):
            q3_2026_rows = read_jsonl(
                output_path
            )

            candidate_july = day_surface_map(
                q3_2026_rows,
                JULY10,
            )
            july_cmp = compare_surface_maps(
                candidate_july,
                july_reference,
            )

            print()
            print(
                "--- mandatory July10 exact parity ---"
            )
            print(
                f"candidate symbols:            "
                f"{july_cmp['candidate_symbol_count']}"
            )
            print(
                f"physical mismatches:          "
                f"{july_cmp['physical_mismatch_count']}"
            )
            print(
                f"exact symbols:                "
                f"{july_cmp['exact_physical_symbol_count']}/193"
            )

            if (
                july_cmp[
                    "candidate_symbol_count"
                ]
                != 193
                or july_cmp[
                    "physical_mismatch_count"
                ]
                != 0
                or july_cmp[
                    "exact_physical_symbol_count"
                ]
                != 193
            ):
                raise RuntimeError(
                    "July10 Greek-native parity failed: "
                    f"{july_cmp}"
                )

            print()
            print(
                "--- independent Aug27 current-chain parity ---"
            )

            aug_reference = current_chain_reference(
                current_chain_path,
                v1195_path,
            )
            candidate_aug = day_surface_map(
                q3_2026_rows,
                AUG27,
            )
            aug_cmp = compare_surface_maps(
                candidate_aug,
                aug_reference,
            )

            print(
                f"current reference symbols:    {len(aug_reference)}"
            )
            print(
                f"candidate symbols:            "
                f"{aug_cmp['candidate_symbol_count']}"
            )
            print(
                f"physical mismatches:          "
                f"{aug_cmp['physical_mismatch_count']}"
            )
            print(
                f"exact symbols:                "
                f"{aug_cmp['exact_physical_symbol_count']}/"
                f"{len(aug_reference)}"
            )

            if (
                len(aug_reference) != 193
                or aug_cmp[
                    "candidate_symbol_count"
                ]
                != 193
                or aug_cmp[
                    "physical_mismatch_count"
                ]
                != 0
                or aug_cmp[
                    "exact_physical_symbol_count"
                ]
                != 193
            ):
                raise RuntimeError(
                    "Aug27 Greek-native current-chain parity failed: "
                    f"{aug_cmp}"
                )

    if q3_2026_rows is None:
        raise RuntimeError(
            "2026Q3 partition was not produced"
        )

    print()
    print(
        "--- assemble full Greek-only physical surface panel ---"
    )

    panel_path = (
        out_dir
        / "historical_physical_surface_panel_v1291.jsonl"
    )

    panel_stats = assemble_panel(
        partition_paths,
        panel_path,
    )

    print(
        f"panel rows:                   {panel_stats['row_count']}"
    )
    print(
        f"panel symbols:                {panel_stats['symbol_count']}"
    )
    print(
        f"panel dates:                  {panel_stats['date_count']}"
    )
    print(
        f"panel range:                  "
        f"{panel_stats['first_date']} -> {panel_stats['last_date']}"
    )
    print(
        f"July10 rows:                  "
        f"{panel_stats['rows_per_date'].get(JULY10)}"
    )
    print(
        f"Aug27 rows:                   "
        f"{panel_stats['rows_per_date'].get(AUG27)}"
    )

    if panel_stats[
        "symbol_count"
    ] != 193:
        raise RuntimeError(
            f"full panel symbol count !=193: {panel_stats['symbol_count']}"
        )

    if panel_stats[
        "last_date"
    ] != MAX_DAY:
        raise RuntimeError(
            "full panel does not reach Aug27: "
            f"{panel_stats['last_date']}"
        )

    if panel_stats[
        "rows_per_date"
    ].get(
        JULY10
    ) != 193:
        raise RuntimeError(
            "July10 full panel surface count !=193"
        )

    if panel_stats[
        "rows_per_date"
    ].get(
        AUG27
    ) != 193:
        raise RuntimeError(
            "Aug27 full panel surface count !=193"
        )

    disk_guard(
        repo,
        "before_forward_targets",
    )

    print()
    print(
        "--- accepted v1220 forward targets ---"
    )

    v1220 = load_module(
        "sf_v1220_Greek_native_targets",
        v1220_path,
    )

    panel_rows = read_jsonl(
        panel_path
    )

    target_started = time.perf_counter()

    target_rows = call_build_forward_targets(
        v1220,
        panel_rows,
    )

    target_seconds = (
        time.perf_counter()
        - target_started
    )

    targets_path = (
        out_dir
        / "historical_physical_surface_forward_targets_v1291.jsonl"
    )

    write_jsonl(
        targets_path,
        target_rows,
    )

    target_summary = target_stats(
        target_rows
    )

    print(
        f"target rows:                  {target_summary['row_count']}"
    )
    print(
        f"target_found true:            {target_summary['target_found_true']}"
    )
    print(
        f"target decision dates:        "
        f"{target_summary['decision_date_count']}"
    )
    print(
        f"target decision range:        "
        f"{target_summary['first_decision_date']} -> "
        f"{target_summary['last_decision_date']}"
    )
    print(
        f"target end range:             "
        f"{target_summary['first_target_end_date']} -> "
        f"{target_summary['last_target_end_date']}"
    )

    blockers = []

    if not target_rows:
        blockers.append(
            "forward_target_rows_empty"
        )

    if panel_stats[
        "row_count"
    ] <= 0:
        blockers.append(
            "physical_surface_panel_empty"
        )

    if panel_stats[
        "last_date"
    ] != MAX_DAY:
        blockers.append(
            f"panel_last_date_not_aug27:{panel_stats['last_date']}"
        )

    total_source_files = sum(
        int(
            record[
                "source_file_count"
            ]
        )
        for record in partition_records
    )

    if total_source_files != 4246:
        blockers.append(
            f"source_file_read_plan_not_4246:{total_source_files}"
        )

    if not blockers:
        ready = True
        decision = (
            "GREEK_ONLY_QUARTER_NATIVE_FULL_PHYSICAL_SURFACE_AND_TARGET_REBUILD_PROVEN"
        )
        conclusion = (
            "The full historical physical surface has been rebuilt directly from "
            "the normalized Greek authority with exactly one symbol-quarter source "
            "read per physical partition. The seven-field merged schema projection "
            "preserves exact July10 parity and independently preserves exact Aug27 "
            "parity against the accepted current chain. Forward targets were "
            "regenerated with the accepted v1220 semantics. The stale v220 panel "
            "and targets are superseded as the calibration base."
        )
        next_gate = (
            "DERIVE_EXTENDED_TARGET_ELIGIBLE_FORECAST_DATE_MANIFEST"
        )
    else:
        ready = False
        decision = (
            "GREEK_ONLY_QUARTER_NATIVE_FULL_REBUILD_HAS_REPORTED_BLOCKERS"
        )
        conclusion = (
            "Reconcile only the reported final panel/target blocker. Accepted "
            "quarter partitions are SHA-checkpointed and must be reused."
        )
        next_gate = (
            "RECONCILE_ONLY_GREEK_NATIVE_FULL_REBUILD_BLOCKERS"
        )

    disk_end = disk_guard(
        repo,
        "v1291_end",
    )

    summary = {
        "artifact_type": (
            "signalforge_Greek_only_quarter_native_full_surface_target_rebuild_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "architecture": {
            "source": "normalized/greeks_eod",
            "source_file_count": total_source_files,
            "expected_source_file_count": 4246,
            "quarter_count": len(
                ordered_quarters
            ),
            "symbol_count": len(
                symbols
            ),
            "quote_files_read": 0,
            "open_interest_files_read": 0,
            "merge_symbol_call_count": 0,
            "json_backend": JSON_BACKEND,
            "workers": args.workers,
            "date_path": list(
                date_path
            ),
        },
        "transform_contract": {
            "path": str(
                transform_path
            ),
            "sha256": sha256_file(
                transform_path
            ),
            "fields": sorted(
                transforms
            ),
            "contract_id_formula": (
                'f"{symbol}|{exp}|{right}|{strike:.8f}"'
            ),
        },
        "surface_panel": {
            "path": str(
                panel_path
            ),
            **panel_stats,
        },
        "forward_targets": {
            "path": str(
                targets_path
            ),
            "sha256": sha256_file(
                targets_path
            ),
            "runtime_seconds": target_seconds,
            **target_summary,
        },
        "partition_count": len(
            partition_records
        ),
        "partition_records": (
            partition_records
        ),
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "disk_start": disk_start,
        "disk_end": disk_end,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    summary_path = (
        out_dir
        / "Greek_only_quarter_native_full_surface_target_rebuild_summary_v1291.json"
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

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     {ready}"
    )
    print(
        f"decision:                     {decision}"
    )
    print(
        f"Greek_source_files:           {total_source_files}/4246"
    )
    print(
        f"quarter_count:                {len(ordered_quarters)}"
    )
    print(
        f"surface_rows:                 {panel_stats['row_count']}"
    )
    print(
        f"surface_symbols:              {panel_stats['symbol_count']}"
    )
    print(
        f"surface_dates:                {panel_stats['date_count']}"
    )
    print(
        f"surface_range:                "
        f"{panel_stats['first_date']} -> {panel_stats['last_date']}"
    )
    print(
        f"July10_surface_rows:          "
        f"{panel_stats['rows_per_date'].get(JULY10)}"
    )
    print(
        f"Aug27_surface_rows:           "
        f"{panel_stats['rows_per_date'].get(AUG27)}"
    )
    print(
        f"forward_target_rows:          {target_summary['row_count']}"
    )
    print(
        f"target_found_true:            {target_summary['target_found_true']}"
    )
    print(
        "quote_files_read:             0"
    )
    print(
        "open_interest_files_read:     0"
    )
    print(
        "merge_symbol_call_count:      0"
    )
    print(
        f"blocker_count:                {len(blockers)}"
    )

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"conclusion:                   {conclusion}"
    )
    print(
        f"next_gate:                    {next_gate}"
    )
    print(
        f"panel:                        {panel_path}"
    )
    print(
        f"targets:                      {targets_path}"
    )
    print(
        f"summary:                      {summary_path}"
    )

    return 0


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(
        main()
    )
