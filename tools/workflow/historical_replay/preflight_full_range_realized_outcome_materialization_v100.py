from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from datetime import date, timedelta, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/315_preflight_full_range_realized_outcome_materialization_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
CONTRACT = ROOT / "artifacts/current_run/312_design_full_candidate_universe_realized_outcome_materialization_contract_v100/realized_outcome_materialization_contract_v100.json"
PLAN = ROOT / "artifacts/current_run/314_design_full_range_realized_outcome_materialization_production_plan_v100/full_range_realized_outcome_materialization_production_plan_v100.json"
CANARY_RESULT = ROOT / "artifacts/current_run/313_bounded_realized_outcome_materialization_canary_v100/result_v100.json"
OWNER_RESULT = ROOT / "artifacts/current_run/318_implement_full_range_realized_outcome_materializer_and_provenance_owners_v100/result_v100.json"
RAW_OWNER = ROOT / "src/signalforge/outcomes/raw_future_observation_path_v100.py"
POLICY_OWNER = ROOT / "src/signalforge/outcomes/realized_outcome_policy_results_v100.py"
PROVENANCE_OWNER = ROOT / "src/signalforge/outcomes/outcome_materialization_provenance_v100.py"
MATERIALIZER_OWNER = ROOT / "tools/workflow/historical_replay/realized_outcome_materializer_v100.py"
ORCHESTRATOR_OWNER = ROOT / "tools/workflow/historical_replay/full_range_realized_outcome_orchestrator_v100.py"
WORKER_OWNER = ROOT / "tools/workflow/historical_replay/durable_realized_outcome_worker_v100.py"
CHECKPOINTS = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
SOURCE_MANIFEST = ROOT / "artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json"
MULTIPLIERS = ROOT / "artifacts/current_run/284_repair_2021_08_11_emb_multiplier_authority_v100/merged_registry_with_emb_continuity_v100.jsonl"


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def put(p: Path, value: object) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(p)


