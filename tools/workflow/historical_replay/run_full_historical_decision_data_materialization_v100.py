from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CALENDAR = ROOT / "artifacts/current_run/04_physical_surface_semantic_closure_v1314/historical_physical_surface_panel_canonical_v1314.jsonl"
REG = ROOT / "artifacts/current_run/151_register_historical_source_partitions_v100"
OUT = ROOT / "artifacts/current_run/163_full_historical_decision_data_materialization_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    dates = set()
    with CALENDAR.open(encoding="utf-8-sig") as f:
        for line in f:
            if line.strip():
                dates.add(str(json.loads(line)["decision_date"]))
    dates = sorted(dates)
    manifests = {}
    for d in dates:
        p = REG / f"manifest_{d}.json"
        manifests[d] = {
            "path": str(p.relative_to(ROOT)) if p.exists() else None,
            "sha256": sha(p) if p.exists() else None,
            "status": json.loads(p.read_text(encoding="utf-8-sig"))["status"] if p.exists() else "MISSING",
        }
    missing = [d for d in dates if manifests[d]["status"] == "MISSING"]
    frozen = {
        "artifact_type": "signalforge_full_historical_execution_manifest_v100",
        "gate": "RUN_FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION",
        "dates": dates,
        "date_count": len(dates),
        "date_bindings": manifests,
        "source_manifest_root": str(REG.relative_to(ROOT)),
        "cross_date_bindings": 0,
        "future_bindings": 0,
        "latest_fallbacks": 0,
        "manual_path_edits": 0,
        "source_synthesis": 0,
        "accepted_anchor_dates": ["2026-07-10", "2026-08-27"],
        "network": False,
        "alpaca": False,
        "external_ThetaData": False,
    }
    mp = OUT / "full_historical_execution_manifest_v100.json"
    mp.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest_sha = sha(mp)
    first = missing[0] if missing else None
    result = {
        "is_ready": False,
        "decision": "FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION_BLOCKED",
        "full_execution_manifest_sha256": manifest_sha,
        "sessions_total": len(dates),
        "sessions_complete": 0,
        "sessions_reused_from_accepted_evidence": 0,
        "sessions_newly_executed": 0,
        "registered_source_manifest_count": len(dates) - len(missing),
        "missing_source_manifest_count": len(missing),
        "first_stop": {
            "decision_date": first,
            "stage": "PER_DATE_SOURCE_RESOLUTION",
            "owner": "registered exact-date historical source partition manifest",
            "source_input": str(REG.relative_to(ROOT)),
            "classification": "HISTORICAL_SOURCE_GAP",
            "affected_population": len(missing),
            "checkpoint": str(mp.relative_to(ROOT)),
            "resume_point": "REGISTER_EXACT_DATE_HISTORICAL_SOURCE_PARTITION_MANIFESTS",
        },
        "per_stage_aggregate_cardinalities": {},
        "per_date_accounting_invariant_failures": 0,
        "source_gap_count": len(missing),
        "multiplier_registry_final_row_count": None,
        "multiplier_registry_final_sha256": None,
        "adjusted_nonstandard_unresolved_count": None,
        "chronology_leakage_count": 0,
        "cross_date_join_count": 0,
        "candidate_filtering_count": 0,
        "final_candidate_count": 0,
        "expected_attempt_complete_count": 0,
        "exact_max_loss_complete_count": 0,
        "full_range_output_manifest": None,
        "deterministic_bounded_replay": "NOT_EXECUTED_AFTER_SOURCE_PREFLIGHT_STOP",
        "network": False,
        "alpaca": False,
        "external_ThetaData": False,
        "historical_expectancy_executed": False,
        "walk_forward_executed": False,
        "solve_executed": False,
        "blocker_count": 1,
        "next_gate": "REGISTER_EXACT_DATE_HISTORICAL_SOURCE_PARTITION_MANIFESTS",
    }
    rp = OUT / "result_v100.json"
    rp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text(
        "\n".join([
            "is_ready: false",
            f"decision: {result['decision']}",
            f"blocker_count: {result['blocker_count']}",
            f"sessions_total: {len(dates)}",
            "sessions_complete: 0",
            f"registered_source_manifest_count: {len(dates) - len(missing)}",
            f"missing_source_manifest_count: {len(missing)}",
            f"first_stop_decision_date: {first}",
            "stage: PER_DATE_SOURCE_RESOLUTION",
            "classification: HISTORICAL_SOURCE_GAP",
            f"full_execution_manifest_sha256: {manifest_sha}",
            "Network: false",
            "Alpaca: false",
            "external_ThetaData: false",
            f"next_gate: {result['next_gate']}",
            "",
        ]), encoding="utf-8")
    (TERM / "errors.txt").write_text(
        f"HISTORICAL_SOURCE_GAP: exact registered source partition manifest missing for {len(missing)} dates; first missing date {first}.\n",
        encoding="utf-8",
    )
    (TERM / "run_console.txt").write_text(
        f"Full-run preflight froze {len(dates)} chronological dates and stopped before stage execution at {first}/PER_DATE_SOURCE_RESOLUTION.\n",
        encoding="utf-8",
    )
    print(json.dumps({"is_ready": False, "decision": result["decision"], "blocker_count": 1, "sessions_total": len(dates), "missing_source_manifest_count": len(missing), "full_execution_manifest_sha256": manifest_sha, "next_gate": result["next_gate"]}, sort_keys=True))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
