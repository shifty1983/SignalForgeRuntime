from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import io
import json
import os
import shutil
import sqlite3
import statistics
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator, Mapping

import zstandard as zstd

from signalforge.engines.forecasting import calibrated_replay as calibrated_replay_module
from signalforge.engines.forecasting.calibrated_multi_target import (
    ALL_TARGETS,
    CalibratedMultiTargetForecastingEngine,
)
from signalforge.engines.forecasting.daily_option_state import (
    detect_schema,
    run_duckdb,
)
from signalforge.engines.forecasting.history_from_daily_state import (
    load_daily_state,
    load_regime_series,
    materialize,
    regime_asof,
    validate_history,
)

VERSION = "1.0.57"
ARTIFACT_TYPE = "signalforge_current_forecast_v148_runtime"

REQUIRED_STREAMS = ("at_time_quote", "greeks_eod", "open_interest")
DEFAULT_WORKERS = 10
DEFAULT_HARD_FREE_GIB = 70.0
DEFAULT_MIN_FREE_RAM_GIB = 30.0
HORIZONS = (5, 10, 20, 40, 60)
DECISION_DATE = "2026-08-27"

EXPECTED_DAILY_ROWS = 250_239
EXPECTED_SYMBOLS = 193
EXPECTED_DATES = 1_317
EXPECTED_MIN_DATE = "2021-06-01"
EXPECTED_MAX_DATE = "2026-08-27"

REL_NORM_ROOT = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
REL_NORM_STATE_DB = REL_NORM_ROOT / "state/normalization_state_v1576.sqlite"
REL_OPTION_READY_LOCK = (
    REL_NORM_ROOT / "manifests/option_dataset_incremental_ready_v1020.json"
)
REL_MARKET = Path(
    "artifacts/current_run/00_sources/market_price/"
    "signalforge_qc_replay_market_price_behavior_input.json"
)
REL_FRED = Path(
    "artifacts/current_run/00_sources/fred/signalforge_fred_regime_pipeline.json"
)
REL_01D_SUMMARY = Path(
    "artifacts/current_run/01_state/unified_feature_history/refresh_summary.json"
)
REL_MODEL_MAP = Path(
    "artifacts/target_specific_forecast_refinement_v147_20260822T104703Z/"
    "target_specific_forecast_model_map_v147.json"
)
REL_OUTPUT_ROOT = Path("artifacts/current_run/02_forecast")


@dataclass(frozen=True)
class StreamSource:
    stream: str
    retained_rows: int
    ledger_retained_rows: int
    normalized_path: str
    normalized_sha256: str
    receipt_path: str


@dataclass(frozen=True)
class ShardTask:
    shard_id: str
    quote_rows: int
    source_fingerprint: str
    quote: StreamSource
    greeks: StreamSource
    oi: StreamSource
    output_path: str
    market_prices: dict[str, float]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def json_sha256(payload: Any) -> str:
    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def available_ram_gib() -> float | None:
    try:
        import psutil  # type: ignore
    except Exception:
        return None
    return psutil.virtual_memory().available / (1024 ** 3)


def process_rss_gib() -> float | None:
    try:
        import psutil  # type: ignore
    except Exception:
        return None
    try:
        return psutil.Process(os.getpid()).memory_info().rss / (1024 ** 3)
    except Exception:
        return None


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return value


def atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp, path)


def _first10(value: Any) -> str:
    return str(value or "").strip()[:10]


def _right(value: Any) -> str:
    return str(value or "").strip().upper()


def _strike(value: Any) -> str:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"invalid strike: {value!r}")
    if not d.is_finite():
        raise ValueError(f"non-finite strike: {value!r}")
    n = d.normalize()
    if n == n.to_integral():
        return str(n.quantize(Decimal("1")))
    return format(n, "f")


def contract_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    expiration = _first10(row.get("expiration"))
    right = _right(row.get("right"))
    if not expiration or right not in {"CALL", "PUT"}:
        raise ValueError(
            f"invalid contract identity: expiration={expiration!r} right={right!r}"
        )
    return (expiration, _strike(row.get("strike")), right)


def row_date(row: Mapping[str, Any]) -> str:
    value = _first10(row.get("observation_date"))
    if len(value) != 10:
        raise ValueError(f"missing/invalid observation_date: {row!r}")
    return value


def row_symbol(row: Mapping[str, Any]) -> str:
    value = str(row.get("symbol") or "").strip().upper()
    if not value:
        raise ValueError(f"missing symbol: {row!r}")
    return value


def float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):
        return None
    return out


def iter_zst_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("rb") as raw:
        dctx = zstd.ZstdDecompressor()
        with dctx.stream_reader(raw) as reader:
            text = io.TextIOWrapper(reader, encoding="utf-8-sig")
            for line_number, line in enumerate(text, 1):
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"malformed normalized JSON at {path}:{line_number}: {exc}"
                    ) from exc
                if not isinstance(item, dict):
                    raise ValueError(
                        f"normalized row is not an object at {path}:{line_number}"
                    )
                yield item


def iter_date_groups(path: Path) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    current: str | None = None
    rows: list[dict[str, Any]] = []
    previous: str | None = None

    for item in iter_zst_jsonl(path):
        d = row_date(item)
        if previous is not None and d < previous:
            raise ValueError(
                f"non-monotonic observation_date in {path}: {previous} -> {d}"
            )
        previous = d
        if current is None:
            current = d
        if d != current:
            yield current, rows
            current = d
            rows = []
        rows.append(item)

    if current is not None:
        yield current, rows


