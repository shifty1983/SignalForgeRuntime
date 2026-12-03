from __future__ import annotations

"""Bounded preflight for the three-date historical decision-data canary.

This gate deliberately stops before stage execution when the canonical valuation
adapter cannot represent missing surface inputs as explicit eligibility
dispositions.  It records only physically retained local inputs and never calls
Network, Alpaca, or external ThetaData.
"""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/152_expanded_bounded_historical_decision_data_canary_v100"
DATES = ("2022-06-15", "2024-06-24", "2025-01-21")
MANIFEST_ROOT = ROOT / "artifacts/current_run/151_register_historical_source_partitions_v100"
FORECAST_ROOT = ROOT / "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268/decision_date="
STATE = ROOT / "artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl"
SURFACE_ROOT = ROOT / "artifacts/current_run/04_full_physical_surface_targets_v1220/surface_partitions"
OPTION_ROOT = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def jsonl_stats(path: Path, decision_date: str, date_field: str, symbol_key: str = "symbol") -> dict:
    rows = 0
    symbols_set: set[str] = set()
    seen: set[tuple[str, int]] = set()
    dup = 0
    horizons: set[int] = set()
    with path.open("r", encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            rows += 1
            if date_field and str(row.get(date_field) or "")[:10] != decision_date:
                continue
            sym = str(row.get(symbol_key) or row.get("underlying_symbol") or "").upper()
            if sym:
                symbols_set.add(sym)
            if "horizon_days" in row:
                hz = int(row["horizon_days"])
                horizons.add(hz)
                key = (sym, hz)
                dup += int(key in seen)
                seen.add(key)
    return {"path": str(path.relative_to(ROOT)), "sha256": sha(path), "rows": rows,
            "symbols": len(symbols_set), "horizons": sorted(horizons),
            "duplicate_symbol_horizon": dup}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    dates = {}
    blockers = []
    for d in DATES:
        manifest_path = MANIFEST_ROOT / f"manifest_{d}.json"
        forecast_path = FORECAST_ROOT.with_name(FORECAST_ROOT.name + d) / "signalforge_calibrated_forecast_replay_v148.jsonl"
        surface_path = SURFACE_ROOT / f"{d}.jsonl"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        forecast = jsonl_stats(forecast_path, d, "decision_date")
        state = jsonl_stats(STATE, d, "date")
        surface = jsonl_stats(surface_path, d, "quote_date")
        option_exists = all((OPTION_ROOT / "normalized" / stream).is_dir()
                            and any((OPTION_ROOT / "normalized" / stream).rglob("*.ndjson.zst"))
                            for stream in ("at_time_quote", "greeks_eod", "open_interest"))
        dates[d] = {
            "manifest": {"path": str(manifest_path.relative_to(ROOT)), "sha256": sha(manifest_path),
                          "status": manifest.get("status"), "exact_date": manifest.get("decision_date") == d},
            "forecast": forecast,
            "underlying_state": state,
            "surface": surface,
            "option_partition_path_exists": option_exists,
            "stage_execution": {"Forecast": False, "Opportunity": False, "Construction": False,
                                 "scenario_IV": False, "repricing": False, "valuation": False,
                                 "aggregation": False, "Pareto": False, "execution_fill": False,
                                 "expected_attempt": False, "exact_max_loss": False},
        }
        if forecast["rows"] != 965 or forecast["symbols"] != 193 or forecast["horizons"] != [5, 10, 20, 40, 60] or forecast["duplicate_symbol_horizon"]:
            blockers.append(f"{d}:forecast_input_grain_not_193x5")
        if state["symbols"] != 193:
            blockers.append(f"{d}:underlying_state_symbol_count_not_193")
        if not option_exists:
            blockers.append(f"{d}:option_partition_path_not_bound_by_adapter")
    # Physical adapter inspection: the accepted valuation adapter raises on any
    # missing surface symbol instead of materializing a disposition.
    blockers.append("canonical_valuation_adapter_surface_gap_is_hard_failure_not_explicit_eligibility_disposition")
    expanded_manifest = {
        "artifact_type": "signalforge_expanded_bounded_historical_decision_data_canary_manifest_v100",
        "gate": "RUN_EXPANDED_BOUNDED_HISTORICAL_DECISION_DATA_CANARY",
        "dates": list(DATES), "anchors_untouched": ["2026-07-10", "2026-08-27"],
        "source_manifests": {d: dates[d]["manifest"] for d in DATES},
        "date_level_sources": dates,
        "network": False, "Alpaca": False, "external_ThetaData": False,
        "older_dates_executed": False, "walk_forward_executed": False, "solve_executed": False,
        "synthetic_surface_used": False, "historical_expectancy_executed": False,
        "stage_execution_authorized": False,
    }
    manifest_path = OUT / "expanded_canary_manifest_v100.json"
    manifest_path.write_text(json.dumps(expanded_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {
        "is_ready": False,
        "decision": "EXPANDED_BOUNDED_HISTORICAL_DECISION_DATA_CANARY_BLOCKED",
        "dates_requested": list(DATES), "dates_executed": [],
        "expanded_manifest": str(manifest_path.relative_to(ROOT)),
        "expanded_manifest_sha256": sha(manifest_path),
        "date_results": dates,
        "stages_executed": [],
        "blocker_count": len(blockers), "blockers": blockers,
        "Network": False, "Alpaca": False, "external_ThetaData": False,
        "older_dates_executed": False, "walk_forward_executed": False, "solve_executed": False,
        "deterministic_replay": "not_run",
        "next_gate": "RECONCILE_HISTORICAL_DATE_GENERIC_SURFACE_ELIGIBILITY_ADAPTER",
    }
    result_path = OUT / "result_v100.json"
    result_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    terminal = ROOT / "artifacts/current_run/terminal_output"
    terminal.mkdir(parents=True, exist_ok=True)
    (terminal / "compact_result.txt").write_text(
        "is_ready: false\ndecision: EXPANDED_BOUNDED_HISTORICAL_DECISION_DATA_CANARY_BLOCKED\n"
        f"blocker_count: {len(blockers)}\ndates_executed: 0\nexpanded_manifest_sha256: {sha(manifest_path)}\n"
        "Network: false\nAlpaca: false\nexternal_ThetaData: false\n"
        "next_gate: RECONCILE_HISTORICAL_DATE_GENERIC_SURFACE_ELIGIBILITY_ADAPTER\n", encoding="utf-8")
    (terminal / "errors.txt").write_text("\n".join(blockers) + "\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(
        "Bounded three-date source preflight only; no historical stage executed.\n"
        "Accepted July-10 and Aug-27 anchors untouched.\n", encoding="utf-8")
    print(json.dumps({"is_ready": False, "decision": result["decision"], "blocker_count": len(blockers),
                      "expanded_manifest_sha256": result["expanded_manifest_sha256"], "next_gate": result["next_gate"]}, sort_keys=True))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
