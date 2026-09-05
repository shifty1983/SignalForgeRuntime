from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import zstandard as zstd

VERSION = "1.0.120"
DAY = "2026-08-27"
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")

OPTION_ROOT_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
OPTION_LOCK_REL = OPTION_ROOT_REL / "manifests/option_dataset_incremental_ready_v1020.json"

REQUEST_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow/"
    "signalforge_structure_search_request_rows_v1115.jsonl"
)
REQUEST_SUMMARY_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow/"
    "structure_search_request_stage_summary_v1115.json"
)

OUT_DIR_REL = Path("artifacts/current_run/04_current_option_chain")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def clean(v: Any) -> str:
    return "" if v is None else str(v).strip()


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def intish(v: Any) -> int | None:
    x = finite(v)
    return None if x is None else int(x)


def norm_right(v: Any) -> str | None:
    s = clean(v).upper()
    if s in {"C", "CALL"}:
        return "call"
    if s in {"P", "PUT"}:
        return "put"
    return None


def row_date(r: dict[str, Any]) -> str:
    for k in (
        "observation_date", "quote_date", "decision_date",
        "as_of_date", "date", "trade_date", "timestamp",
    ):
        v = r.get(k)
        if v not in (None, ""):
            return clean(v)[:10]
    return ""


def ckey(r: dict[str, Any]) -> tuple[str, float, str] | None:
    exp = clean(r.get("expiration") or r.get("expiration_date"))[:10]
    strike = finite(r.get("strike") if r.get("strike") is not None else r.get("strike_price"))
    right = norm_right(r.get("right") or r.get("option_right") or r.get("put_call"))
    if not exp or strike is None or right is None:
        return None
    return exp, strike, right


def read_zst_date_rows(path: Path, target: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    dec = zstd.ZstdDecompressor()
    with path.open("rb") as raw, dec.stream_reader(raw) as rd:
        txt = io.TextIOWrapper(rd, encoding="utf-8")
        for line in txt:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict) and row_date(obj) == target:
                out.append(obj)
    return out


def stream_paths(root: Path, symbol: str) -> dict[str, Path]:
    normalized = root / "normalized"
    return {
        stream: normalized / stream / f"symbol={symbol}" / "year=2026" / "q=3.ndjson.zst"
        for stream in STREAMS
    }


