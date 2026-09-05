from __future__ import annotations

import hashlib
import io
import json
import os
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import zstandard as zstd

try:
    import orjson as _orjson
except Exception:
    _orjson = None


def dumps_canonical(obj: Any) -> bytes:
    if _orjson is not None:
        return _orjson.dumps(obj, option=_orjson.OPT_SORT_KEYS) + b"\n"
    return (
        json.dumps(
            obj,
            separators=(",", ":"),
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def loads_json(b: bytes):
    if _orjson is not None:
        return _orjson.loads(b)
    return json.loads(b)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def normalize_strike(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not d.is_finite() or d <= 0:
        return None
    s = format(d.normalize(), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def normalize_right(value: Any) -> str | None:
    s = str(value or "").strip().upper()
    if s in {"C", "CALL"}:
        return "CALL"
    if s in {"P", "PUT"}:
        return "PUT"
    return None


def date_from_iso_prefix(value: Any) -> str | None:
    if value in (None, ""):
        return None
    s = str(value).strip()
    if len(s) < 10:
        return None
    candidate = s[:10]
    try:
        import datetime as dt
        dt.date.fromisoformat(candidate)
        return candidate
    except Exception:
        return None


def canonical_identity(raw: dict[str, Any]):
    observation_date = date_from_iso_prefix(raw.get("timestamp"))
    symbol = str(raw.get("symbol") or "").strip().upper()
    expiration = date_from_iso_prefix(raw.get("expiration"))
    strike = normalize_strike(raw.get("strike"))
    right = normalize_right(raw.get("right"))
    if not all((observation_date, symbol, expiration, strike, right)):
        return None
    return (symbol, observation_date, expiration, strike, right)


def normalized_row(raw: dict[str, Any], key):
    out = dict(raw)
    out["symbol"] = key[0]
    out["observation_date"] = key[1]
    out["expiration"] = key[2]
    out["strike"] = float(key[3])
    out["right"] = key[4]
    return out


def key_bytes(key) -> bytes:
    return ("\x1f".join(key)).encode("utf-8")


def payload_digest(row: dict[str, Any]) -> bytes:
    return hashlib.blake2b(dumps_canonical(row), digest_size=20).digest()


def iter_raw_rows(path: Path):
    dctx = zstd.ZstdDecompressor()
    with path.open("rb") as raw:
        with dctx.stream_reader(raw) as zr:
            buf = io.BufferedReader(zr, buffer_size=1024 * 1024)
            while True:
                line = buf.readline()
                if not line:
                    break
                if line.strip():
                    yield loads_json(line)


class ZstJsonlWriter:
    def __init__(self, final_path: Path, level: int = 6):
        self.final_path = final_path
        self.temp_path = final_path.with_suffix(final_path.suffix + ".partial")
        self.final_path.parent.mkdir(parents=True, exist_ok=True)
        if self.temp_path.exists():
            self.temp_path.unlink()
        self.raw = self.temp_path.open("wb")
        self.cctx = zstd.ZstdCompressor(level=level)
        self.zw = self.cctx.stream_writer(self.raw, closefd=False)
        self.count = 0
        self.closed = False

    def write(self, obj):
        self.zw.write(dumps_canonical(obj))
        self.count += 1

    def close_promote(self):
        if self.closed:
            return
        self.zw.flush(zstd.FLUSH_FRAME)
        self.zw.close()
        self.raw.close()
        self.closed = True
        os.replace(self.temp_path, self.final_path)

    def abort(self):
        try:
            if not self.closed:
                self.zw.close()
                self.raw.close()
        except Exception:
            pass
        self.closed = True
        try:
            if self.temp_path.exists():
                self.temp_path.unlink()
        except Exception:
            pass


def output_paths(output_root: Path, stream: str, symbol: str, year: str, quarter: str):
    rel = Path(stream) / f"symbol={symbol}" / f"year={year}" / f"q={quarter}.ndjson.zst"
    return {
        "normalized": output_root / "normalized" / rel,
        "expired": output_root / "excluded_expired" / rel,
        "conflicts": output_root / "conflicts" / rel,
        "malformed": output_root / "malformed" / rel,
    }


def _first_pass(input_path: Path, writers):
    seen: dict[bytes, bytes] = {}
    conflict_keys: set[bytes] = set()

    raw_rows = 0
    active_rows = 0
    expired_rows = 0
    malformed_rows = 0
    exact_duplicate_rows = 0
    initial_conflicting_observations = 0

    for raw in iter_raw_rows(input_path):
        raw_rows += 1
        key = canonical_identity(raw)
        if key is None:
            writers["malformed"].write({
                "reason": "invalid_contract_identity_or_timestamp",
                "raw": raw,
            })
            malformed_rows += 1
            continue

        nr = normalized_row(raw, key)

        if key[2] < key[1]:
            writers["expired"].write(nr)
            expired_rows += 1
            continue

        active_rows += 1
        kb = key_bytes(key)
        pd = payload_digest(nr)
        prev = seen.get(kb)

        if prev is None:
            seen[kb] = pd
            writers["normalized"].write(nr)
        elif prev == pd:
            exact_duplicate_rows += 1
        else:
            conflict_keys.add(kb)
            initial_conflicting_observations += 1

    return {
        "raw_rows": raw_rows,
        "active_rows": active_rows,
        "expired_rows": expired_rows,
        "malformed_rows": malformed_rows,
        "exact_duplicate_rows": exact_duplicate_rows,
        "conflict_keys": conflict_keys,
        "initial_conflicting_observations": initial_conflicting_observations,
    }


def _rewrite_for_conflicts(input_path: Path, conflict_keys: set[bytes], writers):
    # Rebuild normalized output from raw so every row belonging to a conflicting
    # key is excluded from the active normalized authority and preserved in the
    # conflict ledger. Expired/malformed outputs from pass 1 remain valid.
    writers["normalized"].abort()
    writers["normalized"] = ZstJsonlWriter(writers["normalized"].final_path)

    seen_nonconflict: dict[bytes, bytes] = {}
    conflict_rows = 0
    exact_duplicate_rows = 0

    for raw in iter_raw_rows(input_path):
        key = canonical_identity(raw)
        if key is None or key[2] < key[1]:
            continue

        nr = normalized_row(raw, key)
        kb = key_bytes(key)

        if kb in conflict_keys:
            writers["conflicts"].write(nr)
            conflict_rows += 1
            continue

        pd = payload_digest(nr)
        prev = seen_nonconflict.get(kb)
        if prev is None:
            seen_nonconflict[kb] = pd
            writers["normalized"].write(nr)
        elif prev == pd:
            exact_duplicate_rows += 1
        else:
            raise RuntimeError(
                "Conflict set changed during second pass; deterministic "
                "classification invariant violated."
            )

    return conflict_rows, exact_duplicate_rows


def process_ledger(
    input_path: str,
    stream: str,
    shard_id: str,
    symbol: str,
    year: str,
    quarter: str,
    output_root: str,
    expected_input_sha256: str,
):
    started = time.time()
    input_path = Path(input_path)
    output_root = Path(output_root)

    observed_sha = sha256_file(input_path)
    if observed_sha.lower() != expected_input_sha256.lower():
        return {
            "status": "blocked_input_sha_mismatch",
            "shard_id": shard_id,
            "stream": stream,
            "input_path": str(input_path),
            "expected_input_sha256": expected_input_sha256,
            "observed_input_sha256": observed_sha,
        }

    paths = output_paths(output_root, stream, symbol, year, quarter)
    writers = {k: ZstJsonlWriter(v) for k, v in paths.items()}

    try:
        first = _first_pass(input_path, writers)
        conflict_keys = first["conflict_keys"]

        conflict_rows = 0
        exact_dupes = first["exact_duplicate_rows"]

        if conflict_keys:
            # Complete first-pass side ledgers before rebuilding normalized.
            writers["expired"].close_promote()
            writers["malformed"].close_promote()

            conflict_rows, exact_dupes_second = _rewrite_for_conflicts(
                input_path, conflict_keys, writers
            )
            exact_dupes = exact_dupes_second

            writers["normalized"].close_promote()
            writers["conflicts"].close_promote()
        else:
            for w in writers.values():
                w.close_promote()

        # If conflicts existed, conflict writer was promoted above. If no
        # conflicts, it was promoted as an empty zstd frame.
        for name, w in writers.items():
            if not w.closed:
                w.close_promote()

        normalized_rows = writers["normalized"].count
        expired_rows = first["expired_rows"]
        malformed_rows = first["malformed_rows"]

        accounted = (
            normalized_rows
            + expired_rows
            + malformed_rows
            + exact_dupes
            + conflict_rows
        )
        delta = first["raw_rows"] - accounted

        outputs = {}
        for name, p in paths.items():
            outputs[name] = {
                "path": str(p),
                "row_count": writers[name].count,
                "compressed_bytes": p.stat().st_size,
                "compressed_sha256": sha256_file(p),
            }

        elapsed = max(time.time() - started, 0.001)

        status = "complete"
        if delta != 0:
            status = "blocked_accounting_delta"

        return {
            "status": status,
            "shard_id": shard_id,
            "stream": stream,
            "symbol": symbol,
            "year": year,
            "quarter": quarter,
            "input_path": str(input_path),
            "input_compressed_sha256": observed_sha,
            "input_compressed_bytes": input_path.stat().st_size,
            "raw_rows": first["raw_rows"],
            "active_raw_rows": first["active_rows"],
            "retained_normalized_rows": normalized_rows,
            "expired_rows_excluded": expired_rows,
            "malformed_rows_excluded": malformed_rows,
            "exact_duplicate_rows_excluded": exact_dupes,
            "conflicting_key_count": len(conflict_keys),
            "conflicting_rows_excluded": conflict_rows,
            "raw_to_normalized_accounting_delta": delta,
            "elapsed_seconds": elapsed,
            "rows_per_second": first["raw_rows"] / elapsed,
            "outputs": outputs,
        }

    except Exception:
        for w in writers.values():
            w.abort()
        raise
