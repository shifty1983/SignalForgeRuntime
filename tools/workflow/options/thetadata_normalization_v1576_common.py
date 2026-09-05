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


def timestamp_to_date(value: Any) -> str | None:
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


def canonical_key(row: dict[str, Any], observation_date: str):
    symbol = str(row.get("symbol") or "").strip().upper()
    exp = timestamp_to_date(row.get("expiration"))
    strike = normalize_strike(row.get("strike"))
    right = normalize_right(row.get("right"))
    if not all((symbol, observation_date, exp, strike, right)):
        return None
    return (symbol, observation_date, exp, strike, right)


def normalize_row(raw: dict[str, Any]):
    observation_date = timestamp_to_date(raw.get("timestamp"))
    if not observation_date:
        return None, None, "missing_or_invalid_timestamp"
    key = canonical_key(raw, observation_date)
    if key is None:
        return None, None, "invalid_contract_identity"

    normalized = dict(raw)
    normalized["symbol"] = key[0]
    normalized["observation_date"] = key[1]
    normalized["expiration"] = key[2]
    normalized["strike"] = float(key[3])
    normalized["right"] = key[4]

    expired = key[2] < key[1]
    return normalized, key, "expired" if expired else "active"


def key_bytes(key) -> bytes:
    return ("\x1f".join(key)).encode("utf-8")


def payload_digest(row: dict[str, Any]) -> bytes:
    return hashlib.blake2b(dumps_canonical(row), digest_size=20).digest()