def merge_symbol(repo_text: str, symbol: str) -> dict[str, Any]:
    repo = Path(repo_text)
    option_root = repo / OPTION_ROOT_REL
    paths = stream_paths(option_root, symbol)

    missing_files = [str(p) for p in paths.values() if not p.is_file()]
    if missing_files:
        return {
            "symbol": symbol,
            "error": "missing_stream_files",
            "missing_files": missing_files,
        }

    qrows = read_zst_date_rows(paths["at_time_quote"], DAY)
    grows = read_zst_date_rows(paths["greeks_eod"], DAY)
    orows = read_zst_date_rows(paths["open_interest"], DAY)

    qmap: dict[tuple[str, float, str], dict[str, Any]] = {}
    gmap: dict[tuple[str, float, str], dict[str, Any]] = {}
    omap: dict[tuple[str, float, str], dict[str, Any]] = {}

    bad_keys = Counter()
    duplicate_keys = Counter()

    for name, rows, dest in (
        ("quote", qrows, qmap),
        ("greek", grows, gmap),
        ("oi", orows, omap),
    ):
        for r in rows:
            k = ckey(r)
            if k is None:
                bad_keys[name] += 1
                continue
            if k in dest:
                duplicate_keys[name] += 1
                continue
            dest[k] = r

    merged: list[dict[str, Any]] = []
    quote_without_greek = 0
    quote_without_oi = 0
    invalid_delta = 0
    crossed_quote = 0

    decision = date.fromisoformat(DAY)

    for k in sorted(qmap, key=lambda x: (x[0], x[2], x[1])):
        q = qmap[k]
        g = gmap.get(k) or {}
        o = omap.get(k) or {}

        if not g:
            quote_without_greek += 1
        if not o:
            quote_without_oi += 1

        exp, strike, right = k
        try:
            dte = (date.fromisoformat(exp) - decision).days
        except ValueError:
            dte = None

        bid = finite(q.get("bid") if q.get("bid") is not None else q.get("bid_price"))
        ask = finite(q.get("ask") if q.get("ask") is not None else q.get("ask_price"))

        delta = finite(g.get("delta"))
        if delta is not None and not (-1.000001 <= delta <= 1.000001):
            invalid_delta += 1

        if bid is not None and ask is not None and ask < bid:
            crossed_quote += 1

        implied_vol = finite(
            g.get("implied_vol")
            if g.get("implied_vol") is not None
            else g.get("implied_volatility")
        )
        underlying_price = finite(g.get("underlying_price"))
        volume = intish(g.get("volume"))
        open_interest = intish(o.get("open_interest"))

        contract_id = f"{symbol}|{exp}|{right}|{strike:.8f}"

        merged.append({
            "artifact_type": "signalforge_current_option_chain_contract",
            "schema_version": "current_option_chain_contract.v1",
            "contract_id": contract_id,
            "symbol": symbol,
            "underlying_symbol": symbol,
            "decision_date": DAY,
            "quote_date": DAY,
            "observation_date": DAY,
            "expiration": exp,
            "expiration_date": exp,
            "dte": dte,
            "right": right,
            "option_right": right,
            "option_type": right,
            "strike": strike,
            "bid": bid,
            "ask": ask,
            "mid_price": (
                (bid + ask) / 2.0
                if bid is not None and ask is not None
                else None
            ),
            "spread": (
                ask - bid
                if bid is not None and ask is not None
                else None
            ),
            "spread_pct": (
                (ask - bid) / ((ask + bid) / 2.0)
                if bid is not None and ask is not None and (ask + bid) > 0
                else None
            ),
            "implied_volatility": implied_vol,
            "implied_vol": implied_vol,
            "delta": delta,
            "gamma": finite(g.get("gamma")),
            "theta": finite(g.get("theta")),
            "vega": finite(g.get("vega")),
            "volume": volume,
            "open_interest": open_interest,
            "underlying_price": underlying_price,
            "quote_timestamp": q.get("timestamp"),
            "greeks_timestamp": g.get("timestamp"),
            "open_interest_timestamp": o.get("timestamp"),
            "source_streams": {
                "at_time_quote": str(paths["at_time_quote"]),
                "greeks_eod": str(paths["greeks_eod"]),
                "open_interest": str(paths["open_interest"]),
            },
        })

    return {
        "symbol": symbol,
        "rows": merged,
        "quote_rows": len(qrows),
        "greek_rows": len(grows),
        "oi_rows": len(orows),
        "chain_rows": len(merged),
        "quote_without_greek": quote_without_greek,
        "quote_without_oi": quote_without_oi,
        "bad_key_counts": dict(bad_keys),
        "duplicate_key_counts": dict(duplicate_keys),
        "invalid_delta_count": invalid_delta,
        "crossed_quote_count": crossed_quote,
    }


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def load_symbols(repo: Path) -> tuple[list[str], dict[int, int]]:
    rows = read_jsonl(repo / REQUEST_ROWS_REL)
    current = [r for r in rows if clean(r.get("decision_date"))[:10] == DAY]

    symbols = sorted({
        clean(r.get("symbol")).upper()
        for r in current
        if clean(r.get("symbol"))
    })
    horizons = Counter(
        int(r["horizon_days"])
        for r in current
        if r.get("horizon_days") is not None
    )
    return symbols, dict(sorted(horizons.items()))


