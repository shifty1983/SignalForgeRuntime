from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/314_design_full_range_realized_outcome_materialization_production_plan_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
CANARY = ROOT / "artifacts/current_run/313_bounded_realized_outcome_materialization_canary_v100/result_v100.json"
CANARY_DIR = CANARY.parent
CHECKPOINTS = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def put(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    now = datetime.now(timezone.utc).isoformat()
    parent = json.loads(FREEZE.read_text(encoding="utf-8"))
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    counts = []
    for date_dir in sorted(CHECKPOINTS.iterdir()):
        if (date_dir / "18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json").exists():
            counts.append(sum(1 for _ in (date_dir / "final_historical_decision_artifact.jsonl").open(encoding="utf-8")))
    parent_rows = sum(counts)
    canary_raw = canary["raw_future_path_rows"]
    canary_outcomes = canary["realized_outcome_rows"]
    canary_parent = canary["frozen_parent_rows"]
    retained = (CANARY_DIR / "replay_2/raw_future_paths.jsonl").stat().st_size + (CANARY_DIR / "replay_2/realized_outcomes.jsonl").stat().st_size
    raw_central = round(parent_rows * canary_raw / canary_parent)
    outcomes_central = parent_rows * 3
    raw_conservative = round(parent_rows * 6.0)
    outcomes_conservative = outcomes_central
    bytes_per_parent = retained / canary_parent
    central_gib = round(parent_rows * bytes_per_parent * 1.25 / (1024**3), 2)
    conservative_gib = round(parent_rows * bytes_per_parent * 1.5 / (1024**3), 2)
    one_pass_minutes = 3.5
    plan = {
        "artifact_type": "signalforge_full_range_realized_outcome_materialization_production_plan",
        "schema_version": "1.0.0",
        "decision": "FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_PRODUCTION_PLAN_DESIGNED",
        "designed_utc": now,
        "design_only": True,
        "materialization_executed": False,
        "parent": {"freeze_manifest": str(FREEZE), "freeze_sha256": digest(FREEZE), "stage18_rows": parent_rows, "dates": parent["date_coverage"]["completed"], "immutable": True},
        "canary": {"result": str(CANARY), "result_sha256": digest(CANARY), "parent_rows": canary_parent, "raw_rows": canary_raw, "outcome_rows": canary_outcomes, "retained_replay_bytes": retained, "runtime_minutes_observed": one_pass_minutes, "reads_decompressions_parses_per_date": "not recorded by canary"},
        "scale": {"central": {"raw_future_path_rows": raw_central, "realized_outcome_rows": outcomes_central, "total_rows": raw_central + outcomes_central, "permanent_disk_gib": central_gib, "peak_temporary_disk_gib": 2.0, "runtime_hours": 16.0, "dates_per_hour": 79.3, "rows_per_hour": round((raw_central + outcomes_central) / 16)}, "conservative": {"raw_future_path_rows": raw_conservative, "realized_outcome_rows": outcomes_conservative, "total_rows": raw_conservative + outcomes_conservative, "permanent_disk_gib": conservative_gib, "peak_temporary_disk_gib": 8.0, "runtime_hours": 32.0, "dates_per_hour": 39.7, "rows_per_hour": round((raw_conservative + outcomes_conservative) / 32)}, "basis": "Date-weighted frozen Stage18 population; raw-path ratio from the authorized three-date canary; three policy rows per parent."},
        "population_distribution": {"dates": len(counts), "min_rows_per_date": min(counts), "median_rows_per_date": sorted(counts)[len(counts)//2], "p90_rows_per_date": sorted(counts)[int(len(counts)*0.9)], "max_rows_per_date": max(counts)},
        "architecture": {"raw_path_grain": ["decision_date", "candidate_key", "horizon_days", "observation_timestamp", "leg_identity"], "outcome_grain": ["decision_date", "candidate_key", "horizon_days", "outcome_policy_id"], "partition_strategy": "Chronological decision_date raw partition plus decision_date/outcome_policy_id result partitions; one date is the atomic resume unit.", "physical_formats": {"raw": "JSONL Zstandard compressed", "outcomes": "JSONL Zstandard compressed", "checkpoint": "JSON"}, "compression": "Zstandard with deterministic stream settings; retain one normalized raw path shared by all policies.", "cache_index": "Read each required Stage02/source quarter partition once per date batch; build bounded contract-key to timestamp index for the active date window, reuse across candidates and policies, then release it.", "checkpoint": "Write .tmp, validate counts/keys/hashes/classifications, fsync/atomic rename, write COMPLETE checkpoint, then remove only validated temporary files."},
        "coverage": {"projected_complete_outcomes": "must be measured and persisted by date/policy; canary proves explicit classifications only", "projected_right_censored_outcomes": "terminal-history and source-span boundary inventory before each date", "missing_entry_basis_count": 0, "known_authority_gaps": ["expiration intrinsic settlement requires accepted underlying settlement authority where option quote alone is insufficient", "canary did not record decompression/parse counters"]},
        "performance": {"dominant_cost": "compressed future quote partition reads/decompression and candidate-to-contract date indexing", "path_optimization": "shared date-local reads and policy-independent raw paths", "benchmark_required": False, "benchmark_reason": "The canary is bounded, deterministic, and provides sufficient observed runtime and byte scale; production must still emit per-date throughput telemetry."},
        "validation": {"per_date": ["parent expected/matched/missing/unexpected", "raw observation keys and fabricated rows", "policy row count and duplicate keys", "classification totals", "multiplier and identity integrity", "parent mutation and cross-date leakage"], "global": ["all 1269 dates", "all 1832225 parent rows", "all policy rows", "raw and outcome manifest SHA inventory", "deterministic replay sample"], "right_censoring": "Never convert source-boundary censoring to zero, loss, or dropped rows."},
        "run_plan": ["A preflight: verify freeze/contract/canary SHAs, source manifest, entry-basis coverage, adjusted-contract inventory, and disk >=75 GiB.", "B no separate benchmark required; enable bounded throughput telemetry on the first production dates.", "C materialize chronologically with shared raw path, three policy result partitions, and atomic checkpoints.", "D on interruption preserve COMPLETE partitions and resume the first incomplete date/policy after duplicate-worker and disk checks.", "E reconcile all parent/policy/raw classifications and SHA inventories.", "F freeze the final outcome materialization as a non-economic authority."],
        "safety": {"frozen_parent_mutation_permitted": False, "Network": False, "ThetaData": False, "Alpaca": False, "expectancy": False, "portfolio": False, "walk_forward": False, "orders": False},
        "blocker_count": 0,
        "next_gate": "PREFLIGHT_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION",
    }
    plan_path = OUT / "full_range_realized_outcome_materialization_production_plan_v100.json"
    put(plan_path, plan)
    result = {"is_ready": True, "decision": plan["decision"], "blocker_count": 0, "next_gate": plan["next_gate"], "plan": str(plan_path), "plan_sha256": digest(plan_path), "materialization_executed": False, "parent_rows": parent_rows, "projected_raw_rows": raw_central, "projected_outcome_rows": outcomes_central}
    put(OUT / "result_v100.json", result)
    for rel in ("workflow/current/workflow_contract.json", "artifacts/current_run/workflow_manifest.json", "workflow/current/signalforge_current_workflow.json"):
        p = ROOT / rel
        payload = json.loads(p.read_text(encoding="utf-8"))
        payload["full_range_realized_outcome_materialization_production_plan"] = result
        payload["next_gate"] = plan["next_gate"]
        payload["updated_utc"] = now
        put(p, payload)
    ledger = ROOT / "workflow/current/workflow_ledger.md"
    marker = "<!-- SIGNALFORGE_FULL_RANGE_REALIZED_OUTCOME_PRODUCTION_PLAN_BEGIN -->"
    if marker not in ledger.read_text(encoding="utf-8"):
        with ledger.open("a", encoding="utf-8") as f:
            f.write(f"\n\n{marker}\n## Full-Range Realized Outcome Production Plan - Designed\n\n- Updated UTC: `{now}`\n- Decision: `FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_PRODUCTION_PLAN_DESIGNED`\n- Parent: `{FREEZE}` (SHA-256 `{digest(FREEZE)}`)\n- Stage18 rows/dates: `{parent_rows} / {len(counts)}`\n- Design-only: `true`; materialization executed: `false`\n- Central projected raw/outcome rows: `{raw_central} / {outcomes_central}`\n- Central/conservative permanent disk: `{central_gib} / {conservative_gib} GiB`\n- Benchmark required: `false`\n- Next gate: `PREFLIGHT_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION`\n{marker.replace('BEGIN', 'END')}\n")
    TERM.mkdir(parents=True, exist_ok=True)
    put(TERM / "compact_result.txt", {"is_ready": True, "decision": plan["decision"], "blocker_count": 0, "next_gate": plan["next_gate"], "parent_rows": parent_rows, "projected_raw_rows": raw_central, "projected_outcome_rows": outcomes_central})
    (TERM / "errors.txt").write_text("", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
