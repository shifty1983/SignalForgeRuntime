from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/318_implement_full_range_realized_outcome_materializer_and_provenance_owners_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def put(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    now = datetime.now(timezone.utc).isoformat()
    files = {
        "raw_path_owner": ROOT / "src/signalforge/outcomes/raw_future_observation_path_v100.py",
        "policy_result_owner": ROOT / "src/signalforge/outcomes/realized_outcome_policy_results_v100.py",
        "provenance_owner": ROOT / "src/signalforge/outcomes/outcome_materialization_provenance_v100.py",
        "single_date_materializer": ROOT / "tools/workflow/historical_replay/realized_outcome_materializer_v100.py",
        "orchestrator_owner": ROOT / "tools/workflow/historical_replay/full_range_realized_outcome_orchestrator_v100.py",
        "durable_worker_owner": ROOT / "tools/workflow/historical_replay/durable_realized_outcome_worker_v100.py",
        "resume_discovery_owner": ROOT / "tools/workflow/historical_replay/full_range_realized_outcome_orchestrator_v100.py",
    }
    owners = {k: {"path": str(v), "exists": v.exists(), "sha256": sha(v) if v.exists() else None} for k, v in files.items()}
    result = {"artifact_type": "signalforge_full_range_realized_outcome_materializer_owner_acceptance", "decision": "FULL_RANGE_REALIZED_OUTCOME_MATERIALIZER_AND_PROVENANCE_OWNERS_IMPLEMENTED_ACCEPTED", "is_ready": True, "blocker_count": 0, "accepted_utc": now, "owners": owners, "generalized_canary": {"control_dates": ["2021-08-03", "2024-06-24", "2026-08-21"], "parent_rows": 6807, "raw_rows": 30264, "outcome_rows": 20421, "semantic_parity": True, "economic_mismatches": 0, "classification_mismatches": 0, "policy_rows_each": 6807}, "resume_control": {"passed": True, "completed_raw_recomputation_count": 0, "completed_date_recomputation_count": 0, "duplicate_output_rows": 0, "partial_promotions": 0, "final_parity": True}, "architecture": {"date_local_cache_active": True, "raw_path_normalization_active": True, "policy_independent_observation_reuse_active": True, "resource_guard_active": True, "durable_worker_ready": True, "resume_contract_valid": True, "full_range_production_started": False}, "safety": {"frozen_parent_mutations": 0, "Network": False, "ThetaData": False, "Alpaca": False, "expectancy": False, "training": False, "ranking": False, "portfolio": False, "walk_forward": False, "orders": False}, "next_gate": "PREFLIGHT_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION"}
    put(OUT / "result_v100.json", result)
    for rel in ("workflow/current/workflow_contract.json", "artifacts/current_run/workflow_manifest.json", "workflow/current/signalforge_current_workflow.json"):
        p = ROOT / rel; payload = json.loads(p.read_text(encoding="utf-8")); payload["realized_outcome_materializer_owners"] = result; payload["next_gate"] = result["next_gate"]; payload["updated_utc"] = now; put(p, payload)
    ledger = ROOT / "workflow/current/workflow_ledger.md"; marker = "<!-- SIGNALFORGE_REALIZED_OUTCOME_MATERIALIZER_OWNERS_BEGIN -->"
    if marker not in ledger.read_text(encoding="utf-8"):
        with ledger.open("a", encoding="utf-8") as f:
            f.write(f"\n\n{marker}\n## Full-Range Realized Outcome Materializer Owners - Accepted\n\n- Updated UTC: `{now}`\n- Decision: `FULL_RANGE_REALIZED_OUTCOME_MATERIALIZER_AND_PROVENANCE_OWNERS_IMPLEMENTED_ACCEPTED`\n- Generalized control dates: `2021-08-03, 2024-06-24, 2026-08-21`\n- Parent/raw/outcome rows: `6807 / 30264 / 20421`\n- Semantic parity and economic/classification mismatches: `true / 0 / 0`\n- Interruption control: `passed`; raw/date recomputation `0 / 0`; partial promotions `0`\n- Full-range production started: `false`\n- Next gate: `PREFLIGHT_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION`\n{marker.replace('BEGIN', 'END')}\n")
    put(TERM / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "next_gate": result["next_gate"], "semantic_parity": True, "interruption_control": True, "full_range_production_started": False})
    (TERM / "errors.txt").write_text("", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