def load_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workers = max(1, min(int(args.workers), 16))

    option_root = repo / OPTION_ROOT_REL
    option_lock = repo / OPTION_LOCK_REL
    req_summary_path = repo / REQUEST_SUMMARY_REL
    req_rows_path = repo / REQUEST_ROWS_REL

    for p, label in (
        (option_root, "normalized option authority"),
        (option_lock, "option ready manifest"),
        (req_summary_path, "search request summary"),
        (req_rows_path, "search request rows"),
    ):
        if not p.exists():
            raise RuntimeError(f"missing {label}: {p}")

    req_summary = load_json(req_summary_path)
    if req_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.115 search-request handoff is not ready")
    if clean(req_summary.get("decision_date"))[:10] != DAY:
        raise RuntimeError("search-request decision date mismatch")

    symbols, horizon_counts = load_symbols(repo)
    if len(symbols) != EXPECTED_SYMBOLS:
        raise RuntimeError(f"current symbol count {len(symbols)} != {EXPECTED_SYMBOLS}")
    if set(horizon_counts) != EXPECTED_HORIZONS:
        raise RuntimeError(
            f"current horizon set {sorted(horizon_counts)} != {sorted(EXPECTED_HORIZONS)}"
        )

    expected_stream_files = len(symbols) * len(STREAMS)
    missing = []
    for sym in symbols:
        for stream, p in stream_paths(option_root, sym).items():
            if not p.is_file():
                missing.append({"symbol": sym, "stream": stream, "path": str(p)})
    if missing:
        raise RuntimeError(
            f"current normalized stream file preflight failed: missing={len(missing)}"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_rows = out_dir / "signalforge_current_option_chain_20260827_v1120.jsonl"
    out_summary = out_dir / "current_option_chain_materialization_summary_v1120.json"

    print("--- exact 2026-08-27 current option-chain materialization v1.0.120 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"symbols:                     {len(symbols)}", flush=True)
    print(f"normalized stream files:     {expected_stream_files}", flush=True)
    print(f"workers:                     {workers}", flush=True)
    print(f"authority:                   {option_root}", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("Construction enumeration:    NOT RUN", flush=True)
    print("source mutation:             none", flush=True)
    print(flush=True)

    results: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {
            pool.submit(merge_symbol, str(repo), sym): sym
            for sym in symbols
        }
        done = 0
        for fut in as_completed(futs):
            sym = futs[fut]
            result = fut.result()
            if result.get("error"):
                raise RuntimeError(f"{sym}: {result['error']} {result.get('missing_files')}")
            results.append(result)
            done += 1
            if done <= 10 or done % 10 == 0 or done == len(symbols):
                print(
                    f"[CHAIN {done:3}/{len(symbols)}] "
                    f"{sym:<6} quote={result['quote_rows']:,} "
                    f"greek={result['greek_rows']:,} "
                    f"oi={result['oi_rows']:,} "
                    f"merged={result['chain_rows']:,}",
                    flush=True,
                )

    results.sort(key=lambda r: r["symbol"])

    total_rows = sum(r["chain_rows"] for r in results)
    total_quote = sum(r["quote_rows"] for r in results)
    total_greek = sum(r["greek_rows"] for r in results)
    total_oi = sum(r["oi_rows"] for r in results)
    total_qwg = sum(r["quote_without_greek"] for r in results)
    total_qwo = sum(r["quote_without_oi"] for r in results)
    total_invalid_delta = sum(r["invalid_delta_count"] for r in results)
    total_crossed = sum(r["crossed_quote_count"] for r in results)
    total_dup = sum(
        sum(r["duplicate_key_counts"].values())
        for r in results
    )

    dte_counts = Counter()
    right_counts = Counter()
    missing_counts = Counter()
    delta_count = 0
    delta_min = None
    delta_max = None

    with out_rows.open("w", encoding="utf-8", newline="\n") as f:
        for result in results:
            for row in result["rows"]:
                f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")

                dte = row.get("dte")
                if dte is not None:
                    if dte < 0:
                        dte_counts["negative"] += 1
                    elif dte < 7:
                        dte_counts["0_6"] += 1
                    elif dte <= 90:
                        dte_counts["7_90"] += 1
                    else:
                        dte_counts["gt_90"] += 1
                else:
                    dte_counts["missing"] += 1

                right_counts[row.get("right")] += 1

                for field in (
                    "bid", "ask", "implied_volatility", "delta",
                    "volume", "open_interest", "underlying_price",
                ):
                    if row.get(field) is None:
                        missing_counts[field] += 1

                delta = row.get("delta")
                if isinstance(delta, (int, float)):
                    delta_count += 1
                    delta_min = delta if delta_min is None else min(delta_min, delta)
                    delta_max = delta if delta_max is None else max(delta_max, delta)

    blockers = []

    if total_rows <= 0:
        blockers.append("current_chain_empty")
    if len(results) != EXPECTED_SYMBOLS:
        blockers.append("symbol_result_count_mismatch")
    if total_invalid_delta != 0:
        blockers.append("invalid_delta_outside_minus1_plus1")
    if total_dup != 0:
        blockers.append("duplicate_contract_keys_within_stream")
    if any(r["quote_rows"] <= 0 for r in results):
        blockers.append("symbol_without_current_quote_rows")
    if any(r["greek_rows"] <= 0 for r in results):
        blockers.append("symbol_without_current_greek_rows")

    summary = {
        "artifact_type": "signalforge_current_option_chain_materialization",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "is_ready": not blockers,
        "decision": (
            "CURRENT_OPTION_CHAIN_20260827_READY"
            if not blockers
            else "CURRENT_OPTION_CHAIN_20260827_BLOCKED"
        ),
        "source_authority": str(option_root),
        "source_authority_ready_manifest": str(option_lock),
        "source_authority_ready_manifest_sha256": sha256_file(option_lock),
        "source_search_requests": str(req_rows_path),
        "source_search_requests_sha256": sha256_file(req_rows_path),
        "symbol_count": len(results),
        "expected_stream_file_count": expected_stream_files,
        "quote_row_count": total_quote,
        "greek_row_count": total_greek,
        "open_interest_row_count": total_oi,
        "current_chain_row_count": total_rows,
        "quote_without_greek_count": total_qwg,
        "quote_without_open_interest_count": total_qwo,
        "duplicate_stream_contract_key_count": total_dup,
        "invalid_delta_count": total_invalid_delta,
        "crossed_quote_count": total_crossed,
        "delta_count": delta_count,
        "delta_min": delta_min,
        "delta_max": delta_max,
        "right_counts": dict(right_counts),
        "dte_bucket_counts": dict(dte_counts),
        "missing_field_counts": dict(missing_counts),
        "horizon_counts": horizon_counts,
        "symbol_summaries": [
            {k: v for k, v in r.items() if k != "rows"}
            for r in results
        ],
        "output_rows": str(out_rows),
        "output_rows_sha256": sha256_file(out_rows),
        "policy": {
            "strategy_family_eligibility_used": False,
            "construction_enumeration_run": False,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
            "quote_rows_are_chain_anchor": True,
            "greeks_and_open_interest_joined_by_contract_key": True,
        },
        "blockers": blockers,
        "blocker_count": len(blockers),
        "next_gate": (
            "VALIDATE_CONSTRUCTION_SEARCH_AGAINST_CURRENT_CHAIN"
            if not blockers
            else "RESOLVE_CURRENT_CHAIN_MATERIALIZATION_BLOCKERS"
        ),
    }

    out_summary.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- current chain compact ---", flush=True)
    print(f"quote rows:                  {total_quote:,}", flush=True)
    print(f"greek rows:                  {total_greek:,}", flush=True)
    print(f"open-interest rows:          {total_oi:,}", flush=True)
    print(f"merged contracts:            {total_rows:,}", flush=True)
    print(f"quote without Greek:         {total_qwg:,}", flush=True)
    print(f"quote without OI:            {total_qwo:,}", flush=True)
    print(f"duplicate stream keys:       {total_dup:,}", flush=True)
    print(f"invalid deltas:              {total_invalid_delta:,}", flush=True)
    print(f"delta range:                 {delta_min} -> {delta_max}", flush=True)
    print(f"crossed quotes:              {total_crossed:,}", flush=True)
    print(f"rights:                      {dict(right_counts)}", flush=True)
    print(f"DTE buckets:                 {dict(dte_counts)}", flush=True)
    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                    {not blockers}", flush=True)
    print(f"decision:                    {summary['decision']}", flush=True)
    print(f"blocker_count:                {len(blockers)}", flush=True)
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}", flush=True)
    print(f"next_gate:                    {summary['next_gate']}", flush=True)
    print(f"rows:                         {out_rows}", flush=True)
    print(f"summary:                      {out_summary}", flush=True)

    if blockers:
        raise RuntimeError(
            "Current 2026-08-27 option-chain materialization blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
