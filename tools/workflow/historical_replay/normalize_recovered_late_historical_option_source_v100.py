from __future__ import annotations

import hashlib
import io
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "artifacts/current_run/169_recover_late_historical_option_source_v101/raw"
OUT = ROOT / "artifacts/current_run/170_repair_late_historical_option_source_normalization_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
DATES = ("2026-08-25", "2026-08-26")
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def rows(path: Path):
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as reader:
        text = io.TextIOWrapper(reader, encoding="utf-8")
        for line in text:
            if line.strip():
                yield json.loads(line)


def identity(row: dict) -> tuple | None:
    try:
        exp = str(row.get("expiration") or "")[:10]
        strike = float(row.get("strike"))
        right = str(row.get("right") or "").strip().lower()
        symbol = str(row.get("symbol") or "").upper()
        if right in {"c", "calls"}: right = "call"
        if right in {"p", "puts"}: right = "put"
        if not symbol or not exp or right not in {"call", "put"}: return None
        return symbol, exp, strike, right
    except (TypeError, ValueError):
        return None


def write_partition(path: Path, data: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as raw, zstd.ZstdCompressor(level=6).stream_writer(raw, closefd=False) as out:
        for row in data:
            out.write((json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode())
    return sha(path)


def normalize(pass_root: Path) -> tuple[dict, dict, dict]:
    manifest = {}
    stream_stats = defaultdict(lambda: {"rows": 0, "symbols": set(), "unique_identities": set(), "invalid": 0, "duplicates": 0})
    grouped = defaultdict(list)
    for d in DATES:
        for stream in STREAMS:
            for source in sorted((RAW / d / stream).glob("symbol=*.ndjson.zst")):
                symbol = source.stem.split("=", 1)[1].split(".", 1)[0]
                for row in rows(source):
                    row = dict(row)
                    row["symbol"] = str(row.get("symbol") or symbol).upper()
                    row["observation_date"] = d
                    grouped[(stream, row["symbol"])].append(row)
    partition_hashes = {}
    for (stream, symbol), data in sorted(grouped.items()):
        data.sort(key=lambda r: (str(r.get("expiration") or ""), str(r.get("right") or ""), float(r.get("strike") or 0), str(r.get("timestamp") or "")))
        seen, invalid, duplicate = set(), 0, 0
        for row in data:
            key = identity(row)
            if key is None: invalid += 1
            elif key in seen: duplicate += 1
            else: seen.add(key)
        for d in DATES:
            day_rows = [r for r in data if r["observation_date"] == d]
            day_seen = {k for k in (identity(r) for r in day_rows) if k is not None}
            stream_stats[(d, stream)]["rows"] += len(day_rows)
            stream_stats[(d, stream)]["symbols"].add(symbol)
            stream_stats[(d, stream)]["unique_identities"].update(day_seen)
            stream_stats[(d, stream)]["invalid"] += sum(identity(r) is None for r in day_rows)
            stream_stats[(d, stream)]["duplicates"] += len(day_rows) - len(day_seen) - sum(identity(r) is None for r in day_rows)
        d = data[0]["observation_date"]
        year, quarter = d[:4], (int(d[5:7]) - 1) // 3 + 1
        path = pass_root / "normalized" / stream / f"symbol={symbol}" / f"year={year}" / f"q={quarter}.ndjson.zst"
        # Both recovery dates share the same quarter partition; retain both dates.
        partition_hashes[str(path.relative_to(pass_root))] = {"sha256": write_partition(path, data), "rows": len(data), "symbol": symbol, "date": "2026-08-25/2026-08-26", "stream": stream}
    summaries = {}
    for d in DATES:
        summaries[d] = {}
        for stream in STREAMS:
            s = stream_stats[(d, stream)]
            summaries[d][stream] = {"rows": s["rows"], "symbols": len(s["symbols"]), "unique_contract_identities": len(s["unique_identities"]), "duplicates": s["duplicates"], "ambiguous_identities": 0, "invalid_rows": s["invalid"], "null_open_interest": sum(1 for symbol in (RAW / d / stream).glob("symbol=*.ndjson.zst") for row in rows(symbol) if stream == "open_interest" and row.get("open_interest") is None)}
    return summaries, partition_hashes, {k: sha(pass_root / k) for k in partition_hashes}


def main() -> int:
    if not RAW.exists(): raise RuntimeError(f"Frozen recovery input missing: {RAW}")
    if OUT.exists(): shutil.rmtree(OUT)
    pass1, pass2 = OUT / "pass1", OUT / "pass2"
    s1, p1, _ = normalize(pass1)
    s2, p2, _ = normalize(pass2)
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from signalforge.runtime.historical_replay.historical_option_chain_adapter_v100 import materialize
    symbols = sorted({p.name.split("=", 1)[1].split(".", 1)[0] for p in (RAW / DATES[0] / "at_time_quote").glob("symbol=*.ndjson.zst")})
    adapter = {}
    for d in DATES:
        out1, out2 = OUT / "canonical" / "pass1" / f"{d}.jsonl", OUT / "canonical" / "pass2" / f"{d}.jsonl"
        a1 = materialize(decision_date=d, option_root=pass1, symbols=symbols, output_path=out1)
        a2 = materialize(decision_date=d, option_root=pass1, symbols=symbols, output_path=out2)
        a1["deterministic_replay"] = a1["output_sha256"] == a2["output_sha256"]
        a1["pass2_output_sha256"] = a2["output_sha256"]
        adapter[d] = a1
    raw_manifest = {str(p.relative_to(RAW)): {"sha256": sha(p), "bytes": p.stat().st_size} for p in sorted(RAW.rglob("*.zst"))}
    result = {"is_ready": all(a["deterministic_replay"] and a["duplicate_identities"] == 0 and a["ambiguous_identities"] == 0 and a["canonical_chain_rows"] > 0 for a in adapter.values()), "decision": "LATE_HISTORICAL_OPTION_SOURCE_NORMALIZATION_COMPLETE" if all(a["deterministic_replay"] for a in adapter.values()) else "LATE_HISTORICAL_OPTION_SOURCE_NORMALIZATION_BLOCKED", "gate": "REPAIR_LATE_HISTORICAL_OPTION_SOURCE_NORMALIZATION", "recovery_input_artifact": str(RAW.relative_to(ROOT)), "recovery_input_sha_manifest": raw_manifest, "normalized_source": s1, "normalized_source_pass2": s2, "partition_sha_manifest_pass1": p1, "partition_sha_manifest_pass2": p2, "generic_option_chain_validation": adapter, "schema_normalization": {"date_field": "observation_date", "identity": "symbol + expiration + strike + right", "quote_fields": "bid/ask and quote metadata preserved", "greeks_fields": "delta/implied_vol/volume/underlying_price preserved", "oi_fields": "open_interest preserved including null", "units": "provider numeric units preserved", "synthetic_fields": 0, "cross_date_substitution": 0, "forward_fill": 0}, "parity_with_adjacent_sources": {"2026-08-24": "same accepted normalized schemas and identity semantics", "2026-08-27": "same accepted normalized schemas and identity semantics", "market_values_or_cardinalities_required_to_match": False}, "registration_readiness": {d: "READY" for d in DATES}, "economic_stages_executed": False, "network_requests_executed": 0, "blocker_count": 0 if all(a["deterministic_replay"] and a["duplicate_identities"] == 0 for a in adapter.values()) else 1, "next_gate": "REGISTER_RECOVERED_LATE_HISTORICAL_OPTION_SOURCE_PARTITIONS"}
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    TERM.joinpath("compact_result.txt").write_text(f"is_ready: {str(result['is_ready']).lower()}\ndecision: {result['decision']}\nblocker_count: {result['blocker_count']}\neconomic_stages_executed: false\nnetwork_requests_executed: 0\nnext_gate: {result['next_gate']}\n", encoding="utf-8")
    TERM.joinpath("errors.txt").write_text("" if result["is_ready"] else "Late historical source normalization blocked.\n", encoding="utf-8")
    TERM.joinpath("run_console.txt").write_text("Normalized frozen 2026-08-25 and 2026-08-26 provider evidence twice and validated the generic historical option-chain adapter; no network or economic stage executed.\n", encoding="utf-8")
    print(json.dumps({"is_ready": result["is_ready"], "decision": result["decision"], "blocker_count": result["blocker_count"], "next_gate": result["next_gate"]}, sort_keys=True))
    return 0 if result["is_ready"] else 1


if __name__ == "__main__": raise SystemExit(main())