def iter_date_groups_promoted(
    path: Path,
    *,
    scratch_parent: Path,
    shard_id: str,
    stream: str,
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    scratch_parent.mkdir(parents=True, exist_ok=True)
    prefix = f"sf02_{shard_id}_{stream}_".replace(":", "_")
    with tempfile.TemporaryDirectory(prefix=prefix, dir=str(scratch_parent)) as td:
        root = Path(td)
        handles: dict[str, Any] = {}
        date_paths: dict[str, Path] = {}
        try:
            for item in iter_zst_jsonl(path):
                d = row_date(item)
                handle = handles.get(d)
                if handle is None:
                    date_path = root / f"{d}.jsonl"
                    handle = date_path.open("w", encoding="utf-8", newline="\n")
                    handles[d] = handle
                    date_paths[d] = date_path
                handle.write(
                    json.dumps(
                        item,
                        sort_keys=False,
                        separators=(",", ":"),
                        default=str,
                    )
                )
                handle.write("\n")
        finally:
            for handle in handles.values():
                handle.close()

        for d in sorted(date_paths):
            rows: list[dict[str, Any]] = []
            with date_paths[d].open("r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        rows.append(json.loads(line))
            yield d, rows


def iter_source_date_groups(
    source: StreamSource,
    *,
    scratch_parent: Path,
    shard_id: str,
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    path = Path(source.normalized_path)
    if source.retained_rows != source.ledger_retained_rows:
        yield from iter_date_groups_promoted(
            path,
            scratch_parent=scratch_parent,
            shard_id=shard_id,
            stream=source.stream,
        )
    else:
        yield from iter_date_groups(path)


class GroupCursor:
    def __init__(self, iterator: Iterator[tuple[str, list[dict[str, Any]]]]):
        self.iterator = iterator
        self.current: tuple[str, list[dict[str, Any]]] | None = None
        self.advance()

    def advance(self) -> None:
        try:
            self.current = next(self.iterator)
        except StopIteration:
            self.current = None


def _consume_aux_before(
    cursor: GroupCursor,
    quote_date: str,
) -> tuple[list[dict[str, Any]], int]:
    orphan_rows = 0
    while cursor.current is not None and cursor.current[0] < quote_date:
        orphan_rows += len(cursor.current[1])
        cursor.advance()
    if cursor.current is not None and cursor.current[0] == quote_date:
        rows = cursor.current[1]
        cursor.advance()
        return rows, orphan_rows
    return [], orphan_rows


def build_unique_map(
    rows: list[dict[str, Any]],
    *,
    expected_symbol: str,
    expected_date: str,
    source_name: str,
) -> dict[tuple[str, str, str], dict[str, Any]]:
    result: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        if row_symbol(row) != expected_symbol:
            raise ValueError(
                f"{source_name} symbol mismatch on {expected_date}: "
                f"{row_symbol(row)} != {expected_symbol}"
            )
        if row_date(row) != expected_date:
            raise ValueError(
                f"{source_name} date mismatch: {row_date(row)} != {expected_date}"
            )
        key = contract_key(row)
        if key in result:
            raise ValueError(
                f"duplicate normalized {source_name} key "
                f"{expected_symbol} {expected_date} {key}"
            )
        result[key] = row
    return result


def source_from_receipt(
    stream: str,
    ledger_retained_rows: int,
    receipt_path: Path,
) -> StreamSource:
    receipt = read_json(receipt_path)
    if str(receipt.get("status") or "").strip().lower() != "complete":
        raise ValueError(f"normalized {stream} receipt is not complete: {receipt_path}")
    if str(receipt.get("stream") or "").strip() != stream:
        raise ValueError(
            f"receipt stream mismatch: expected={stream} "
            f"actual={receipt.get('stream')} path={receipt_path}"
        )
    try:
        retained_rows = int(receipt.get("retained_normalized_rows"))
    except (TypeError, ValueError):
        raise ValueError(
            f"receipt retained_normalized_rows missing/invalid for {stream}: "
            f"{receipt_path}"
        )

    normalized = ((receipt.get("outputs") or {}).get("normalized") or {})
    path = Path(str(normalized.get("path") or ""))
    sha = str(normalized.get("compressed_sha256") or "").strip().lower()
    if not path.is_file():
        raise FileNotFoundError(f"normalized {stream} file missing: {path}")
    if not sha:
        raise ValueError(f"normalized {stream} SHA missing in receipt: {receipt_path}")

    return StreamSource(
        stream=stream,
        retained_rows=retained_rows,
        ledger_retained_rows=int(ledger_retained_rows),
        normalized_path=str(path),
        normalized_sha256=sha,
        receipt_path=str(receipt_path),
    )


def _walk_market_rows(value: Any) -> Iterator[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        symbol = value.get("symbol") or value.get("underlying_symbol")
        day = value.get("date") or value.get("quote_date")
        close = value.get("close")
        if symbol and day and close is not None:
            yield value
            return
        for child in value.values():
            yield from _walk_market_rows(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_market_rows(child)


def load_market_prices(
    path: Path,
) -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    by_symbol: dict[str, dict[str, float]] = {}
    rows = 0
    duplicate_keys = 0
    symbols: set[str] = set()
    dates: set[str] = set()

    for row in _walk_market_rows(raw):
        symbol = str(row.get("symbol") or row.get("underlying_symbol") or "").strip().upper()
        day = str(row.get("date") or row.get("quote_date") or "")[:10]
        close = float_or_none(row.get("close"))
        if not symbol or len(day) != 10 or close is None or close <= 0:
            continue

        target = by_symbol.setdefault(symbol, {})
        if day in target:
            duplicate_keys += 1
        target[day] = close
        rows += 1
        symbols.add(symbol)
        dates.add(day)

    return by_symbol, {
        "row_count": rows,
        "symbol_count": len(symbols),
        "date_count": len(dates),
        "minimum_date": min(dates) if dates else None,
        "maximum_date": max(dates) if dates else None,
        "duplicate_symbol_date_count": duplicate_keys,
    }


def load_inventory(
    repo: Path,
    daily_engine_sha: str,
    market_by_symbol: dict[str, dict[str, float]],
    output_dir: Path,
    selected_shards: set[str] | None,
) -> tuple[list[ShardTask], dict[str, Any]]:
    db = repo / REL_NORM_STATE_DB
    if not db.is_file():
        raise FileNotFoundError(f"normalization state database missing: {db}")

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    inventory = conn.execute(
        """
        SELECT shard_id, stream, status, retained_rows, receipt_path, input_sha256
        FROM ledgers
        ORDER BY shard_id, stream
        """
    ).fetchall()
    conn.close()

    grouped: dict[str, dict[str, sqlite3.Row]] = {}
    complete_count = 0
    for row in inventory:
        if row["status"] == "complete":
            complete_count += 1
        grouped.setdefault(row["shard_id"], {})[row["stream"]] = row

    tasks: list[ShardTask] = []
    blockers: list[str] = []

    for shard_id, streams in sorted(grouped.items()):
        if selected_shards is not None and shard_id not in selected_shards:
            continue

        missing = [s for s in REQUIRED_STREAMS if s not in streams]
        if missing:
            blockers.append(f"{shard_id}:missing_streams:{','.join(missing)}")
            continue

        incomplete = [
            s for s in REQUIRED_STREAMS if streams[s]["status"] != "complete"
        ]
        if incomplete:
            blockers.append(f"{shard_id}:incomplete_streams:{','.join(incomplete)}")
            continue

        sources: dict[str, StreamSource] = {}
        for stream in REQUIRED_STREAMS:
            row = streams[stream]
            sources[stream] = source_from_receipt(
                stream, int(row["retained_rows"]), Path(row["receipt_path"])
            )

        symbol = shard_id.rsplit("_", 1)[0].upper()
        market_prices = dict(market_by_symbol.get(symbol) or {})

        fingerprint_payload = {
            "semantic_contract_version": "02A_daily_option_state_native_compat_v1",
            "daily_option_state_engine_sha256": daily_engine_sha,
            "shard_id": shard_id,
            "streams": {
                stream: {
                    "retained_rows": sources[stream].retained_rows,
                    "normalized_sha256": sources[stream].normalized_sha256,
                    "normalized_path": sources[stream].normalized_path,
                }
                for stream in REQUIRED_STREAMS
            },
            "market_price_symbol_rows_sha256": json_sha256(market_prices),
            "population": "at_time_quote_anchor",
            "join_key": "symbol_observation_date_expiration_strike_right",
            "greek_fields": "implied_vol_delta_volume",
            "oi_field": "open_interest",
            "underlying_price": "current_staged_market_same_day_close",
            "daily_aggregation": "native_daily_option_state.run_duckdb",
        }

        tasks.append(
            ShardTask(
                shard_id=shard_id,
                quote_rows=sources["at_time_quote"].retained_rows,
                source_fingerprint=json_sha256(fingerprint_payload),
                quote=sources["at_time_quote"],
                greeks=sources["greeks_eod"],
                oi=sources["open_interest"],
                output_path=str(output_dir / "partitions" / f"{shard_id}.jsonl"),
                market_prices=market_prices,
            )
        )

    tasks.sort(key=lambda t: (-t.quote_rows, t.shard_id))
    receipt_stream_totals = {
        "at_time_quote": sum(t.quote.retained_rows for t in tasks),
        "greeks_eod": sum(t.greeks.retained_rows for t in tasks),
        "open_interest": sum(t.oi.retained_rows for t in tasks),
    }

    return tasks, {
        "ledger_count": len(inventory),
        "complete_ledger_count": complete_count,
        "shard_count": len(grouped),
        "selected_shard_count": len(tasks),
        "inventory_blockers": blockers,
        "stream_retained_rows": receipt_stream_totals,
        "row_count_authority": "receipt_retained_normalized_rows",
        "work_order": "heavy_first_quote_rows",
    }


def init_resume_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=120.0)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shards (
            shard_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            source_fingerprint TEXT NOT NULL,
            output_path TEXT,
            output_sha256 TEXT,
            output_rows INTEGER,
            quote_rows INTEGER,
            greek_rows INTEGER,
            oi_rows INTEGER,
            quote_without_greek INTEGER,
            quote_without_oi INTEGER,
            missing_market_dates INTEGER,
            elapsed_seconds REAL,
            completed_utc TEXT
        )
        """
    )
    conn.commit()
    return conn


def reusable_result(
    conn: sqlite3.Connection,
    task: ShardTask,
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM shards WHERE shard_id=?", (task.shard_id,)
    ).fetchone()
    if row is None:
        return None
    saved = dict(row)
    if saved.get("status") != "complete":
        return None
    if saved.get("source_fingerprint") != task.source_fingerprint:
        return None
    output_path = Path(str(saved.get("output_path") or ""))
    if not output_path.is_file():
        return None
    expected_sha = str(saved.get("output_sha256") or "")
    if not expected_sha or sha256_file(output_path) != expected_sha:
        return None
    return saved


def persist_result(
    conn: sqlite3.Connection,
    result: Mapping[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO shards (
            shard_id, status, source_fingerprint,
            output_path, output_sha256, output_rows,
            quote_rows, greek_rows, oi_rows,
            quote_without_greek, quote_without_oi,
            missing_market_dates, elapsed_seconds, completed_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(shard_id) DO UPDATE SET
            status=excluded.status,
            source_fingerprint=excluded.source_fingerprint,
            output_path=excluded.output_path,
            output_sha256=excluded.output_sha256,
            output_rows=excluded.output_rows,
            quote_rows=excluded.quote_rows,
            greek_rows=excluded.greek_rows,
            oi_rows=excluded.oi_rows,
            quote_without_greek=excluded.quote_without_greek,
            quote_without_oi=excluded.quote_without_oi,
            missing_market_dates=excluded.missing_market_dates,
            elapsed_seconds=excluded.elapsed_seconds,
            completed_utc=excluded.completed_utc
        """,
        (
            result["shard_id"],
            result["status"],
            result["source_fingerprint"],
            result["output_path"],
            result["output_sha256"],
            result["output_rows"],
            result["quote_rows"],
            result["greek_rows"],
            result["oi_rows"],
            result["quote_without_greek"],
            result["quote_without_oi"],
            result["missing_market_dates"],
            result["elapsed_seconds"],
        ),
    )
    conn.commit()


def _read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError(f"non-object JSONL row {path}:{line_no}")
            yield obj


def process_shard(task: ShardTask) -> dict[str, Any]:
    started = time.time()
    output_path = Path(task.output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    symbol = task.shard_id.rsplit("_", 1)[0].upper()
    scratch_parent = output_path.parent.parent / "_scratch_v1056"
    scratch_parent.mkdir(parents=True, exist_ok=True)

    greek_cursor = GroupCursor(
        iter_source_date_groups(
            task.greeks,
            scratch_parent=scratch_parent,
            shard_id=task.shard_id,
        )
    )
    oi_cursor = GroupCursor(
        iter_source_date_groups(
            task.oi,
            scratch_parent=scratch_parent,
            shard_id=task.shard_id,
        )
    )

    counters = Counter()
    seen_dates: set[str] = set()
    missing_market_dates: set[str] = set()

    prefix = f"sf02compat_{task.shard_id}_".replace(":", "_")
    with tempfile.TemporaryDirectory(
        prefix=prefix,
        dir=str(scratch_parent),
    ) as td:
        td_path = Path(td)
        compat = td_path / "compat.jsonl"
        native_out = td_path / "native_daily_state.jsonl"

        with compat.open("w", encoding="utf-8", newline="\n") as out:
            for observation_date, quote_rows in iter_source_date_groups(
                task.quote,
                scratch_parent=scratch_parent,
                shard_id=task.shard_id,
            ):
                seen_dates.add(observation_date)

                greek_rows, greek_orphans = _consume_aux_before(
                    greek_cursor, observation_date
                )
                oi_rows, oi_orphans = _consume_aux_before(
                    oi_cursor, observation_date
                )
                counters["greek_rows"] += greek_orphans + len(greek_rows)
                counters["oi_rows"] += oi_orphans + len(oi_rows)

                greek_map = build_unique_map(
                    greek_rows,
                    expected_symbol=symbol,
                    expected_date=observation_date,
                    source_name="greeks_eod",
                )
                oi_map = build_unique_map(
                    oi_rows,
                    expected_symbol=symbol,
                    expected_date=observation_date,
                    source_name="open_interest",
                )

                market_price = task.market_prices.get(observation_date)
                if market_price is None:
                    missing_market_dates.add(observation_date)

                quote_keys: set[tuple[str, str, str]] = set()
                for quote in quote_rows:
                    if row_symbol(quote) != symbol:
                        raise ValueError(
                            f"quote symbol mismatch {task.shard_id} {observation_date}"
                        )
                    key = contract_key(quote)
                    if key in quote_keys:
                        raise ValueError(
                            f"duplicate quote key {task.shard_id} "
                            f"{observation_date} {key}"
                        )
                    quote_keys.add(key)
                    greek = greek_map.get(key)
                    oi = oi_map.get(key)

                    if greek is None:
                        counters["quote_without_greek"] += 1
                    if oi is None:
                        counters["quote_without_oi"] += 1

                    row = {
                        "quote_date": observation_date,
                        "underlying_symbol": symbol,
                        "expiration": quote.get("expiration"),
                        "strike": quote.get("strike"),
                        "right": str(quote.get("right") or "").lower(),
                        "bid": float_or_none(quote.get("bid")),
                        "ask": float_or_none(quote.get("ask")),
                        "implied_volatility": (
                            greek.get("implied_vol") if greek is not None else None
                        ),
                        "delta": (
                            greek.get("delta") if greek is not None else None
                        ),
                        "underlying_price": market_price,
                        "volume": (
                            greek.get("volume") if greek is not None else None
                        ),
                        "open_interest": (
                            oi.get("open_interest") if oi is not None else None
                        ),
                    }
                    out.write(
                        json.dumps(
                            row,
                            separators=(",", ":"),
                            sort_keys=True,
                            default=str,
                        )
                    )
                    out.write("\n")
                    counters["quote_rows"] += 1

        while greek_cursor.current is not None:
            counters["greek_rows"] += len(greek_cursor.current[1])
            greek_cursor.advance()
        while oi_cursor.current is not None:
            counters["oi_rows"] += len(oi_cursor.current[1])
            oi_cursor.advance()

        if counters["quote_rows"] != task.quote.retained_rows:
            raise ValueError(
                f"quote row mismatch {task.shard_id}: "
                f"{counters['quote_rows']} != {task.quote.retained_rows}"
            )
        if counters["greek_rows"] != task.greeks.retained_rows:
            raise ValueError(
                f"Greek row mismatch {task.shard_id}: "
                f"{counters['greek_rows']} != {task.greeks.retained_rows}"
            )
        if counters["oi_rows"] != task.oi.retained_rows:
            raise ValueError(
                f"OI row mismatch {task.shard_id}: "
                f"{counters['oi_rows']} != {task.oi.retained_rows}"
            )

        # A physically complete normalized shard may legitimately contain
        # zero at_time_quote rows. Because Forecast daily-state construction is
        # quote-anchored, the correct output for such a shard is zero rows.
        # detect_schema() cannot infer columns from an empty compatibility file,
        # so bypass native aggregation only for this exact zero-population case.
        if counters["quote_rows"] == 0:
            if seen_dates:
                raise ValueError(
                    f"zero quote rows but nonempty quote-date set "
                    f"{task.shard_id}: {sorted(seen_dates)[:10]}"
                )
            native_stats = {
                "row_count": 0,
                "symbol_count": 0,
                "quote_date_count": 0,
                "min_quote_date": None,
                "max_quote_date": None,
                "ready_count": 0,
                "ready_fraction": 0.0,
                "underlying_price_coverage": 0.0,
                "atm_iv_coverage": 0.0,
                "skew_coverage": 0.0,
                "term_structure_coverage": 0.0,
                "liquidity_coverage": 0.0,
                "empty_quote_population": True,
            }
            native_rows = []
        else:
            schema = detect_schema(compat)
            native_stats = run_duckdb(compat, native_out, schema)

            native_rows = list(_read_jsonl(native_out))
            if len(native_rows) != len(seen_dates):
                raise ValueError(
                    f"daily state date-row mismatch {task.shard_id}: "
                    f"native={len(native_rows)} quote_dates={len(seen_dates)}"
                )

        temp_final = output_path.with_suffix(output_path.suffix + ".tmp")
        with temp_final.open("w", encoding="utf-8", newline="\n") as out:
            for row in native_rows:
                row["source_authority"] = (
                    "current_theta_normalized_v1576_plus_current_market_close"
                )
                row["source_shard_id"] = task.shard_id
                row["forecast_daily_state_engine"] = "native_v1.4.3_semantics"
                row["post_r5_policy"] = "not_applicable_current_normalized_authority"
                out.write(
                    json.dumps(
                        row,
                        separators=(",", ":"),
                        sort_keys=True,
                        default=str,
                    )
                )
                out.write("\n")
        os.replace(temp_final, output_path)

    return {
        "shard_id": task.shard_id,
        "status": "complete",
        "source_fingerprint": task.source_fingerprint,
        "output_path": str(output_path),
        "output_sha256": sha256_file(output_path),
        "output_rows": len(seen_dates),
        "quote_rows": int(counters["quote_rows"]),
        "greek_rows": int(counters["greek_rows"]),
        "oi_rows": int(counters["oi_rows"]),
        "quote_without_greek": int(counters["quote_without_greek"]),
        "quote_without_oi": int(counters["quote_without_oi"]),
        "missing_market_dates": len(missing_market_dates),
        "native_stats": native_stats,
        "peak_worker_rss_gib": process_rss_gib(),
        "elapsed_seconds": time.time() - started,
    }


def merge_daily_state(
    tasks: list[ShardTask],
    output_path: Path,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    keys: set[tuple[str, str]] = set()
    duplicate_keys = 0

    for task in sorted(tasks, key=lambda t: t.shard_id):
        part = Path(task.output_path)
        if not part.is_file():
            raise FileNotFoundError(f"missing completed daily-state partition: {part}")
        for row in _read_jsonl(part):
            symbol = str(row.get("underlying_symbol") or "").strip().upper()
            day = str(row.get("quote_date") or "")[:10]
            key = (symbol, day)
            if key in keys:
                duplicate_keys += 1
            else:
                keys.add(key)
            rows.append(row)

    rows.sort(
        key=lambda r: (
            str(r.get("quote_date") or ""),
            str(r.get("underlying_symbol") or ""),
        )
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_suffix(output_path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as out:
        for row in rows:
            out.write(
                json.dumps(
                    row,
                    separators=(",", ":"),
                    sort_keys=True,
                    default=str,
                )
            )
            out.write("\n")
    os.replace(tmp, output_path)

    symbols = {
        str(r.get("underlying_symbol") or "").strip().upper()
        for r in rows
        if r.get("underlying_symbol")
    }
    dates = {
        str(r.get("quote_date") or "")[:10]
        for r in rows
        if r.get("quote_date")
    }
    underlying_present = sum(r.get("underlying_price") is not None for r in rows)
    atm_present = sum(r.get("atm_iv") is not None for r in rows)
    skew_present = sum(r.get("skew") is not None for r in rows)
    term_present = sum(r.get("term_structure") is not None for r in rows)
    liquidity_present = sum(
        r.get("median_relative_spread") is not None for r in rows
    )
    ready = sum(r.get("daily_option_state_quality") == "ready" for r in rows)

    total = len(rows)
    return {
        "row_count": total,
        "symbol_count": len(symbols),
        "date_count": len(dates),
        "minimum_date": min(dates) if dates else None,
        "maximum_date": max(dates) if dates else None,
        "duplicate_symbol_date_count": duplicate_keys,
        "gldm_present": "GLDM" in symbols,
        "ready_count": ready,
        "ready_fraction": ready / total if total else 0.0,
        "underlying_price_coverage": underlying_present / total if total else 0.0,
        "atm_iv_coverage": atm_present / total if total else 0.0,
        "skew_coverage": skew_present / total if total else 0.0,
        "term_structure_coverage": term_present / total if total else 0.0,
        "liquidity_coverage": liquidity_present / total if total else 0.0,
        "output_sha256": sha256_file(output_path),
    }


def patch_history_provenance(native_path: Path, final_path: Path) -> dict[str, Any]:
    rows = 0
    symbols: set[str] = set()
    horizons = Counter()
    min_feature = None
    max_target = None
    chronology_violations = 0

    tmp = final_path.with_suffix(final_path.suffix + ".tmp")
    with native_path.open("r", encoding="utf-8-sig") as src, tmp.open(
        "w", encoding="utf-8", newline="\n"
    ) as out:
        for line_no, line in enumerate(src, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"non-object history row {native_path}:{line_no}")

            provenance = dict(row.get("provenance") or {})
            provenance["materializer"] = "forecast_history_from_daily_state_v1.4.4"
            provenance["daily_state_authority"] = (
                "current_theta_normalized_v1576_plus_current_market_close"
            )
            provenance["post_r5_policy"] = (
                "not_applicable_current_normalized_authority"
            )
            provenance["current_workflow_stage"] = "02_forecast"
            row["provenance"] = provenance

            feature = str(row.get("feature_as_of") or "")
            target = str(row.get("target_end") or "")
            try:
                fdt = datetime.fromisoformat(feature.replace("Z", "+00:00"))
                tdt = datetime.fromisoformat(target.replace("Z", "+00:00"))
                if not fdt < tdt:
                    chronology_violations += 1
            except Exception:
                chronology_violations += 1

            rows += 1
            symbols.add(str(row.get("symbol") or "").strip().upper())
            horizons[int(row.get("horizon_days"))] += 1
            min_feature = feature if min_feature is None or feature < min_feature else min_feature
            max_target = target if max_target is None or target > max_target else max_target

            out.write(
                json.dumps(
                    row,
                    separators=(",", ":"),
                    sort_keys=True,
                    default=str,
                )
            )
            out.write("\n")

    os.replace(tmp, final_path)
    return {
        "row_count": rows,
        "symbol_count": len(symbols),
        "horizon_counts": dict(sorted(horizons.items())),
        "minimum_feature_as_of": min_feature,
        "maximum_target_end": max_target,
        "chronology_violation_count": chronology_violations,
        "sha256": sha256_file(final_path),
    }


def _validation_blockers(validation: Any) -> list[str]:
    if isinstance(validation, Mapping):
        blockers = validation.get("blockers")
        if isinstance(blockers, list):
            return [str(x) for x in blockers]
        if validation.get("is_ready") is False:
            return ["native_history_validation_not_ready"]
    if isinstance(validation, list):
        return [str(x) for x in validation]
    return []


def build_forecast_history(
    repo: Path,
    daily_state_path: Path,
    out_dir: Path,
) -> tuple[Path, dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    fred = repo / REL_FRED
    if not fred.is_file():
        raise FileNotFoundError(f"current staged FRED missing: {fred}")

    daily_state, daily_load_stats = load_daily_state(daily_state_path)
    regime_days, regime_labels, regime_stats = load_regime_series(fred)

    native_path = out_dir / "_native_forecast_history_rows_v144.jsonl"
    final_path = out_dir / "signalforge_forecast_history_rows_v144_current.jsonl"

    materialize_stats = materialize(
        daily_state,
        native_path,
        HORIZONS,
        regime_days,
        regime_labels,
    )

    patch_stats = patch_history_provenance(native_path, final_path)
    native_path.unlink(missing_ok=True)

    validation = validate_history(final_path)
    blockers = _validation_blockers(validation)
    if patch_stats["chronology_violation_count"] != 0:
        blockers.append(
            f"history_chronology_violations:"
            f"{patch_stats['chronology_violation_count']}"
        )
    if patch_stats["symbol_count"] != EXPECTED_SYMBOLS:
        blockers.append(
            f"history_symbol_count:{patch_stats['symbol_count']}!="
            f"{EXPECTED_SYMBOLS}"
        )
    if blockers:
        raise RuntimeError(
            "02B Forecast history physical gate failed:\n  "
            + "\n  ".join(blockers)
        )

    summary = {
        "artifact_type": "signalforge_current_forecast_history_v144",
        "is_ready": True,
        "decision": "FORECAST_HISTORY_READY",
        "daily_state": str(daily_state_path),
        "fred_regime": str(fred),
        "daily_load_stats": daily_load_stats,
        "regime_stats": regime_stats,
        "materialize_stats": materialize_stats,
        "patch_stats": patch_stats,
        "validation": validation,
        "output_path": str(final_path),
        "output_sha256": patch_stats["sha256"],
    }
    atomic_json(out_dir / "forecast_history_summary.json", summary)
    return final_path, summary


def build_frozen_v148_forecast(
    repo: Path,
    history_path: Path,
    out_dir: Path,
    decision_date_text: str,
) -> tuple[Path, dict[str, Any]]:
    model_map = repo / REL_MODEL_MAP
    fred = repo / REL_FRED
    if not model_map.is_file():
        raise FileNotFoundError(f"frozen v1.4.7 model map missing: {model_map}")
    if not fred.is_file():
        raise FileNotFoundError(f"current staged FRED missing: {fred}")

    model_obj = read_json(model_map)
    raw_map = model_obj.get("model_map")
    if not isinstance(raw_map, Mapping):
        raise RuntimeError("frozen model map lacks model_map object")

    missing_model_keys = [
        f"{target}:{horizon}"
        for target in ALL_TARGETS
        for horizon in HORIZONS
        if f"{target}:{horizon}" not in raw_map
    ]
    if missing_model_keys:
        raise RuntimeError(
            "frozen model map missing required keys: "
            + ", ".join(missing_model_keys[:20])
        )

    decision_day = date.fromisoformat(decision_date_text)
    as_of = datetime(
        decision_day.year,
        decision_day.month,
        decision_day.day,
        23,
        59,
        59,
        tzinfo=timezone.utc,
    )

    regime_days, regime_labels, regime_stats = load_regime_series(fred)
    regime = regime_asof(regime_days, regime_labels, decision_day)
    engine = CalibratedMultiTargetForecastingEngine.from_frozen_files(
        history_path, model_map
    )

    DecisionContext = calibrated_replay_module.DecisionContext
    MarketState = calibrated_replay_module.MarketState

    out_dir.mkdir(parents=True, exist_ok=True)
    output_path = out_dir / "signalforge_calibrated_forecast_replay_v148.jsonl"
    temp = output_path.with_suffix(output_path.suffix + ".tmp")

    forecasts = 0
    symbols: set[str] = set()
    policy_counts = Counter()
    missing_fields = Counter()
    chronology_failures = 0
    failures: list[dict[str, Any]] = []

    fields = (
        "expected_return",
        "probability_up",
        "expected_absolute_move",
        "realized_volatility",
        "implied_volatility_change",
        "iv_realized_spread",
        "skew_forecast",
        "term_structure_forecast",
        "downside_tail",
        "upside_tail",
        "drawdown_before_upside",
    )

    with temp.open("w", encoding="utf-8", newline="\n") as fh:
        for symbol in sorted(engine.history_store.symbols):
            for horizon in HORIZONS:
                context = DecisionContext(
                    as_of=as_of,
                    symbol=symbol,
                    decision_id=(
                        f"calibrated-v148-{decision_day.isoformat()}-"
                        f"{symbol}-{horizon}"
                    ),
                    metadata={"forecast_horizon_days": horizon},
                )
                state = MarketState(
                    as_of=as_of,
                    symbol=symbol,
                    regime=regime,
                )

                try:
                    fc = engine.forecast(context, state)
                except Exception as exc:
                    text = str(exc)
                    if "Chronology violation" in text:
                        chronology_failures += 1
                    failures.append(
                        {
                            "symbol": symbol,
                            "horizon": horizon,
                            "error": f"{type(exc).__name__}:{exc}",
                        }
                    )
                    continue

                payload = {
                    "decision_date": decision_day.isoformat(),
                    "symbol": symbol,
                    "horizon_days": horizon,
                    "regime": regime,
                    "forecast": {
                        "expected_return": fc.expected_return,
                        "probability_up": fc.probability_up,
                        "expected_absolute_move": fc.expected_absolute_move,
                        "realized_volatility": fc.realized_volatility,
                        "implied_volatility_change": fc.implied_volatility_change,
                        "iv_realized_spread": fc.iv_realized_spread,
                        "skew_forecast": fc.skew_forecast,
                        "term_structure_forecast": fc.term_structure_forecast,
                        "downside_tail": fc.downside_tail,
                        "upside_tail": fc.upside_tail,
                        "drawdown_before_upside": fc.drawdown_before_upside,
                    },
                    "auxiliary": fc.auxiliary,
                    "provenance": fc.provenance,
                }

                diagnostics = (
                    (fc.auxiliary or {}).get("calibration_diagnostics")
                    if isinstance(fc.auxiliary, Mapping)
                    else None
                )
                if isinstance(diagnostics, Mapping):
                    for target, detail in diagnostics.items():
                        if isinstance(detail, Mapping):
                            policy = detail.get("policy")
                            if policy is not None:
                                policy_counts[f"{target}:{policy}"] += 1

                for field in fields:
                    if payload["forecast"].get(field) is None:
                        missing_fields[field] += 1

                fh.write(
                    json.dumps(
                        payload,
                        separators=(",", ":"),
                        sort_keys=True,
                        default=str,
                    )
                )
                fh.write("\n")
                forecasts += 1
                symbols.add(symbol)

    os.replace(temp, output_path)

    expected_forecasts = len(engine.history_store.symbols) * len(HORIZONS)
    blockers: list[str] = []
    if len(engine.history_store.symbols) != EXPECTED_SYMBOLS:
        blockers.append(
            f"history_store_symbol_count:{len(engine.history_store.symbols)}!="
            f"{EXPECTED_SYMBOLS}"
        )
    if forecasts != expected_forecasts:
        blockers.append(
            f"forecast_count:{forecasts}!={expected_forecasts}"
        )
    if chronology_failures:
        blockers.append(f"chronology_failure_count:{chronology_failures}")
    if failures:
        blockers.append(f"forecast_failure_count:{len(failures)}")
    if sum(missing_fields.values()) != 0:
        blockers.append(
            f"missing_forecast_field_count:{sum(missing_fields.values())}"
        )

    summary = {
        "artifact_type": "signalforge_calibrated_multi_target_forecast_replay",
        "version": "1.4.8",
        "runtime_version": VERSION,
        "decision_date": decision_day.isoformat(),
        "state_regime": regime,
        "forecast_count": forecasts,
        "expected_forecast_count": expected_forecasts,
        "symbol_count": len(symbols),
        "history_store_symbol_count": len(engine.history_store.symbols),
        "horizon_count": len(HORIZONS),
        "chronology_failure_count": chronology_failures,
        "failure_count": len(failures),
        "failures": failures[:100],
        "missing_field_counts": dict(sorted(missing_fields.items())),
        "policy_application_counts": dict(sorted(policy_counts.items())),
        "strategy_selection_used": False,
        "current_workflow_changed": False,
        "history": str(history_path),
        "history_sha256": sha256_file(history_path),
        "model_map": str(model_map),
        "model_map_sha256": sha256_file(model_map),
        "fred_regime": str(fred),
        "fred_regime_sha256": sha256_file(fred),
        "regime_stats": regime_stats,
        "is_ready": not blockers,
        "blockers": blockers,
        "decision": (
            "FROZEN_FORECAST_V148_READY"
            if not blockers
            else "FROZEN_FORECAST_V148_BLOCKED"
        ),
        "output_path": str(output_path),
        "output_sha256": sha256_file(output_path),
    }
    atomic_json(out_dir / "calibrated_multi_target_forecast_replay_summary.json", summary)

    if blockers:
        raise RuntimeError(
            "02C frozen Forecast v1.4.8 physical gate failed:\n  "
            + "\n  ".join(blockers)
        )
    return output_path, summary


def run_02a(
    repo: Path,
    output_dir: Path,
    workers: int,
    selected_shards: set[str] | None,
    hard_free_gib: float,
    min_free_ram_gib: float,
) -> tuple[Path | None, dict[str, Any]]:
    market_path = repo / REL_MARKET
    if not market_path.is_file():
        raise FileNotFoundError(f"current staged Market missing: {market_path}")

    market_by_symbol, market_stats = load_market_prices(market_path)

    import signalforge.engines.forecasting.daily_option_state as daily_module

    daily_engine_path = Path(str(daily_module.__file__)).resolve()
    daily_engine_sha = sha256_file(daily_engine_path)

    output_dir.mkdir(parents=True, exist_ok=True)
    tasks, inventory = load_inventory(
        repo,
        daily_engine_sha,
        market_by_symbol,
        output_dir,
        selected_shards,
    )

    if inventory["inventory_blockers"]:
        raise RuntimeError(
            "02A normalized inventory blockers:\n  "
            + "\n  ".join(inventory["inventory_blockers"][:50])
        )
    if not tasks:
        raise RuntimeError("02A no selected normalized shards")

    resume = init_resume_db(output_dir / "resume_v1056.sqlite")

    reusable: list[dict[str, Any]] = []
    pending: list[ShardTask] = []
    for task in tasks:
        saved = reusable_result(resume, task)
        if saved is not None:
            reusable.append(saved)
        else:
            pending.append(task)

    print("\n--- 02A current Forecast numeric daily state ---")
    print(f"selected shards:       {len(tasks):,}")
    print(f"reused shards:         {len(reusable):,}")
    print(f"pending shards:        {len(pending):,}")
    print(f"workers:               {workers}")
    print(f"market rows:           {market_stats['row_count']:,}")
    print(f"market symbols:        {market_stats['symbol_count']}")
    print(f"market dates:          {market_stats['date_count']:,}")
    print(f"work order:            heavy-first")
    print(f"daily engine:          {daily_engine_path}")

    results = list(reusable)
    if pending:
        if free_gib(repo) < hard_free_gib:
            raise RuntimeError("02A disk safety floor violated before workers")
        ram = available_ram_gib()
        if ram is not None and ram < min_free_ram_gib:
            raise RuntimeError(
                f"02A RAM safety floor violated: {ram:.2f} GiB < "
                f"{min_free_ram_gib:.2f} GiB"
            )

        with cf.ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(process_shard, task): task for task in pending}
            done_count = len(reusable)
            for future in cf.as_completed(futures):
                task = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    raise RuntimeError(
                        f"02A shard failed {task.shard_id}: "
                        f"{type(exc).__name__}: {exc}"
                    ) from exc
                persist_result(resume, result)
                results.append(result)
                done_count += 1
                if done_count % 25 == 0 or done_count == len(tasks):
                    print(
                        f"02A daily-state shards: {done_count:,}/{len(tasks):,}"
                    )

    resume.close()

    if selected_shards is not None:
        summary = {
            "artifact_type": "signalforge_02A_numeric_daily_state_canary",
            "runtime_version": VERSION,
            "is_ready": True,
            "decision": "FORECAST_NUMERIC_DAILY_STATE_CANARY_READY",
            "inventory": inventory,
            "market_stats": market_stats,
            "selected_shards": sorted(selected_shards),
            "completed_shard_count": len(results),
            "results": results,
        }
        atomic_json(output_dir / "02A_canary_summary.json", summary)
        return None, summary

    final_path = output_dir / "signalforge_daily_option_market_state_v143_current.jsonl"
    merge = merge_daily_state(tasks, final_path)

    blockers: list[str] = []
    checks = [
        ("row_count", merge["row_count"], EXPECTED_DAILY_ROWS),
        ("symbol_count", merge["symbol_count"], EXPECTED_SYMBOLS),
        ("date_count", merge["date_count"], EXPECTED_DATES),
        ("minimum_date", merge["minimum_date"], EXPECTED_MIN_DATE),
        ("maximum_date", merge["maximum_date"], EXPECTED_MAX_DATE),
        ("duplicate_symbol_date_count", merge["duplicate_symbol_date_count"], 0),
        ("gldm_present", merge["gldm_present"], False),
    ]
    for label, actual, expected in checks:
        if actual != expected:
            blockers.append(f"{label}:{actual!r}!={expected!r}")

    summary = {
        "artifact_type": "signalforge_02A_current_numeric_daily_state",
        "runtime_version": VERSION,
        "is_ready": not blockers,
        "decision": (
            "FORECAST_NUMERIC_DAILY_STATE_READY"
            if not blockers
            else "FORECAST_NUMERIC_DAILY_STATE_BLOCKED"
        ),
        "inventory": inventory,
        "market_stats": market_stats,
        "completed_shard_count": len(results),
        "merge": merge,
        "source_contract": {
            "quote_population": "at_time_quote",
            "greeks_enrichment": "greeks_eod exact contract key",
            "open_interest_enrichment": "open_interest exact contract key",
            "underlying_price": "current staged Market same-day close",
            "daily_aggregation": "native daily_option_state v1.4.3 run_duckdb",
        },
        "daily_engine_path": str(daily_engine_path),
        "daily_engine_sha256": daily_engine_sha,
        "output_path": str(final_path),
        "output_sha256": merge["output_sha256"],
        "blockers": blockers,
    }
    atomic_json(output_dir / "daily_option_market_state_summary.json", summary)

    if blockers:
        raise RuntimeError(
            "02A numeric daily state physical gate failed:\n  "
            + "\n  ".join(blockers)
        )

    return final_path, summary


def run_full(
    repo: Path,
    workers: int,
    hard_free_gib: float,
    min_free_ram_gib: float,
) -> int:
    output_root = repo / REL_OUTPUT_ROOT
    daily_dir = output_root / "02A_numeric_daily_state"
    history_dir = output_root / "02B_forecast_history"
    frozen_dir = output_root / "02C_frozen_v148"

    for required in (
        repo / REL_OPTION_READY_LOCK,
        repo / REL_MARKET,
        repo / REL_FRED,
        repo / REL_01D_SUMMARY,
        repo / REL_MODEL_MAP,
    ):
        if not required.is_file():
            raise FileNotFoundError(f"required current/frozen authority missing: {required}")

    state_summary = read_json(repo / REL_01D_SUMMARY)
    if (
        state_summary.get("is_ready") is not True
        or state_summary.get("decision") != "UNIFIED_STATE_FEATURE_HISTORY_READY"
    ):
        raise RuntimeError("accepted 01D physical summary is not ready")

    print("\n--- run current Forecast stage 02 v1.0.56 ---")
    print(f"repository root:        {repo}")
    print(f"decision date:          {DECISION_DATE}")
    print(f"02A workers:            {workers}")
    print("02B workers:            1")
    print("02C workers:            1")
    print("02C rationale:          965 scores; load frozen history once")
    print(f"hard disk floor:        {hard_free_gib:.2f} GiB")
    print(f"minimum free RAM:       {min_free_ram_gib:.2f} GiB")
    print(f"frozen model map:       {repo / REL_MODEL_MAP}")
    print("tracker mutation:       none")

    if free_gib(repo) < hard_free_gib:
        raise RuntimeError("Stage 02 disk safety floor violated")

    daily_path, daily_summary = run_02a(
        repo,
        daily_dir,
        workers,
        None,
        hard_free_gib,
        min_free_ram_gib,
    )
    assert daily_path is not None

    history_path, history_summary = build_forecast_history(
        repo,
        daily_path,
        history_dir,
    )
    forecast_path, forecast_summary = build_frozen_v148_forecast(
        repo,
        history_path,
        frozen_dir,
        DECISION_DATE,
    )

    stage_summary = {
        "artifact_type": ARTIFACT_TYPE,
        "runtime_version": VERSION,
        "is_ready": True,
        "decision": "FORECAST_FROZEN_V148_READY",
        "decision_date": DECISION_DATE,
        "02A": {
            "decision": daily_summary["decision"],
            "output_path": str(daily_path),
            "output_sha256": sha256_file(daily_path),
            "row_count": daily_summary["merge"]["row_count"],
            "symbol_count": daily_summary["merge"]["symbol_count"],
            "date_count": daily_summary["merge"]["date_count"],
            "underlying_price_coverage": daily_summary["merge"][
                "underlying_price_coverage"
            ],
            "atm_iv_coverage": daily_summary["merge"]["atm_iv_coverage"],
            "skew_coverage": daily_summary["merge"]["skew_coverage"],
            "term_structure_coverage": daily_summary["merge"][
                "term_structure_coverage"
            ],
        },
        "02B": {
            "decision": history_summary["decision"],
            "output_path": str(history_path),
            "output_sha256": sha256_file(history_path),
            "row_count": history_summary["patch_stats"]["row_count"],
            "symbol_count": history_summary["patch_stats"]["symbol_count"],
            "chronology_violation_count": history_summary["patch_stats"][
                "chronology_violation_count"
            ],
        },
        "02C": {
            "decision": forecast_summary["decision"],
            "output_path": str(forecast_path),
            "output_sha256": sha256_file(forecast_path),
            "forecast_count": forecast_summary["forecast_count"],
            "symbol_count": forecast_summary["symbol_count"],
            "horizon_count": forecast_summary["horizon_count"],
            "chronology_failure_count": forecast_summary[
                "chronology_failure_count"
            ],
            "missing_field_counts": forecast_summary["missing_field_counts"],
            "state_regime": forecast_summary["state_regime"],
        },
        "frozen_policy": {
            "model_map": str(repo / REL_MODEL_MAP),
            "model_map_sha256": sha256_file(repo / REL_MODEL_MAP),
            "forecast_engine": str(
                Path(
                    CalibratedMultiTargetForecastingEngine.__module__.replace(
                        ".", os.sep
                    )
                )
            ),
            "semantics_changed": False,
        },
        "current_data_only": True,
        "historical_data_artifacts_reused": False,
        "tracker_mutated": False,
        "next_gate": "ACCEPT_02_FORECAST_THEN_RUN_03_OPPORTUNITY_V1_5_19",
        "created_utc": utc_now(),
    }
    atomic_json(output_root / "forecast_stage_summary.json", stage_summary)

    print("\n--- Stage 02 Forecast compact ---")
    print("is_ready:                  True")
    print("decision:                  FORECAST_FROZEN_V148_READY")
    print(f"decision date:             {DECISION_DATE}")
    print(f"02A daily rows:            {daily_summary['merge']['row_count']:,}")
    print(f"02A symbols:               {daily_summary['merge']['symbol_count']}")
    print(f"02A dates:                 {daily_summary['merge']['date_count']:,}")
    print(
        f"02A underlying coverage:   "
        f"{daily_summary['merge']['underlying_price_coverage']:.6f}"
    )
    print(
        f"02A ATM IV coverage:       "
        f"{daily_summary['merge']['atm_iv_coverage']:.6f}"
    )
    print(
        f"02A skew coverage:         "
        f"{daily_summary['merge']['skew_coverage']:.6f}"
    )
    print(
        f"02A term coverage:         "
        f"{daily_summary['merge']['term_structure_coverage']:.6f}"
    )
    print(
        f"02B history rows:          "
        f"{history_summary['patch_stats']['row_count']:,}"
    )
    print(
        f"02B chronology violations: "
        f"{history_summary['patch_stats']['chronology_violation_count']}"
    )
    print(f"02C forecasts:             {forecast_summary['forecast_count']:,}")
    print(f"02C symbols:               {forecast_summary['symbol_count']}")
    print(f"02C horizons:              {forecast_summary['horizon_count']}")
    print(
        f"02C chronology failures:   "
        f"{forecast_summary['chronology_failure_count']}"
    )
    print(
        f"02C missing fields:        "
        f"{sum(forecast_summary['missing_field_counts'].values())}"
    )
    print(f"02C state regime:          {forecast_summary['state_regime']}")
    print(f"output root:               {output_root}")
    print(
        "next gate:                 "
        "ACCEPT_02_FORECAST_THEN_RUN_03_OPPORTUNITY_V1_5_19"
    )
    return 0


def run_canary(
    repo: Path,
    shard: str,
    hard_free_gib: float,
) -> int:
    out = repo / REL_OUTPUT_ROOT / "_canary_v1056" / shard
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    print("\n--- Stage 02A bounded numeric-state canary v1.0.56 ---")
    print(f"repository root: {repo}")
    print(f"shard:           {shard}")
    print(f"output:          {out}")

    _, summary = run_02a(
        repo,
        out,
        1,
        {shard},
        hard_free_gib,
        0.0,
    )

    result = summary["results"][0]
    part = Path(result["output_path"])
    rows = list(_read_jsonl(part))
    symbols = sorted(
        {
            str(r.get("underlying_symbol") or "").strip().upper()
            for r in rows
        }
    )
    dates = sorted(
        {
            str(r.get("quote_date") or "")[:10]
            for r in rows
        }
    )

    blockers: list[str] = []
    if result["status"] != "complete":
        blockers.append("shard_not_complete")
    if symbols != [shard.rsplit("_", 1)[0].upper()]:
        blockers.append(f"symbol_mismatch:{symbols}")
    if result["output_rows"] != len(dates):
        blockers.append("output_rows_date_count_mismatch")
    if result["quote_rows"] <= 0:
        blockers.append("quote_population_empty")

    canary = {
        "artifact_type": "signalforge_02A_current_numeric_daily_state_canary",
        "runtime_version": VERSION,
        "is_ready": not blockers,
        "decision": (
            "FORECAST_NUMERIC_DAILY_STATE_CANARY_READY"
            if not blockers
            else "FORECAST_NUMERIC_DAILY_STATE_CANARY_BLOCKED"
        ),
        "shard": shard,
        "result": result,
        "symbols": symbols,
        "date_count": len(dates),
        "minimum_date": min(dates) if dates else None,
        "maximum_date": max(dates) if dates else None,
        "blockers": blockers,
    }
    atomic_json(out / "canary_acceptance.json", canary)

    print("\n--- 02A canary compact ---")
    print(f"is_ready:              {canary['is_ready']}")
    print(f"decision:              {canary['decision']}")
    print(f"shard:                 {shard}")
    print(f"quote rows:            {result['quote_rows']:,}")
    print(f"Greek rows:            {result['greek_rows']:,}")
    print(f"OI rows:               {result['oi_rows']:,}")
    print(f"daily rows:            {result['output_rows']:,}")
    print(f"date range:            {canary['minimum_date']} .. {canary['maximum_date']}")
    print(f"quote without Greeks:  {result['quote_without_greek']:,}")
    print(f"quote without OI:      {result['quote_without_oi']:,}")
    print(f"missing Market dates:  {result['missing_market_dates']:,}")
    print(f"blockers:              {len(blockers)}")
    return 0 if not blockers else 2


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--mode", choices=("canary", "full"), required=True)
    p.add_argument("--shard", default="QQQ_2026Q3")
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--hard-free-gib", type=float, default=DEFAULT_HARD_FREE_GIB)
    p.add_argument(
        "--min-free-ram-gib",
        type=float,
        default=DEFAULT_MIN_FREE_RAM_GIB,
    )
    args = p.parse_args()

    repo = args.repo.resolve()

    if args.mode == "canary":
        return run_canary(repo, args.shard, args.hard_free_gib)

    return run_full(
        repo,
        max(1, int(args.workers)),
        float(args.hard_free_gib),
        float(args.min_free_ram_gib),
    )


if __name__ == "__main__":
    raise SystemExit(main())
