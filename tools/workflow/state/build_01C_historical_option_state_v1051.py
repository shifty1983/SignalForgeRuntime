from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator, Mapping

import zstandard as zstd

from signalforge.engines.options_behavior.option_behavior_state import (
    HISTORICAL_REPLAY_MODE,
    build_signalforge_option_behavior_state,
    to_legacy_historical_row,
)

VERSION = "1.0.51"
ARTIFACT_TYPE = "signalforge_01C_streaming_historical_option_state"
REQUIRED_STREAMS = ("at_time_quote", "greeks_eod", "open_interest")
DEFAULT_WORKERS = 10
DEFAULT_HARD_FREE_GIB = 70.0
DEFAULT_MIN_FREE_RAM_GIB = 30.0

REL_NORM_ROOT = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
REL_STATE_DB = REL_NORM_ROOT / "state/normalization_state_v1576.sqlite"
REL_STAGE_ROOT = Path("artifacts/current_run/01_state/option_behavior")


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
    legacy_source_fingerprint: str
    quote: StreamSource
    greeks: StreamSource
    oi: StreamSource
    output_path: str
    engine_source_sha256: str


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
    """Fast path for normalized sources already ordered by observation_date."""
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
    """Bounded external date regrouping for incrementally promoted sources.

    Incremental Q3 promotion preserved the exact normalized rows but can append
    promoted decision dates in a non-monotonic physical order.  Option State
    is date-local, so physical file order is not semantic.  This fallback
    streams the promoted source once into temporary per-date files, then yields
    one date group at a time in chronological order.

    Only receipt/SQLite count-drift sources use this path; the historical
    authority retains the original direct-streaming fast path.
    """
    scratch_parent.mkdir(parents=True, exist_ok=True)

    prefix = f"sf01c_{shard_id}_{stream}_".replace(":", "_")
    with tempfile.TemporaryDirectory(
        prefix=prefix,
        dir=str(scratch_parent),
    ) as td:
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

    # All 579 receipt/SQLite count drifts belong to incrementally promoted
    # stream-ledgers.  Those files may be physically append-ordered rather
    # than observation-date ordered.
    if source.retained_rows != source.ledger_retained_rows:
        yield from iter_date_groups_promoted(
            path,
            scratch_parent=scratch_parent,
            shard_id=shard_id,
            stream=source.stream,
        )
        return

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


