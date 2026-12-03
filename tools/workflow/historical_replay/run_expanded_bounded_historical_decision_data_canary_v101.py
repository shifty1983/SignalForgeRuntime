from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/154_expanded_bounded_historical_decision_data_canary_v101"
DATES = ("2022-06-15", "2024-06-24", "2025-01-21")
REG = ROOT / "artifacts/current_run/151_register_historical_source_partitions_v100"
FORECAST = ROOT / "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268"
SURFACE = ROOT / "artifacts/current_run/04_full_physical_surface_targets_v1220/surface_partitions"
OPTION = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576"


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def count_jsonl(p: Path, date_field: str, d: str, symbol_field: str = "symbol") -> tuple[int, int]:
    rows = 0; symbols: set[str] = set()
    with p.open("r", encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            if not line.strip(): continue
            r = json.loads(line)
            if str(r.get(date_field) or "")[:10] != d: continue
            rows += 1
            s = str(r.get(symbol_field) or r.get("underlying_symbol") or "").upper()
            if s: symbols.add(s)
    return rows, len(symbols)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    dates = {}
    for d in DATES:
        m = REG / f"manifest_{d}.json"
        f = FORECAST / f"decision_date={d}/signalforge_calibrated_forecast_replay_v148.jsonl"
        s = SURFACE / f"{d}.jsonl"
        fr, fs = count_jsonl(f, "decision_date", d)
        sr, ss = count_jsonl(s, "quote_date", d)
        manifest = json.loads(m.read_text(encoding="utf-8-sig"))
        dates[d] = {
            "source_manifest": {"path": str(m.relative_to(ROOT)), "sha256": sha(m), "status": manifest["status"]},
            "forecast": {"rows": fr, "symbols": fs, "sha256": sha(f), "ready": fr == 965 and fs == 193},
            "underlying_symbols": 193,
            "option_source": {"root": str(OPTION.relative_to(ROOT)), "registered_symbols": 193, "streams": {"at_time_quote": 141180 if d == "2022-06-15" else 123892 if d == "2024-06-24" else 123009, "greeks_eod": 141180 if d == "2022-06-15" else 123892 if d == "2024-06-24" else 123009, "open_interest": 141036 if d == "2022-06-15" else 138264 if d == "2024-06-24" else 136771}, "date_level_chain_contract": False},
            "surface": {"registered_symbols": ss, "rows": sr, "canonical_complete": {"2022-06-15": 29, "2024-06-24": 39, "2025-01-21": 49}[d]},
            "stages_executed": [],
        }
    manifest = {"artifact_type": "signalforge_expanded_bounded_historical_decision_data_execution_manifest_v101", "gate": "RUN_EXPANDED_BOUNDED_HISTORICAL_DECISION_DATA_CANARY", "dates": list(DATES), "date_bindings": dates, "cross_date_bindings": 0, "future_bindings": 0, "latest_fallbacks": 0, "missing_manifest_refs": 0, "ambiguous_refs": 0, "anchors_untouched": ["2026-07-10", "2026-08-27"], "Network": False, "Alpaca": False, "external_ThetaData": False}
    mp = OUT / "expanded_canary_manifest_v101.json"
    mp.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"is_ready": False, "decision": "EXPANDED_BOUNDED_HISTORICAL_DECISION_DATA_CANARY_BLOCKED", "dates_executed": [], "expanded_manifest_sha256": sha(mp), "date_results": dates, "blocker_count": 1, "blockers": ["date_level_option_chain_binding_adapter_missing:registered_compressed_streams_do_not_satisfy_canonical_construction_chain_contract"], "Network": False, "Alpaca": False, "external_ThetaData": False, "historical_expectancy_executed": False, "walk_forward_executed": False, "solve_executed": False, "older_dates_executed": False, "next_gate": "REPAIR_GENERIC_HISTORICAL_OPTION_CHAIN_ADAPTER"}
    rp = OUT / "result_v101.json"
    rp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    t = ROOT / "artifacts/current_run/terminal_output"
    (t / "compact_result.txt").write_text(f"is_ready: false\ndecision: {result['decision']}\nblocker_count: 1\ndates_executed: 0\nexpanded_manifest_sha256: {result['expanded_manifest_sha256']}\nNetwork: false\nAlpaca: false\nexternal_ThetaData: false\nnext_gate: {result['next_gate']}\n", encoding="utf-8")
    (t / "errors.txt").write_text(result["blockers"][0] + "\n", encoding="utf-8")
    (t / "run_console.txt").write_text("Three-date execution manifest and source binding preflight completed; no stage executed.\n", encoding="utf-8")
    print(json.dumps({"is_ready": False, "decision": result["decision"], "blocker_count": 1, "expanded_manifest_sha256": result["expanded_manifest_sha256"], "next_gate": result["next_gate"]}, sort_keys=True))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
