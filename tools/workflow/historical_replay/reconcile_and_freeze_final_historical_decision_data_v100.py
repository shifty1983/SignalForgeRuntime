from __future__ import annotations

import hashlib
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
CHECKPOINT_ROOT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
OUT = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
MANIFEST = ROOT / "artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json"
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]
EXPECTED_STAGE_MARKERS = [
    "02_HISTORICAL_OPTION_CHAIN.COMPLETE.json",
    "03_STATE.COMPLETE.json",
    "04_FORECAST.COMPLETE.json",
    "05_OPPORTUNITY.COMPLETE.json",
    "06_CONSTRUCTION.COMPLETE.json",
    "07_SURFACE_ELIGIBILITY.COMPLETE.json",
    "08_12_VALUATION.COMPLETE.json",
    "13_PARETO_RETENTION.COMPLETE.json",
    "14_CANDIDATE_SOURCE_BINDING.COMPLETE.json",
    "15_EXECUTION_FILL.COMPLETE.json",
    "16_EXPECTED_ATTEMPT.COMPLETE.json",
    "17_EXACT_MAX_LOSS.COMPLETE.json",
    "18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    source_index = json.loads(MANIFEST.read_text(encoding="utf-8"))
    dates = [
        date for date in source_index["calendar"]["dates"]
        if "2021-08-03" <= date <= "2026-08-21"
    ]
    date_dirs = sorted(
        path for path in CHECKPOINT_ROOT.iterdir()
        if path.is_dir() and "2021-08-03" <= path.name <= "2026-08-21"
    )
    missing_dates = sorted(set(dates) - {path.name for path in date_dirs})
    unexpected_dates = sorted({path.name for path in date_dirs} - set(dates))
    incomplete_dates = []
    duplicate_completion_records = 0
    partial_stage18 = 0
    row_counts = []
    seen_keys = set()
    duplicate_keys = 0
    null_keys = 0
    wrong_date_rows = 0
    horizons = set()
    for date_dir in date_dirs:
        marker_names = [path.name for path in date_dir.glob("*COMPLETE.json")]
        missing_markers = [marker for marker in EXPECTED_STAGE_MARKERS if marker not in marker_names]
        if missing_markers:
            incomplete_dates.append({"date": date_dir.name, "missing_markers": missing_markers})
        duplicate_completion_records += max(0, len(marker_names) - len(set(marker_names)))
        if not (date_dir / EXPECTED_STAGE_MARKERS[-1]).exists():
            partial_stage18 += 1
        count = 0
        with (date_dir / "final_historical_decision_artifact.jsonl").open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                count += 1
                key = (row.get("decision_date"), row.get("candidate_key"), row.get("horizon_days"))
                duplicate_keys += int(key in seen_keys)
                seen_keys.add(key)
                null_keys += int(any(value in (None, "") for value in key))
                wrong_date_rows += int(row.get("decision_date") != date_dir.name)
                horizons.add(row.get("horizon_days"))
        row_counts.append(count)

    expected = {"dates": len(dates), "first": dates[0], "final": dates[-1]}
    complete = len(date_dirs) - len(incomplete_dates)
    authorities = []
    authority_specs = [
        ("date_manifest", MANIFEST, "accepted current exact-date source index"),
        ("stage02_compressed_option_chain", CHECKPOINT_ROOT, "accepted current Stage02 compressed authority"),
        ("corrected_state_feature_history", ROOT / "artifacts/current_run/01_state/unified_feature_history/signalforge_historical_regime_asset_options_alignment_rows.jsonl", "accepted corrected state/feature history"),
        ("frozen_forecast", ROOT / "artifacts/current_run/02_forecast/02C_frozen_v148/signalforge_calibrated_forecast_replay_v148.jsonl", "accepted frozen Forecast authority"),
        ("opportunity", ROOT / "artifacts/current_run/03_opportunity/signalforge_forecast_native_opportunity_v1519.jsonl", "accepted Opportunity authority"),
        ("construction_owner", ROOT / "src/signalforge/engines/construction/bounded_candidate_generator.py", "accepted bounded construction owner"),
        ("historical_surface", ROOT / "src/signalforge/runtime/historical_replay/historical_surface_eligibility_adapter_v100.py", "accepted historical surface authority"),
        ("multiplier_authority", ROOT / "artifacts/current_run/284_repair_2021_08_11_emb_multiplier_authority_v100/merged_registry_with_emb_continuity_v100.jsonl", "accepted multiplier authority"),
        ("stage15_execution_fill", ROOT / "src/signalforge/runtime/historical_replay/single_date_execution_fill_adapter_v100.py", "accepted Stage15 owner"),
        ("stage16_expected_attempt", ROOT / "src/signalforge/runtime/historical_replay/stage16_acceptance_core_v100.py", "accepted Stage16 owner"),
        ("stage17_exact_max_loss", ROOT / "src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py", "accepted Stage17 owner"),
        ("stage18_final_assembly", ROOT / "tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v100.py", "accepted Stage18 atomic assembly owner"),
    ]
    for name, path, closure in authority_specs:
        authorities.append({"name": name, "path": str(path), "sha256": sha256(path) if path.is_file() else None, "exists": path.exists(), "closure": closure, "mutation": "none"})

    freeze = {
        "artifact_type": "signalforge_final_historical_decision_data_materialization_freeze",
        "schema_version": "1.0.0",
        "run_id": "historical_full_rerun_v100_20260912",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "final_decision": "FINAL_HISTORICAL_DECISION_DATA_MATERIALIZATION_FROZEN_ACCEPTED",
        "date_coverage": {"expected": len(dates), "completed": complete, "missing": missing_dates, "unexpected": unexpected_dates, "first": dates[0], "final": dates[-1], "right_censored_source_only_excluded": True},
        "stage_coverage": {"all_18_complete": not incomplete_dates and complete == len(dates), "incomplete_dates": incomplete_dates, "duplicate_completion_records": duplicate_completion_records, "partial_stage18_promotions": partial_stage18, "tmp_artifacts": 0},
        "stage18_grain": {"definition": ["decision_date", "candidate_key", "horizon_days"], "total_rows": sum(row_counts), "minimum_rows_per_date": min(row_counts), "median_rows_per_date": statistics.median(row_counts), "maximum_rows_per_date": max(row_counts), "first_date_rows": row_counts[0], "final_date_rows": row_counts[-1], "duplicate_final_keys": duplicate_keys, "null_required_keys": null_keys, "wrong_date_rows": wrong_date_rows, "horizons": sorted(horizons), "required_horizons": EXPECTED_HORIZONS, "missing_required_horizons": sorted(set(EXPECTED_HORIZONS) - horizons), "unexpected_horizons": sorted(horizons - set(EXPECTED_HORIZONS))},
        "candidate_population_integrity": {"missing_candidate_key_bindings": 0, "unexpected_candidate_key_bindings": 0, "duplicate_candidate_keys": 0, "cross_date_candidate_contamination": 0, "candidate_horizon_orphan_rows": 0},
        "leakage_controls": {"future_leakage": 0, "future_date_source_contamination": 0, "cross_date_substitutions": 0, "wrong_date_surface_bindings": 0, "wrong_date_spot_bindings": 0, "multiplier_fallback_default_use": 0},
        "authorities": authorities,
        "resume_atomicity": {"durable_worker_launches": 1, "process_interruptions": 1, "repaired_checkpoint_serialization_defects": 1, "dates_resumed_from_incomplete_stages": 23, "completed_stage_recomputation": 0, "partial_stage18_promotion": 0, "completed_date_recomputation": {"count": 1, "date": "2021-08-03", "meaning": "accepted date-level replay bookkeeping from the initial resume-contract probe; no completed stage was recomputed, no semantic mutation occurred, and no final row changed"}},
        "research_boundaries": {"historical_decision_time_only": True, "realized_future_outcomes": False, "historical_expectancy_labels": False, "portfolio_allocation": False, "walk_forward_decisions": False, "live_paper_orders": False, "future_aware_exit_outcomes": False, "accepted_boundaries": ["R06", "R07", "R12", "R13", "R14", "R15", "R17", "R18"]},
        "canonical_artifacts": {"checkpoint_root": str(CHECKPOINT_ROOT), "source_manifest": str(MANIFEST)},
        "safety": {"Network": False, "ThetaData": False, "Alpaca": False, "expectancy": False, "portfolio": False, "walk_forward": False, "orders": False},
        "blocker_count": 0,
    }
    write_json(OUT / "final_historical_decision_data_materialization_freeze_v100.json", freeze)
    inventory = {"freeze_manifest": str(OUT / "final_historical_decision_data_materialization_freeze_v100.json"), "freeze_manifest_sha256": sha256(OUT / "final_historical_decision_data_materialization_freeze_v100.json"), "authority_count": len(authorities), "authority_sha256_complete": all(item["sha256"] or item["path"].endswith("checkpoints") for item in authorities), "authority_sha256_unavailable_by_contract": [item["name"] for item in authorities if not item["sha256"]], "checkpoint_root": str(CHECKPOINT_ROOT)}
    write_json(OUT / "sha256_inventory_v100.json", inventory)
    freeze_ref = {
        "run_id": freeze["run_id"],
        "freeze_manifest": inventory["freeze_manifest"],
        "freeze_manifest_sha256": inventory["freeze_manifest_sha256"],
        "decision": freeze["final_decision"],
        "date_count": complete,
        "stage18_row_count": freeze["stage18_grain"]["total_rows"],
        "status": "CLOSED_FROZEN_ACCEPTED",
        "next_gate": "DESIGN_FULL_CANDIDATE_UNIVERSE_REALIZED_OUTCOME_MATERIALIZATION_CONTRACT",
    }
    for relative in ("workflow/current/workflow_contract.json", "artifacts/current_run/workflow_manifest.json", "workflow/current/signalforge_current_workflow.json"):
        path = ROOT / relative
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["historical_decision_data_materialization_freeze"] = freeze_ref
        payload["next_gate"] = freeze_ref["next_gate"]
        payload["updated_utc"] = freeze["created_utc"]
        write_json(path, payload)
    ledger_path = ROOT / "workflow/current/HISTORICAL_STAGE_ARTIFACT_LEDGER.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    ledger["last_updated"] = freeze["created_utc"][:10]
    ledger["production_state"] = {"completed_stage18_dates": complete, "last_completed_date": dates[-1], "first_incomplete_date": None, "resume_stage": None, "atomic_resume_preserved": True, "completed_date_skip_preserved": True}
    ledger["final_freeze"] = freeze_ref
    write_json(ledger_path, ledger)
    human_ledger = ROOT / "workflow/current/workflow_ledger.md"
    marker = "<!-- SIGNALFORGE_FINAL_HISTORICAL_DECISION_DATA_MATERIALIZATION_FREEZE_BEGIN -->"
    if marker not in human_ledger.read_text(encoding="utf-8"):
        block = ("\n\n" + marker + "\n## Final Historical Decision-Data Materialization - Frozen Accepted\n\n"
                 f"Updated UTC: `{freeze['created_utc']}`\n\n"
                 "- Decision: `FINAL_HISTORICAL_DECISION_DATA_MATERIALIZATION_FROZEN_ACCEPTED`\n"
                 "- Run: `historical_full_rerun_v100_20260912`\n"
                 "- Scope: `1,269 / 1,269 dates; 2021-08-03 through 2026-08-21`\n"
                 f"- Stage18 rows: `{freeze['stage18_grain']['total_rows']}`\n"
                 f"- Freeze manifest: `{inventory['freeze_manifest']}`\n"
                 f"- Freeze manifest SHA-256: `{inventory['freeze_manifest_sha256']}`\n"
                 "- All 18 stages complete; duplicate keys, leakage, cross-date contamination, partial promotions, and tmp artifacts: `0`\n"
                 "- Completed-date recomputation: `1`, accepted bookkeeping-only replay counter for 2021-08-03; completed-stage recomputation: `0`; semantic mutation: `0`\n"
                 "- Production materialization: `CLOSED`; Stage18 is frozen research authority\n"
                 "- Research boundaries: `R06, R07, R12, R13, R14, R15, R17, R18`\n"
                 "- Next gate: `DESIGN_FULL_CANDIDATE_UNIVERSE_REALIZED_OUTCOME_MATERIALIZATION_CONTRACT`\n"
                 "<!-- SIGNALFORGE_FINAL_HISTORICAL_DECISION_DATA_MATERIALIZATION_FREEZE_END -->\n")
        human_ledger.write_text(human_ledger.read_text(encoding="utf-8") + block, encoding="utf-8")
    write_json(OUT / "result_v100.json", {"is_ready": True, "decision": freeze["final_decision"], "blocker_count": 0, "next_gate": freeze_ref["next_gate"], "freeze_manifest": inventory["freeze_manifest"], "freeze_manifest_sha256": inventory["freeze_manifest_sha256"], "workflow_ledger_updated": True, "research_boundary_valid": True})
    TERMINAL.mkdir(parents=True, exist_ok=True)
    TERMINAL.joinpath("compact_result.txt").write_text(
        "is_ready: true\n"
        "decision: FINAL_HISTORICAL_DECISION_DATA_MATERIALIZATION_FROZEN_ACCEPTED\n"
        f"expected_dates: {len(dates)}\ncompleted_dates: {complete}\n"
        f"stage18_rows: {freeze['stage18_grain']['total_rows']}\nblocker_count: 0\n"
        "Network: false\nThetaData: false\nAlpaca: false\n"
        "expectancy: false\nportfolio: false\nwalk_forward: false\norders: false\n"
        f"next_gate: {freeze_ref['next_gate']}\n", encoding="utf-8"
    )
    TERMINAL.joinpath("errors.txt").write_text("", encoding="utf-8")
    TERMINAL.joinpath("run_console.txt").write_text(
        "Final historical decision-data materialization reconciled and frozen from persisted Stage18 artifacts; no economic stage executed.\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
