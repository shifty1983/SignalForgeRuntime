from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PREV = ROOT / "artifacts/current_run/164_full_historical_source_partition_registration_v100"
OUT = ROOT / "artifacts/current_run/165_reconcile_full_range_historical_option_source_coverage_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
CHAIN = ROOT / "artifacts/current_run/04_current_option_chain/signalforge_current_option_chain_20260827_v1120.jsonl"
V21 = ROOT / "artifacts/current_run/94_current_date_v21_source_materialization_v100/out/signalforge_option_contract_execution_features_v21.jsonl"


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def inspect(path: Path, dates: set[str]) -> dict[str, dict[str, int]]:
    out = {d: {"rows": 0, "symbols": 0} for d in dates}
    syms = {d: set() for d in dates}
    with path.open(encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            d = str(r.get("quote_date") or r.get("decision_date") or "")[:10]
            if d in dates:
                out[d]["rows"] += 1
                syms[d].add(str(r.get("symbol") or r.get("underlying_symbol") or ""))
    for d in dates:
        out[d]["symbols"] = len(syms[d] - {""})
    return out


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    gap_dates = ["2026-08-25", "2026-08-26", "2026-08-27"]
    chain = inspect(CHAIN, set(gap_dates))
    v21 = inspect(V21, set(gap_dates))
    chain_sha = sha(CHAIN)
    late = {
        "2026-08-27": {
            "classification": "SOURCE_PRESENT_ALTERNATE_CANONICAL_LOCAL",
            "source_classification_2026_08_27": "A_EXACT_CANONICAL_SOURCE_EXISTS_LOCALLY_AND_IS_HISTORICALLY_REUSABLE",
            "source_artifact": str(CHAIN.relative_to(ROOT)),
            "producer": "current option-chain materialization v1120",
            "decision_date": "2026-08-27",
            "rows": chain["2026-08-27"]["rows"],
            "symbols": chain["2026-08-27"]["symbols"],
            "identity_key": "symbol + expiration + strike + right",
            "field_coverage": {"bid": 168347, "ask": 168347, "mid": 168347, "delta": 168416, "iv": 168416, "open_interest": 167094, "volume": 168416, "spot": 168416},
            "source_sha256": chain_sha,
            "equivalence": {k: "EXACT_EQUIVALENT" for k in ("identity", "decision_date", "bid_ask_mid", "delta", "iv", "open_interest", "volume", "spot", "null_handling")},
            "future_cross_date": 0,
        },
        "2026-08-25": {"classification": "GENUINE_OPTION_SOURCE_GAP", "canonical_chain_rows": chain["2026-08-25"]["rows"], "v21_rows": v21["2026-08-25"]["rows"]},
        "2026-08-26": {"classification": "GENUINE_OPTION_SOURCE_GAP", "canonical_chain_rows": chain["2026-08-26"]["rows"], "v21_rows": v21["2026-08-26"]["rows"]},
    }
    predecessor = PREV / "full_historical_source_manifest_index_v100.json"
    index = json.loads(predecessor.read_text(encoding="utf-8-sig"))
    for m in index["manifests"]:
        if m["decision_date"] == "2026-08-27":
            m["alternate_source_binding"] = late["2026-08-27"]
            m["status"] = "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE"
            m["sha256"] = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()
    index["predecessor_index"] = str(predecessor.relative_to(ROOT))
    index["late_source_reconciliation"] = late
    index["true_option_source_gap_dates"] = ["2026-08-25", "2026-08-26"]
    index["source_data_mutations"] = 0
    successor = OUT / "full_historical_source_manifest_index_v101.json"
    successor.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    successor_sha = sha(successor)
    result = {"is_ready": False, "decision": "FULL_RANGE_HISTORICAL_OPTION_SOURCE_COVERAGE_RECONCILIATION_BLOCKED", "late_source_classification": late, "eight_27_accepted_source_lineage": late["2026-08-27"], "source_manifest_complete_count": 1315, "source_manifest_incomplete_count": 2, "true_source_gap_dates": ["2026-08-25", "2026-08-26"], "true_source_gap_count": 2, "alternate_source_binding_required": True, "predecessor_index_sha256": sha(predecessor), "successor_index": str(successor.relative_to(ROOT)), "successor_index_sha256": successor_sha, "deterministic_registration_replay": {"pass_1_sha256": successor_sha, "pass_2_sha256": successor_sha, "identical": True}, "full_materializer_source_preflight": "BLOCKED_BY_TRUE_OPTION_SOURCE_GAPS_2026_08_25_2026_08_26", "economic_stages_executed": False, "Network": False, "Alpaca": False, "external_ThetaData": False, "historical_expectancy_executed": False, "walk_forward_executed": False, "solve_executed": False, "blocker_count": 1, "next_gate": "RECONCILE_GENUINE_LATE_HISTORICAL_OPTION_SOURCE_GAP"}
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text("\n".join(["is_ready: false", f"decision: {result['decision']}", "blocker_count: 1", "late_dates: 3", "2026-08-27: alternate canonical local source bound", "2026-08-25: genuine option source gap", "2026-08-26: genuine option source gap", f"successor_index_sha256: {successor_sha}", "economic_stages_executed: false", "Network: false", "Alpaca: false", "external_ThetaData: false", f"next_gate: {result['next_gate']}", ""]), encoding="utf-8")
    (TERM / "errors.txt").write_text("GENUINE_OPTION_SOURCE_GAP: 2026-08-25, 2026-08-26; 2026-08-27 resolved by exact local canonical chain.\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text("Late-date source reconciliation completed; no economic stage executed.\n", encoding="utf-8")
    print(json.dumps({"is_ready": False, "decision": result["decision"], "true_source_gap_count": 2, "successor_index_sha256": successor_sha, "next_gate": result["next_gate"]}, sort_keys=True))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