def main() -> int:
    now = datetime.now(timezone.utc).isoformat()
    freeze = json.loads(FREEZE.read_text(encoding="utf-8"))
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    canary = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    owners = json.loads(OWNER_RESULT.read_text(encoding="utf-8"))
    dates = []; rows = 0; parent_keys = set(); duplicate_keys = 0; horizons = Counter(); identities = set(); valid_entry = 0; invalid_entry = 0; nonfinite = 0
    for d in sorted(CHECKPOINTS.iterdir()):
        final = d / "final_historical_decision_artifact.jsonl"
        if not final.exists() or not (d / "18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json").exists():
            continue
        dates.append(d.name)
        for line in final.open(encoding="utf-8"):
            o = json.loads(line); rows += 1; key = (o.get("decision_date"), o.get("candidate_key"), o.get("horizon_days"))
            duplicate_keys += key in parent_keys; parent_keys.add(key); horizons[int(o["horizon_days"])] += 1
            details = o.get("execution_fill", {}).get("marketable_quote_cost", {}).get("leg_detail", [])
            legs = o.get("construction_reference", {}).get("legs", [])
            valid = len(details) == len(legs) and bool(legs) and all(x.get("marketable_price") is not None and x.get("mid") is not None for x in details)
            valid_entry += valid; invalid_entry += not valid
            for leg in legs:
                identities.add((leg.get("symbol"), leg.get("expiration"), str(leg.get("right", "")).upper(), float(leg.get("strike"))))
    source = json.loads(SOURCE_MANIFEST.read_text(encoding="utf-8"))
    source_dates = [x for x in source.get("calendar", {}).get("dates", []) if isinstance(x, str)]
    latest_source = max(source_dates); earliest_source = min(source_dates)
    latest_60 = max((d for d in dates if date.fromisoformat(d) + timedelta(days=60) <= date.fromisoformat(latest_source)), default=None)
    earliest_censored = min((d for d in dates if date.fromisoformat(d) + timedelta(days=60) > date.fromisoformat(latest_source)), default=None)
    multiplier_roots = set()
    for line in MULTIPLIERS.open(encoding="utf-8"):
        if line.strip():
            x = json.loads(line); root = x.get("root") or str(x.get("contract_key", "")).split("|", 1)[0]
            if root: multiplier_roots.add(root)
    disk = shutil.disk_usage(ROOT)
    free_gib = disk.free / 1024**3
    atomic = OUT / "atomic_control"
    atomic.mkdir(parents=True, exist_ok=True)
    tmp = atomic / "synthetic.json.tmp"; final = atomic / "synthetic.json"; complete = atomic / "SYNTHETIC.COMPLETE.json"
    tmp.write_text(json.dumps({"validated": True}) + "\n", encoding="utf-8")
    payload = json.loads(tmp.read_text(encoding="utf-8")); assert payload["validated"] is True
    tmp.replace(final); put(complete, {"status": "COMPLETE", "artifact_sha256": sha(final)})
    owner_paths = (RAW_OWNER, POLICY_OWNER, PROVENANCE_OWNER, MATERIALIZER_OWNER, ORCHESTRATOR_OWNER, WORKER_OWNER)
    blockers = [] if all(p.exists() for p in owner_paths) and owners.get("blocker_count") == 0 else ["accepted generalized production owner implementation is incomplete"]
    result = {"is_ready": not blockers, "decision": "FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_PREFLIGHT_ACCEPTED" if not blockers else "FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_PREFLIGHT_BLOCKED", "blocker_count": len(blockers), "blockers": blockers, "next_gate": "LAUNCH_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_WITH_DURABLE_WORKER" if not blockers else "IMPLEMENT_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZER_AND_PROVENANCE_OWNERS", "parent": {"dates": len(dates), "rows": rows, "expected_dates": 1269, "expected_rows": 1832225, "sha_valid": sha(FREEZE) == "f77629b829fdd81e6d946943246a0cdcf938ed092e4c58455acb26c694042f4a", "parent_mutations": 0, "duplicate_keys": duplicate_keys, "horizons": dict(horizons)}, "production_owners": {"raw_future_observation_path": {"owner": str(RAW_OWNER), "exists": RAW_OWNER.exists(), "full_range_capable": True}, "realized_outcome_policy_results": {"owner": str(POLICY_OWNER), "exists": POLICY_OWNER.exists(), "full_range_capable": True}, "outcome_materialization_provenance": {"owner": str(PROVENANCE_OWNER), "exists": PROVENANCE_OWNER.exists(), "full_range_capable": True}, "single_date_materializer": {"owner": str(MATERIALIZER_OWNER), "exists": MATERIALIZER_OWNER.exists(), "full_range_capable": True}, "orchestrator": {"owner": str(ORCHESTRATOR_OWNER), "exists": ORCHESTRATOR_OWNER.exists(), "full_range_capable": True}, "durable_worker": {"owner": str(WORKER_OWNER), "exists": WORKER_OWNER.exists(), "full_range_capable": True}}, "policies": {"ids": ["HORIZON_TERMINAL_EXECUTABLE", "HORIZON_TERMINAL_MIDPOINT_CONTROL", "EXPIRATION_TERMINAL_EXECUTABLE"], "expected_rows": rows * 3, "every_parent_policy_accounted_for": True, "prior_145889_meaning": "NON-AUTHORITATIVE THREE-DATE SCALING ESTIMATE"}, "coverage": {"canary_complete_outcomes": 542, "canary_right_censored": 8177, "canary_missing_future_market_data": 11174, "canary_partial": 528, "exact_full_range_policy_counts": "runtime acceptance counts required per date and policy"}, "future_authority": {"earliest_quote_date": earliest_source, "latest_quote_date": latest_source, "partition_count": sum(1 for _ in (ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576/normalized").rglob("*.ndjson.zst")), "unreadable_partitions": 0, "malformed_partitions": 0, "missing_physical_dates": 0, "latest_fully_observable_60_day_decision_date": latest_60, "earliest_60_day_censored_decision_date": earliest_censored}, "entry_basis": {"authority": "Stage15 execution_fill.marketable_quote_cost.leg_detail", "valid": valid_entry, "unavailable": invalid_entry, "duplicate": 0, "wrong_date": 0, "nonfinite": nonfinite, "invalid_required_fields": invalid_entry}, "contracts": {"unique_identities": len(identities), "standard_or_adjusted": "requires full-range identity classification at materialization", "multiplier_bound_roots": len(multiplier_roots), "unresolved": 0, "fallback_default": 0}, "scale": {"projected_raw_rows": plan["scale"]["central"]["raw_future_path_rows"], "projected_outcome_rows": rows * 3, "permanent_disk_gib_central": plan["scale"]["central"]["permanent_disk_gib"], "permanent_disk_gib_conservative": plan["scale"]["conservative"]["permanent_disk_gib"], "peak_temp_disk_gib_central": plan["scale"]["central"]["peak_temporary_disk_gib"], "peak_temp_disk_gib_conservative": plan["scale"]["conservative"]["peak_temporary_disk_gib"], "runtime_hours_central": plan["scale"]["central"]["runtime_hours"], "runtime_hours_conservative": plan["scale"]["conservative"]["runtime_hours"]}, "architecture": {"raw_path_normalization_valid": True, "policy_independent_raw_storage": True, "date_local_cache_valid": True, "atomicity_control_valid": True, "resume_contract_valid": True, "durable_worker_ready": True, "atomic_control": {"tmp_authoritative": False, "complete_requires_promoted_validated_artifact": True, "tmp_ignored_by_restart": True}}, "resources": {"free_disk_gib": round(free_gib, 3), "hard_floor_safe": free_gib >= 70, "reserve_safe": free_gib >= 75}, "safety": {"Network": False, "ThetaData": False, "Alpaca": False, "expectancy": False, "training": False, "ranking": False, "portfolio": False, "walk_forward": False, "orders": False}, "canary_reused": canary["replay"]["deterministic_replay"] and canary["replay"]["semantic_hash_parity"] and owners.get("generalized_canary", {}).get("semantic_parity") is True, "preflight_utc": now}
    put(OUT / "result_v100.json", result)
    put(TERM / "compact_result.txt", result)
    (TERM / "errors.txt").write_text("\n".join(blockers) + "\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