def write_zst_lines(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    cctx = zstd.ZstdCompressor(level=6)
    count = 0
    with path.open("wb") as raw:
        with cctx.stream_writer(raw, closefd=False) as zw:
            for row in rows:
                zw.write(dumps_canonical(row))
                count += 1
    return count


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


def _classify_pass(input_path: Path, conflict_keys: set[bytes] | None = None):
    seen: dict[bytes, bytes] = {}
    conflict_keys = conflict_keys or set()

    retained = []
    expired = []
    conflicts = []
    malformed = []
    exact_duplicate_rows = 0
    conflict_group_rows = 0
    active_raw_rows = 0
    raw_rows = 0

    for raw in iter_raw_rows(input_path):
        raw_rows += 1
        normalized, key, state = normalize_row(raw)

        if state in {"missing_or_invalid_timestamp", "invalid_contract_identity"}:
            malformed.append({
                "reason": state,
                "raw": raw,
            })
            continue

        if state == "expired":
            expired.append(normalized)
            continue

        active_raw_rows += 1
        kb = key_bytes(key)

        if kb in conflict_keys:
            conflicts.append(normalized)
            conflict_group_rows += 1
            continue

        pd = payload_digest(normalized)
        previous = seen.get(kb)
        if previous is None:
            seen[kb] = pd
            retained.append(normalized)
        elif previous == pd:
            exact_duplicate_rows += 1
        else:
            # First pass only: identify a conflicting canonical key.
            conflict_keys.add(kb)

    return {
        "raw_rows": raw_rows,
        "active_raw_rows": active_raw_rows,
        "retained_rows": retained,
        "expired_rows": expired,
        "conflict_rows": conflicts,
        "malformed_rows": malformed,
        "exact_duplicate_rows": exact_duplicate_rows,
        "conflict_group_rows": conflict_group_rows,
        "conflict_keys": conflict_keys,
    }


def process_file(
    input_path: str,
    stream: str,
    shard_id: str,
    output_root: str,
    input_expected_sha256: str | None = None,
):
    started = time.time()
    input_path = Path(input_path)
    output_root = Path(output_root)

    physical_sha = sha256_file(input_path)
    if input_expected_sha256 and physical_sha.lower() != input_expected_sha256.lower():
        return {
            "shard_id": shard_id,
            "stream": stream,
            "input_path": str(input_path),
            "status": "blocked_input_sha_mismatch",
            "expected_sha256": input_expected_sha256,
            "observed_sha256": physical_sha,
        }

    first = _classify_pass(input_path)
    conflict_keys = set(first["conflict_keys"])

    # If a key conflict was discovered, rerun classification so the first row
    # of every conflicting key is also removed from active normalized output.
    if conflict_keys:
        second = _classify_pass(input_path, conflict_keys=conflict_keys)
        result = second
        # In a conflict-aware second pass, exact duplicate rows outside
        # conflict groups remain exact duplicates. All rows of a conflict key
        # are sent to the conflict ledger.
    else:
        result = first

    # A collision can be discovered late in first pass. If conflicts exist,
    # second-pass classification must have populated their complete rows.
    if conflict_keys and not result["conflict_rows"]:
        raise RuntimeError(
            f"{shard_id}/{stream}: conflict keys discovered but second pass produced none"
        )

    out_base = output_root / stream
    normalized_path = out_base / "normalized" / f"{shard_id}.ndjson.zst"
    expired_path = out_base / "excluded_expired" / f"{shard_id}.ndjson.zst"
    conflict_path = out_base / "conflicts" / f"{shard_id}.ndjson.zst"
    malformed_path = out_base / "malformed" / f"{shard_id}.ndjson.zst"

    retained_rows = result["retained_rows"]
    expired_rows = result["expired_rows"]
    conflict_rows = result["conflict_rows"]
    malformed_rows = result["malformed_rows"]

    write_zst_lines(normalized_path, retained_rows)
    write_zst_lines(expired_path, expired_rows)
    write_zst_lines(conflict_path, conflict_rows)
    write_zst_lines(malformed_path, malformed_rows)

    # Verify uniqueness in the normalized active output.
    normalized_keys = set()
    normalized_duplicate_keys = 0
    for row in retained_rows:
        key = canonical_key(row, row["observation_date"])
        kb = key_bytes(key)
        if kb in normalized_keys:
            normalized_duplicate_keys += 1
        normalized_keys.add(kb)

    raw_rows = int(result["raw_rows"])
    retained_count = len(retained_rows)
    expired_count = len(expired_rows)
    conflict_count = len(conflict_rows)
    malformed_count = len(malformed_rows)
    exact_duplicate_count = int(result["exact_duplicate_rows"])

    accounted = (
        retained_count
        + expired_count
        + conflict_count
        + malformed_count
        + exact_duplicate_count
    )
    accounting_delta = raw_rows - accounted

    elapsed = max(time.time() - started, 0.001)

    return {
        "shard_id": shard_id,
        "stream": stream,
        "input_path": str(input_path),
        "input_compressed_sha256": physical_sha,
        "input_compressed_bytes": input_path.stat().st_size,
        "status": "complete" if accounting_delta == 0 and normalized_duplicate_keys == 0 else "blocked",
        "raw_rows": raw_rows,
        "active_raw_rows": int(result["active_raw_rows"]),
        "retained_normalized_rows": retained_count,
        "exact_duplicate_rows_excluded": exact_duplicate_count,
        "conflicting_key_count": len(conflict_keys),
        "conflicting_rows_excluded": conflict_count,
        "expired_rows_excluded": expired_count,
        "malformed_rows_excluded": malformed_count,
        "accounted_rows": accounted,
        "accounting_delta": accounting_delta,
        "normalized_duplicate_keys": normalized_duplicate_keys,
        "elapsed_seconds": elapsed,
        "rows_per_second": raw_rows / elapsed,
        "output": {
            "normalized_path": str(normalized_path),
            "normalized_sha256": sha256_file(normalized_path),
            "normalized_bytes": normalized_path.stat().st_size,
            "expired_path": str(expired_path),
            "expired_sha256": sha256_file(expired_path),
            "expired_bytes": expired_path.stat().st_size,
            "conflict_path": str(conflict_path),
            "conflict_sha256": sha256_file(conflict_path),
            "conflict_bytes": conflict_path.stat().st_size,
            "malformed_path": str(malformed_path),
            "malformed_sha256": sha256_file(malformed_path),
            "malformed_bytes": malformed_path.stat().st_size,
        },
    }
