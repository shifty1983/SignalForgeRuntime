from __future__ import annotations

import hashlib
import io
import json
import math
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import zstandard as zstd

ADAPTER_ID = "signalforge_date_generic_historical_option_chain_adapter_v100"
SCHEMA_VERSION = "current_option_chain_contract.v1"
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def finite(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def intish(value: Any) -> int | None:
    x = finite(value)
    return None if x is None else int(x)


def identity(row: dict[str, Any]) -> tuple[str, float, str] | None:
    exp = str(row.get("expiration") or row.get("expiration_date") or "")[:10]
    strike = finite(row.get("strike"))
    right = str(row.get("right") or "").strip().lower()
    if right in {"c", "calls"}: right = "call"
    if right in {"p", "puts"}: right = "put"
    if not exp or strike is None or right not in {"call", "put"}:
        return None
    return exp, strike, right


def read_partition(path: Path, decision_date: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as reader:
        text = io.TextIOWrapper(reader, encoding="utf-8")
        for line in text:
            if not line.strip(): continue
            row = json.loads(line)
            if str(row.get("observation_date") or "")[:10] == decision_date:
                rows.append(row)
    return rows


def _paths(root: Path, symbol: str, decision_date: str) -> dict[str, Path]:
    year = decision_date[:4]
    quarter = (int(decision_date[5:7]) - 1) // 3 + 1
    return {stream: root / "normalized" / stream / f"symbol={symbol}" / f"year={year}" / f"q={quarter}.ndjson.zst" for stream in STREAMS}


def materialize(*, decision_date: str, option_root: Path, symbols: list[str], output_path: Path) -> dict[str, Any]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    q_count = g_count = o_count = 0
    union: set[tuple[str, float, str]] = set(); intersection: set[tuple[str, float, str]] = set()
    missing_quote = missing_greeks = missing_oi = duplicate = ambiguous = 0
    dispositions: Counter[str] = Counter(); output_rows: list[dict[str, Any]] = []
    for symbol in sorted(set(symbols)):
        paths = _paths(option_root, symbol, decision_date)
        maps: dict[str, dict[tuple[str, float, str], dict[str, Any]]] = {}
        for stream in STREAMS:
            rows = read_partition(paths[stream], decision_date) if paths[stream].is_file() else []
            if stream == "at_time_quote": q_count += len(rows)
            elif stream == "greeks_eod": g_count += len(rows)
            else: o_count += len(rows)
            dest: dict[tuple[str, float, str], dict[str, Any]] = {}
            for row in rows:
                key = identity(row)
                if key is None: dispositions["INVALID_IDENTITY"] += 1; continue
                if key in dest: duplicate += 1; dispositions["DUPLICATE_IDENTITY"] += 1; continue
                dest[key] = row
            maps[stream] = dest
        qmap, gmap, omap = (maps[s] for s in STREAMS)
        union.update(set(qmap) | set(gmap) | set(omap)); intersection.update(set(qmap) & set(gmap) & set(omap))
        for key in sorted(set(qmap) | set(gmap) | set(omap)):
            q, g, o = qmap.get(key), gmap.get(key), omap.get(key)
            if q is None: missing_quote += 1; dispositions["MISSING_REQUIRED_QUOTE"] += 1; continue
            if g is None: missing_greeks += 1; dispositions["MISSING_REQUIRED_GREEKS"] += 1; continue
            exp, strike, right = key
            spot = finite(g.get("underlying_price")); delta = finite(g.get("delta")); bid = finite(q.get("bid")); ask = finite(q.get("ask")); iv = finite(g.get("implied_vol"))
            dte = (date.fromisoformat(exp) - date.fromisoformat(decision_date)).days
            row = {"artifact_type": "signalforge_historical_option_chain_contract", "schema_version": SCHEMA_VERSION, "contract_id": f"{symbol}|{exp}|{right}|{strike:.8f}", "symbol": symbol, "underlying_symbol": symbol, "decision_date": decision_date, "quote_date": decision_date, "observation_date": decision_date, "expiration": exp, "expiration_date": exp, "dte": dte, "right": right, "option_right": right, "option_type": right, "strike": strike, "bid": bid, "ask": ask, "mid_price": (bid + ask) / 2 if bid is not None and ask is not None else None, "implied_volatility": iv, "implied_vol": iv, "delta": delta, "volume": intish(g.get("volume")), "open_interest": intish(o.get("open_interest")) if o is not None else None, "underlying_price": spot, "quote_timestamp": q.get("timestamp"), "greeks_timestamp": g.get("timestamp"), "open_interest_timestamp": o.get("timestamp") if o else None, "source_streams": {k: str(paths[k]) for k in STREAMS}}
            required_missing = [f for f, v in (("underlying_price", spot), ("delta", delta)) if v is None]
            if required_missing: dispositions["MISSING_CONSTRUCTION_REQUIRED_FIELD"] += 1; continue
            if o is None: missing_oi += 1; dispositions["MISSING_OI_SOURCE_VALID"] += 1
            elif o.get("open_interest") is None: dispositions["OPEN_INTEREST_NULL_BUT_SOURCE_VALID"] += 1
            else: dispositions["CANONICAL_OPTION_ROW_READY"] += 1
            output_rows.append(row)
    output_rows.sort(key=lambda r: (r["symbol"], r["expiration"], r["right"], r["strike"]))
    with output_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in output_rows: f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    return {"adapter_id": ADAPTER_ID, "schema_version": SCHEMA_VERSION, "decision_date": decision_date, "quote_contracts": q_count, "greeks_contracts": g_count, "oi_contracts": o_count, "union_identities": len(union), "intersection_identities": len(intersection), "canonical_chain_rows": len(output_rows), "symbols_represented": len({r["symbol"] for r in output_rows}), "missing_quote": missing_quote, "missing_greeks": missing_greeks, "missing_oi": missing_oi, "duplicate_identities": duplicate, "ambiguous_identities": ambiguous, "row_dispositions": dict(sorted(dispositions.items())), "output_path": str(output_path), "output_sha256": sha256(output_path), "source_mutation": 0, "cross_date_substitution": 0, "future_date_usage": 0, "latest_fallback": 0}