def build_logical_rows(
    quote_rows: list[dict[str, Any]],
    greek_rows: list[dict[str, Any]],
    oi_rows: list[dict[str, Any]],
    *,
    symbol: str,
    observation_date: str,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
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

    quote_keys: set[tuple[str, str, str]] = set()
    logical: list[dict[str, Any]] = []
    matched_greeks = 0
    matched_oi = 0

    for quote in quote_rows:
        if row_symbol(quote) != symbol:
            raise ValueError(
                f"quote symbol mismatch on {observation_date}: "
                f"{row_symbol(quote)} != {symbol}"
            )
        if row_date(quote) != observation_date:
            raise ValueError(
                f"quote date mismatch: {row_date(quote)} != {observation_date}"
            )

        key = contract_key(quote)
        if key in quote_keys:
            raise ValueError(
                f"duplicate normalized quote key "
                f"{symbol} {observation_date} {key}"
            )
        quote_keys.add(key)

        greek = greek_map.get(key)
        oi = oi_map.get(key)
        if greek is not None:
            matched_greeks += 1
        if oi is not None:
            matched_oi += 1

        bid = float_or_none(quote.get("bid"))
        ask = float_or_none(quote.get("ask"))
        spread_pct = None
        if bid is not None and ask is not None:
            mid = (bid + ask) / 2.0
            if mid > 0:
                spread_pct = (ask - bid) / mid

        logical.append(
            {
                "symbol": symbol,
                "observation_date": observation_date,
                "expiration": quote.get("expiration"),
                "strike": quote.get("strike"),
                "right": quote.get("right"),
                "timestamp": quote.get("timestamp"),
                "bid": bid,
                "ask": ask,
                "spread_pct": spread_pct,
                "implied_volatility": (
                    greek.get("implied_vol") if greek is not None else None
                ),
                "volume": greek.get("volume") if greek is not None else None,
                "open_interest": (
                    oi.get("open_interest") if oi is not None else None
                ),
            }
        )

    stats = {
        "quote_rows": len(quote_rows),
        "greek_rows": len(greek_rows),
        "oi_rows": len(oi_rows),
        "matched_greeks": matched_greeks,
        "matched_oi": matched_oi,
        "quote_without_greek": len(quote_rows) - matched_greeks,
        "quote_without_oi": len(quote_rows) - matched_oi,
        "greek_only_rows": len(set(greek_map) - quote_keys),
        "oi_only_rows": len(set(oi_map) - quote_keys),
    }
    return logical, stats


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


def source_from_receipt(
    stream: str,
    ledger_retained_rows: int,
    receipt_path: Path,
) -> StreamSource:
    """Resolve physical row authority from the promoted normalized receipt."""
    receipt = json.loads(receipt_path.read_text(encoding="utf-8-sig"))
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
    if retained_rows < 0:
        raise ValueError(
            f"receipt retained_normalized_rows negative for {stream}: {receipt_path}"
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


def process_shard(task: ShardTask) -> dict[str, Any]:
    started = time.time()
    output_path = Path(task.output_path)
    symbol = task.shard_id.rsplit("_", 1)[0].upper()

    scratch_parent = output_path.parent.parent / "_scratch_v1051"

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
    output_items: list[dict[str, Any]] = []
    seen_dates: set[str] = set()
    peak_rss = process_rss_gib()

    for observation_date, quote_rows in iter_source_date_groups(
        task.quote,
        scratch_parent=scratch_parent,
        shard_id=task.shard_id,
    ):
        if observation_date in seen_dates:
            raise ValueError(
                f"non-contiguous duplicate quote date in {task.shard_id}: {observation_date}"
            )
        seen_dates.add(observation_date)

        greek_rows, greek_orphan_before = _consume_aux_before(
            greek_cursor, observation_date
        )
        oi_rows, oi_orphan_before = _consume_aux_before(
            oi_cursor, observation_date
        )
        counters["greek_only_rows"] += greek_orphan_before
        counters["oi_only_rows"] += oi_orphan_before
        counters["greek_total_rows"] += greek_orphan_before + len(greek_rows)
        counters["oi_total_rows"] += oi_orphan_before + len(oi_rows)

        logical_rows, stats = build_logical_rows(
            quote_rows,
            greek_rows,
            oi_rows,
            symbol=symbol,
            observation_date=observation_date,
        )
        counters.update(stats)

        artifact = build_signalforge_option_behavior_state(
            logical_rows,
            mode=HISTORICAL_REPLAY_MODE,
        )
        if not artifact.get("is_ready"):
            raise ValueError(
                f"Option State engine blocked for {task.shard_id} "
                f"{observation_date}: {artifact.get('blockers')}"
            )

        items = list(artifact.get("option_behavior_items") or [])
        if len(items) != 1:
            raise ValueError(
                f"expected exactly one Option State row for "
                f"{task.shard_id} {observation_date}, got {len(items)}"
            )
        item = items[0]
        if str(item.get("symbol") or "").upper() != symbol:
            raise ValueError(
                f"engine symbol mismatch for {task.shard_id} {observation_date}"
            )
        if str(item.get("date") or "") != observation_date:
            raise ValueError(
                f"engine date mismatch for {task.shard_id} {observation_date}"
            )
        if int(item.get("option_row_count") or 0) != len(quote_rows):
            raise ValueError(
                f"engine row-count mismatch for {task.shard_id} {observation_date}: "
                f"engine={item.get('option_row_count')} quote={len(quote_rows)}"
            )

        output_items.append(item)
        counters["state_rows"] += 1
        current_rss = process_rss_gib()
        if current_rss is not None:
            peak_rss = current_rss if peak_rss is None else max(peak_rss, current_rss)

    while greek_cursor.current is not None:
        n = len(greek_cursor.current[1])
        counters["greek_only_rows"] += n
        counters["greek_total_rows"] += n
        greek_cursor.advance()
    while oi_cursor.current is not None:
        n = len(oi_cursor.current[1])
        counters["oi_only_rows"] += n
        counters["oi_total_rows"] += n
        oi_cursor.advance()

    if counters["quote_rows"] != task.quote.retained_rows:
        raise ValueError(
            f"quote retained-row mismatch for {task.shard_id}: "
            f"read={counters['quote_rows']} receipt={task.quote.retained_rows}"
        )
    if counters["greek_total_rows"] != task.greeks.retained_rows:
        raise ValueError(
            f"Greeks retained-row mismatch for {task.shard_id}: "
            f"accounted={counters['greek_total_rows']} "
            f"receipt={task.greeks.retained_rows}"
        )
    if counters["oi_total_rows"] != task.oi.retained_rows:
        raise ValueError(
            f"OI retained-row mismatch for {task.shard_id}: "
            f"accounted={counters['oi_total_rows']} "
            f"receipt={task.oi.retained_rows}"
        )

    summed_option_rows = sum(
        int(item.get("option_row_count") or 0) for item in output_items
    )
    if summed_option_rows != task.quote.retained_rows:
        raise ValueError(
            f"Option State quote-population conservation failed for {task.shard_id}: "
            f"state_option_rows={summed_option_rows} quote_rows={task.quote.retained_rows}"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    h = hashlib.sha256()
    with tmp_path.open("wb") as f:
        for item in output_items:
            raw = (
                json.dumps(item, sort_keys=True, separators=(",", ":"), default=str)
                + "\n"
            ).encode("utf-8")
            f.write(raw)
            h.update(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, output_path)

    return {
        "shard_id": task.shard_id,
        "status": "complete",
        "source_fingerprint": task.source_fingerprint,
        "output_path": str(output_path),
        "output_sha256": h.hexdigest(),
        "output_rows": len(output_items),
        "minimum_date": min(seen_dates) if seen_dates else None,
        "maximum_date": max(seen_dates) if seen_dates else None,
        "quote_rows": int(counters["quote_rows"]),
        "matched_greeks": int(counters["matched_greeks"]),
        "matched_oi": int(counters["matched_oi"]),
        "quote_without_greek": int(counters["quote_without_greek"]),
        "quote_without_oi": int(counters["quote_without_oi"]),
        "greek_only_rows": int(counters["greek_only_rows"]),
        "oi_only_rows": int(counters["oi_only_rows"]),
        "promoted_order_regroup_stream_count": sum(
            1
            for source in (task.quote, task.greeks, task.oi)
            if source.retained_rows != source.ledger_retained_rows
        ),
        "peak_worker_rss_gib": peak_rss,
        "elapsed_seconds": time.time() - started,
    }


def init_state_db(path: Path) -> sqlite3.Connection:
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
            matched_greeks INTEGER,
            matched_oi INTEGER,
            quote_without_greek INTEGER,
            quote_without_oi INTEGER,
            greek_only_rows INTEGER,
            oi_only_rows INTEGER,
            peak_worker_rss_gib REAL,
            elapsed_seconds REAL,
            completed_utc TEXT
        )
        """
    )
    conn.commit()
    return conn


def reusable_result(conn: sqlite3.Connection, task: ShardTask) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM shards WHERE shard_id=?", (task.shard_id,)
    ).fetchone()
    if row is None:
        return None
    saved = dict(row)
    if saved.get("status") != "complete":
        return None
    saved_fingerprint = str(saved.get("source_fingerprint") or "")
    fingerprint_is_current = saved_fingerprint == task.source_fingerprint
    fingerprint_is_v1049 = saved_fingerprint == task.legacy_source_fingerprint
    if not (fingerprint_is_current or fingerprint_is_v1049):
        return None
    output_path = Path(str(saved.get("output_path") or ""))
    if not output_path.is_file():
        return None
    expected_sha = str(saved.get("output_sha256") or "")
    if not expected_sha or sha256_file(output_path) != expected_sha:
        return None
    if fingerprint_is_v1049 and not fingerprint_is_current:
        conn.execute(
            "UPDATE shards SET source_fingerprint=? WHERE shard_id=?",
            (task.source_fingerprint, task.shard_id),
        )
        conn.commit()
        saved["source_fingerprint"] = task.source_fingerprint
    return saved


def persist_result(conn: sqlite3.Connection, result: Mapping[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO shards (
            shard_id, status, source_fingerprint,
            output_path, output_sha256, output_rows,
            quote_rows, matched_greeks, matched_oi,
            quote_without_greek, quote_without_oi,
            greek_only_rows, oi_only_rows,
            peak_worker_rss_gib, elapsed_seconds, completed_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(shard_id) DO UPDATE SET
            status=excluded.status,
            source_fingerprint=excluded.source_fingerprint,
            output_path=excluded.output_path,
            output_sha256=excluded.output_sha256,
            output_rows=excluded.output_rows,
            quote_rows=excluded.quote_rows,
            matched_greeks=excluded.matched_greeks,
            matched_oi=excluded.matched_oi,
            quote_without_greek=excluded.quote_without_greek,
            quote_without_oi=excluded.quote_without_oi,
            greek_only_rows=excluded.greek_only_rows,
            oi_only_rows=excluded.oi_only_rows,
            peak_worker_rss_gib=excluded.peak_worker_rss_gib,
            elapsed_seconds=excluded.elapsed_seconds,
            completed_utc=excluded.completed_utc
        """,
        (
            result["shard_id"], result["status"], result["source_fingerprint"],
            result["output_path"], result["output_sha256"], result["output_rows"],
            result["quote_rows"], result["matched_greeks"], result["matched_oi"],
            result["quote_without_greek"], result["quote_without_oi"],
            result["greek_only_rows"], result["oi_only_rows"],
            result.get("peak_worker_rss_gib"), result.get("elapsed_seconds"),
        ),
    )
    conn.commit()


def load_inventory(
    repo: Path,
    engine_source_sha256: str,
    output_dir: Path,
    selected_shards: set[str] | None,
) -> tuple[list[ShardTask], dict[str, Any]]:
    db = repo / REL_STATE_DB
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

    if not inventory:
        raise ValueError("normalization ledger inventory is empty")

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
        incomplete = [s for s in REQUIRED_STREAMS if streams[s]["status"] != "complete"]
        if incomplete:
            blockers.append(f"{shard_id}:incomplete_streams:{','.join(incomplete)}")
            continue

        sources: dict[str, StreamSource] = {}
        for stream in REQUIRED_STREAMS:
            row = streams[stream]
            sources[stream] = source_from_receipt(
                stream, int(row["retained_rows"]), Path(row["receipt_path"])
            )

        fingerprint_payload = {
            "semantic_contract_version": "01C_quote_anchor_receipt_authority_v1",
            "engine_source_sha256": engine_source_sha256,
            "shard_id": shard_id,
            "streams": {
                stream: {
                    "retained_rows": sources[stream].retained_rows,
                    "normalized_sha256": sources[stream].normalized_sha256,
                    "normalized_path": sources[stream].normalized_path,
                }
                for stream in REQUIRED_STREAMS
            },
            "join_contract": (
                "quote_anchor_left_enrich_exact_key_"
                "symbol_observation_date_expiration_strike_right"
            ),
            "spread_contract": "ask_minus_bid_divided_by_mid_when_mid_gt_zero",
        }
        fingerprint = json_sha256(fingerprint_payload)

        legacy_payload = {
            "runtime_version": "1.0.49",
            "engine_source_sha256": engine_source_sha256,
            "shard_id": shard_id,
            "streams": {
                stream: {
                    "retained_rows": sources[stream].ledger_retained_rows,
                    "normalized_sha256": sources[stream].normalized_sha256,
                    "normalized_path": sources[stream].normalized_path,
                }
                for stream in REQUIRED_STREAMS
            },
            "join_contract": (
                "quote_anchor_left_enrich_exact_key_"
                "symbol_observation_date_expiration_strike_right"
            ),
            "spread_contract": "ask_minus_bid_divided_by_mid_when_mid_gt_zero",
        }
        legacy_fingerprint = json_sha256(legacy_payload)

        tasks.append(
            ShardTask(
                shard_id=shard_id,
                quote_rows=sources["at_time_quote"].retained_rows,
                source_fingerprint=fingerprint,
                legacy_source_fingerprint=legacy_fingerprint,
                quote=sources["at_time_quote"],
                greeks=sources["greeks_eod"],
                oi=sources["open_interest"],
                output_path=str(output_dir / "partitions" / f"{shard_id}.jsonl"),
                engine_source_sha256=engine_source_sha256,
            )
        )

    tasks.sort(key=lambda t: (-t.quote_rows, t.shard_id))
    receipt_stream_totals = {
        "at_time_quote": sum(t.quote.retained_rows for t in tasks),
        "greeks_eod": sum(t.greeks.retained_rows for t in tasks),
        "open_interest": sum(t.oi.retained_rows for t in tasks),
    }
    sqlite_stream_totals = {
        "at_time_quote": sum(t.quote.ledger_retained_rows for t in tasks),
        "greeks_eod": sum(t.greeks.ledger_retained_rows for t in tasks),
        "open_interest": sum(t.oi.ledger_retained_rows for t in tasks),
    }
    count_mismatches = sum(
        1
        for t in tasks
        for s in (t.quote, t.greeks, t.oi)
        if s.retained_rows != s.ledger_retained_rows
    )
    summary = {
        "ledger_count": len(inventory),
        "complete_ledger_count": complete_count,
        "shard_count": len(grouped),
        "selected_shard_count": len(tasks),
        "inventory_blockers": blockers,
        "stream_retained_rows": receipt_stream_totals,
        "sqlite_stream_retained_rows_selected": sqlite_stream_totals,
        "receipt_sqlite_count_mismatch_selected": count_mismatches,
        "row_count_authority": "receipt_retained_normalized_rows",
    }
    return tasks, summary


def merge_outputs(tasks: list[ShardTask], output_dir: Path) -> dict[str, Any]:
    enriched_rows: list[dict[str, Any]] = []
    for task in sorted(tasks, key=lambda t: t.shard_id):
        path = Path(task.output_path)
        if not path.is_file():
            raise FileNotFoundError(f"completed partition missing: {path}")
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    enriched_rows.append(json.loads(line))

    enriched_rows.sort(
        key=lambda row: (str(row.get("date") or ""), str(row.get("symbol") or ""))
    )
    seen: set[tuple[str, str]] = set()
    duplicates: list[tuple[str, str]] = []
    for row in enriched_rows:
        key = (str(row.get("date") or ""), str(row.get("symbol") or "").upper())
        if key in seen:
            duplicates.append(key)
        seen.add(key)
    if duplicates:
        raise ValueError(
            f"duplicate symbol/date Option State rows: {duplicates[:10]} "
            f"count={len(duplicates)}"
        )
    if any(str(row.get("symbol") or "").upper() == "GLDM" for row in enriched_rows):
        raise ValueError("GLDM is present in 01C output")

    enriched_path = output_dir / "signalforge_historical_option_behavior_state_enriched.jsonl"
    legacy_path = output_dir / "signalforge_historical_option_behavior_state.jsonl"
    for path, rows in (
        (enriched_path, enriched_rows),
        (legacy_path, [to_legacy_historical_row(row) for row in enriched_rows]),
    ):
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            for row in rows:
                f.write(json.dumps(row, sort_keys=True, separators=(",", ":"), default=str))
                f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    dates = sorted({str(r.get("date") or "") for r in enriched_rows if r.get("date")})
    symbols = sorted({str(r.get("symbol") or "").upper() for r in enriched_rows if r.get("symbol")})
    state_counts = Counter(str(r.get("option_behavior_state") or "unknown") for r in enriched_rows)
    liquidity_counts = Counter(str(r.get("liquidity_state") or "unknown") for r in enriched_rows)
    return {
        "output_row_count": len(enriched_rows),
        "symbol_count": len(symbols),
        "date_count": len(dates),
        "minimum_date": dates[0] if dates else None,
        "maximum_date": dates[-1] if dates else None,
        "duplicate_symbol_date_count": len(duplicates),
        "gldm_present": "GLDM" in symbols,
        "enriched_output_path": str(enriched_path),
        "enriched_output_sha256": sha256_file(enriched_path),
        "legacy_output_path": str(legacy_path),
        "legacy_output_sha256": sha256_file(legacy_path),
        "option_behavior_state_counts": dict(sorted(state_counts.items())),
        "liquidity_state_counts": dict(sorted(liquidity_counts.items())),
    }


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build 01C Historical Option State from repaired normalized ThetaData authority."
    )
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--hard-free-gib", type=float, default=DEFAULT_HARD_FREE_GIB)
    p.add_argument("--min-free-ram-gib", type=float, default=DEFAULT_MIN_FREE_RAM_GIB)
    p.add_argument("--output-dir", type=Path, default=None)
    p.add_argument("--shards", default="")
    p.add_argument("--expect-terminal-date", default="2026-08-27")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    repo = args.repo.resolve()
    workers = max(1, int(args.workers))
    selected_shards = {s.strip() for s in str(args.shards).split(",") if s.strip()} or None
    output_dir = (
        (repo / REL_STAGE_ROOT) if args.output_dir is None else args.output_dir.resolve()
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "partitions").mkdir(parents=True, exist_ok=True)
    state_db = output_dir / "state" / "option_state_01c_v1049.sqlite"  # intentional resume compatibility

    import signalforge.engines.options_behavior.option_behavior_state as obs_module
    engine_source = Path(str(obs_module.__file__)).resolve()
    engine_source_sha256 = sha256_file(engine_source)

    print("\n--- build 01C streaming Historical Option State v1.0.51 ---")
    print(f"repository root:       {repo}")
    print(f"normalized authority:  {repo / REL_NORM_ROOT}")
    print(f"output:                {output_dir}")
    print(f"worker slots:          {workers}")
    print(f"hard free-space floor: {args.hard_free_gib:.2f} GiB")
    print(f"minimum free RAM:      {args.min_free_ram_gib:.2f} GiB")
    print("quote population:      authoritative")
    print("Greek quote fallback:  disabled")
    print("workflow tracker:      not mutated")
    print(f"engine source SHA256:  {engine_source_sha256}")

    free0 = free_gib(repo)
    print(f"free disk before:      {free0:.2f} GiB")
    if free0 < args.hard_free_gib:
        raise SystemExit(
            f"disk safety stop: {free0:.2f} GiB < {args.hard_free_gib:.2f} GiB"
        )
    ram0 = available_ram_gib()
    if ram0 is not None:
        print(f"free RAM before:       {ram0:.2f} GiB")
        if ram0 < args.min_free_ram_gib:
            raise SystemExit(
                f"RAM safety stop: {ram0:.2f} GiB < {args.min_free_ram_gib:.2f} GiB"
            )
    else:
        print("free RAM before:       unavailable (psutil not installed)")

    tasks, inventory = load_inventory(repo, engine_source_sha256, output_dir, selected_shards)
    print("\n--- 01C source inventory ---")
    print(f"ledgers:                {inventory['ledger_count']:,}")
    print(f"complete ledgers:       {inventory['complete_ledger_count']:,}")
    print(f"all shards:             {inventory['shard_count']:,}")
    print(f"selected shards:        {inventory['selected_shard_count']:,}")
    for stream, count in inventory["stream_retained_rows"].items():
        print(f"{stream:22s}{count:,}")
    print(
        f"receipt/SQLite count drift: {inventory['receipt_sqlite_count_mismatch_selected']:,} "
        f"selected stream-ledgers"
    )
    print(f"row-count authority:       {inventory['row_count_authority']}")

    blockers = list(inventory["inventory_blockers"])
    if not tasks:
        blockers.append("no_selected_shards")
    if selected_shards is None:
        if inventory["ledger_count"] != 12738:
            blockers.append(f"unexpected_source_ledger_count:{inventory['ledger_count']}!=12738")
        if inventory["complete_ledger_count"] != inventory["ledger_count"]:
            blockers.append("source_ledgers_not_all_complete")
        if inventory["shard_count"] != 4246:
            blockers.append(f"unexpected_source_shard_count:{inventory['shard_count']}!=4246")
    if blockers:
        summary = {
            "artifact_type": ARTIFACT_TYPE,
            "version": VERSION,
            "is_ready": False,
            "blockers": blockers,
            "inventory": inventory,
        }
        (output_dir / "refresh_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
        )
        print("\nBLOCKED:")
        for blocker in blockers:
            print(" ", blocker)
        return 2

    conn = init_state_db(state_db)
    reusable: list[dict[str, Any]] = []
    pending: list[ShardTask] = []
    for task in tasks:
        saved = reusable_result(conn, task)
        if saved is None:
            pending.append(task)
        else:
            reusable.append(saved)

    print("\n--- 01C recovery plan ---")
    print(f"durable completed shards: {len(reusable):,} / {len(tasks):,}")
    print(f"jobs to execute:          {len(pending):,}")
    print("scheduling:               heavy quote-row work first")

    results_by_shard: dict[str, Mapping[str, Any]] = {
        str(r["shard_id"]): r for r in reusable
    }
    failures: list[str] = []
    start = time.time()

    if pending:
        next_index = 0
        inflight: dict[cf.Future, ShardTask] = {}
        with cf.ProcessPoolExecutor(max_workers=workers) as executor:
            while next_index < len(pending) and len(inflight) < workers:
                task = pending[next_index]
                inflight[executor.submit(process_shard, task)] = task
                next_index += 1

            completed_now = 0
            while inflight:
                done, _ = cf.wait(inflight, return_when=cf.FIRST_COMPLETED)
                for future in done:
                    task = inflight.pop(future)
                    try:
                        result = future.result()
                    except Exception as exc:
                        failures.append(f"{task.shard_id}:{type(exc).__name__}:{exc}")
                        print(
                            f"\nFAILED {task.shard_id}: {type(exc).__name__}: {exc}",
                            flush=True,
                        )
                        continue

                    persist_result(conn, result)
                    results_by_shard[task.shard_id] = result
                    completed_now += 1
                    print(
                        f"01C {len(reusable) + completed_now:,}/{len(tasks):,} "
                        f"{task.shard_id} quote={result['quote_rows']:,} "
                        f"state={result['output_rows']:,} "
                        f"noGreek={result['quote_without_greek']:,} "
                        f"noOI={result['quote_without_oi']:,} "
                        f"sec={result['elapsed_seconds']:.2f}",
                        flush=True,
                    )

                    if free_gib(repo) < args.hard_free_gib:
                        failures.append("post_job_disk_below_hard_floor")
                    current_ram = available_ram_gib()
                    if current_ram is not None and current_ram < args.min_free_ram_gib:
                        failures.append("post_job_free_ram_below_floor")

                    if not failures and next_index < len(pending):
                        next_task = pending[next_index]
                        inflight[executor.submit(process_shard, next_task)] = next_task
                        next_index += 1

    conn.close()
    completed_count = len(results_by_shard)
    if failures or completed_count != len(tasks):
        blockers = list(failures)
        if completed_count != len(tasks):
            blockers.append(f"incomplete_current_run_shards:{completed_count}/{len(tasks)}")
        summary = {
            "artifact_type": ARTIFACT_TYPE,
            "version": VERSION,
            "is_ready": False,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "selected_shard_count": len(tasks),
            "completed_shard_count": completed_count,
            "reused_shard_count": len(reusable),
            "state_db": str(state_db),
            "elapsed_seconds": time.time() - start,
            "inventory": inventory,
        }
        (output_dir / "refresh_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
        )
        print("\n--- 01C blocked compact ---")
        print(f"completed: {completed_count:,}/{len(tasks):,}")
        print(f"blockers:  {len(blockers):,}")
        for blocker in blockers[:20]:
            print(" ", blocker)
        return 2

    merge = merge_outputs(tasks, output_dir)
    totals = Counter()
    peak_worker_rss = None
    for result in results_by_shard.values():
        for key in (
            "quote_rows", "matched_greeks", "matched_oi", "quote_without_greek",
            "quote_without_oi", "greek_only_rows", "oi_only_rows",
        ):
            totals[key] += int(result.get(key) or 0)
        rss = result.get("peak_worker_rss_gib")
        if rss is not None:
            rss = float(rss)
            peak_worker_rss = rss if peak_worker_rss is None else max(peak_worker_rss, rss)

    final_blockers: list[str] = []
    if merge["duplicate_symbol_date_count"] != 0:
        final_blockers.append("duplicate_symbol_date_rows")
    if merge["gldm_present"]:
        final_blockers.append("gldm_present")
    if selected_shards is None and merge["maximum_date"] != args.expect_terminal_date:
        final_blockers.append(
            f"terminal_date_mismatch:{merge['maximum_date']}!={args.expect_terminal_date}"
        )

    ready = not final_blockers
    decision = "HISTORICAL_OPTION_STATE_READY" if ready else "HISTORICAL_OPTION_STATE_BLOCKED"
    summary = {
        "artifact_type": ARTIFACT_TYPE,
        "version": VERSION,
        "decision": decision,
        "is_ready": ready,
        "blocker_count": len(final_blockers),
        "blockers": final_blockers,
        "mode": "bounded_canary" if selected_shards is not None else "full_01C_rebuild",
        "worker_slots": workers,
        "heavy_first_scheduling": True,
        "quote_population_authority": True,
        "greek_quote_fallback": False,
        "cross_date_state_dependency": False,
        "workflow_tracker_mutated": False,
        "engine_source_path": str(engine_source),
        "engine_source_sha256": engine_source_sha256,
        "state_db": str(state_db),
        "selected_shards": sorted(selected_shards) if selected_shards is not None else None,
        "inventory": inventory,
        "reused_shard_count": len(reusable),
        "executed_shard_count": len(pending),
        "completed_shard_count": len(tasks),
        "reconciliation_totals": dict(totals),
        "peak_worker_rss_gib": peak_worker_rss,
        "outputs": merge,
        "free_disk_gib_after": free_gib(repo),
        "free_ram_gib_after": available_ram_gib(),
        "elapsed_seconds": time.time() - start,
        "next_gate": (
            "REVIEW_01C_CANARY_THEN_RUN_FULL"
            if selected_shards is not None
            else "ACCEPT_01C_THEN_RUN_01D_UNIFIED_STATE_FEATURE_HISTORY"
        ),
    }

    summary_path = output_dir / "refresh_summary.json"
    tmp_summary = summary_path.with_suffix(".json.tmp")
    tmp_summary.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp_summary, summary_path)

    print("\n--- 01C Historical Option State compact ---")
    print(f"is_ready:                  {ready}")
    print(f"decision:                  {decision}")
    print(f"selected shards:           {len(tasks):,}")
    print(f"reused shards:             {len(reusable):,}")
    print(f"executed shards:           {len(pending):,}")
    print(f"output rows:               {merge['output_row_count']:,}")
    print(f"symbols:                   {merge['symbol_count']:,}")
    print(f"dates:                     {merge['date_count']:,}")
    print(f"date range:                 {merge['minimum_date']} .. {merge['maximum_date']}")
    print(f"duplicate symbol/date:     {merge['duplicate_symbol_date_count']:,}")
    print(f"GLDM present:              {merge['gldm_present']}")
    print(f"quote rows:                {totals['quote_rows']:,}")
    print(f"quote without Greeks:      {totals['quote_without_greek']:,}")
    print(f"quote without OI:          {totals['quote_without_oi']:,}")
    print(f"Greek-only rows excluded:  {totals['greek_only_rows']:,}")
    print(f"OI-only rows excluded:     {totals['oi_only_rows']:,}")
    print(f"peak worker RSS GiB:       {peak_worker_rss}")
    print(f"legacy output:             {merge['legacy_output_path']}")
    print(f"enriched output:           {merge['enriched_output_path']}")
    print(f"summary:                   {summary_path}")
    print(f"next gate:                 {summary['next_gate']}")
    return 0 if ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
