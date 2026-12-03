from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/169_recover_late_historical_option_source_v101"
TERM = ROOT / "artifacts/current_run/terminal_output"
RUNNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
CHAIN = ROOT / "artifacts/current_run/04_current_option_chain/signalforge_current_option_chain_20260827_v1120.jsonl"
DATES = ("2026-08-25", "2026-08-26")
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def load_runner():
    spec = importlib.util.spec_from_file_location("prior_thetadata_runner", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def symbols() -> list[str]:
    out = set()
    with CHAIN.open(encoding="utf-8-sig") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                out.add(str(r.get("symbol") or r.get("underlying_symbol") or "").upper())
    return sorted(x for x in out if x)


def write_zstd(rows, path: Path):
    import zstandard as zstd
    path.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256(); n = 0
    with path.open("wb") as raw, zstd.ZstdCompressor(level=6).stream_writer(raw, closefd=False) as zw:
        for row in rows:
            b = (json.dumps(row, separators=(",", ":"), sort_keys=True, ensure_ascii=False) + "\n").encode()
            zw.write(b); h.update(b); n += 1
    return n, h.hexdigest(), path.stat().st_size


async def main_async() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    mod = load_runner()
    syms = symbols()
    scope_sha = hashlib.sha256(("\n".join(DATES) + "\n" + "\n".join(syms) + "\n").encode()).hexdigest()
    base = {
        "provider": "ThetaData",
        "interface": "Python library direct gRPC; no Theta Terminal",
        "runner": str(RUNNER.relative_to(ROOT)),
        "actual_interpreter": str(Path(__import__("sys").executable)),
        "actual_working_directory": str(Path.cwd()),
        "recovery_dates": list(DATES),
        "streams": list(STREAMS),
        "symbols_requested_per_date": len(syms),
        "recovery_date_set_sha256": scope_sha,
        "stale_or_cached_result_reused": False,
        "external_access_used": True,
        "economic_stages_executed": False,
        "Network": True,
        "Alpaca": False,
        "external_ThetaData": True,
    }
    try:
        prior = mod
        # Keep bootstrap on the same interpreter/main thread as the proven
        # manual invocation.  The former to_thread offload was the false seam.
        client = prior.bootstrap_direct_clients(ROOT, 1)[0]
    except Exception as exc:
        result = {**base, "is_ready": False, "decision": "RECOVERY_RUNNER_CERTIFIED_BOOTSTRAP_FAILED", "certified_bootstrap_reached": True, "client_initialized": False, "live_provider_request_count": 0, "error_stage": "bootstrap_direct_clients", "error_class": type(exc).__name__, "error_detail_recorded": False, "blocker_count": 1, "next_gate": "TRACE_TODAYS_LAST_SUCCESSFUL_THETADATA_EXECUTION_ENVIRONMENT"}
        (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        return 1
    records = []
    sem = asyncio.Semaphore(1)
    records = []
    async def one(i, stream, symbol, d):
        async with sem:
            try:
                rows = mod.direct_request_sync(client, stream, symbol, {"date": d, "session_close_et": "16:00:00", "observation_time_et": "15:45:00.000"})
                path = OUT / "raw" / d / stream / f"symbol={symbol}.ndjson.zst"
                n, h, b = await asyncio.to_thread(write_zstd, rows or [], path)
                return {"date": d, "stream": stream, "symbol": symbol, "status": "complete" if n else "provider_no_data", "rows": n, "sha256": h if n else None, "bytes": b, "error_class": None}
            except Exception as exc:
                return {"date": d, "stream": stream, "symbol": symbol, "status": "error", "rows": 0, "sha256": None, "bytes": 0, "error_class": type(exc).__name__}
    tasks = [one(i, stream, symbol, d) for i, (d, stream, symbol) in enumerate((d, s, x) for d in DATES for s in STREAMS for x in syms)]
    records = await asyncio.gather(*tasks)
    (OUT / "request_manifest.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in records), encoding="utf-8")
    counts = {d: {s: sum(1 for r in records if r["date"] == d and r["stream"] == s and r["status"] == "complete") for s in STREAMS} for d in DATES}
    complete = all(r["status"] == "complete" for r in records)
    result = {**base, "is_ready": complete, "decision": "LATE_HISTORICAL_OPTION_SOURCE_RECOVERY_COMPLETE" if complete else "LATE_HISTORICAL_OPTION_SOURCE_RECOVERY_BLOCKED", "certified_bootstrap_reached": True, "client_initialized": True, "live_provider_request_count": len(records), "request_count": len(records), "complete_request_count": sum(r["status"] == "complete" for r in records), "counts": counts, "raw_manifest_sha256": sha(OUT / "request_manifest.jsonl"), "blocker_count": 0 if complete else 1, "next_gate": "REPAIR_LATE_HISTORICAL_OPTION_SOURCE_NORMALIZATION" if complete else "RECONCILE_LATE_HISTORICAL_OPTION_SOURCE_REQUEST_FAILURES"}
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if complete else 1


def main() -> int:
    result = asyncio.run(main_async())
    try:
        payload = json.loads((OUT / "result_v100.json").read_text())
    except Exception:
        payload = {"is_ready": False, "decision": "LATE_HISTORICAL_OPTION_SOURCE_RECOVERY_BLOCKED", "blocker_count": 1, "next_gate": "RESTORE_PROVEN_THETADATA_HISTORICAL_SOURCE_RUNTIME_HANDOFF"}
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text("\n".join([f"is_ready: {str(payload['is_ready']).lower()}", f"decision: {payload['decision']}", f"blocker_count: {payload['blocker_count']}", "recovery_dates: 2026-08-25, 2026-08-26", f"external_access_used: {str(payload.get('external_access_used', True)).lower()}", "economic_stages_executed: false", f"next_gate: {payload['next_gate']}", ""]), encoding="utf-8")
    (TERM / "errors.txt").write_text("" if payload["is_ready"] else "Late-date source recovery did not complete.\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text("Bounded two-date historical option-source recovery attempted through the proven ThetaData runner; no economic stage executed.\n", encoding="utf-8")
    print(json.dumps({"is_ready": payload["is_ready"], "decision": payload["decision"], "blocker_count": payload["blocker_count"], "next_gate": payload["next_gate"]}, sort_keys=True))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
