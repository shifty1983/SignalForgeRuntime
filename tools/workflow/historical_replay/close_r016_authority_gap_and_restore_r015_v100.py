from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/384_close_r016_authority_gap_and_restore_r015_v100"
R015 = ROOT / "artifacts/current_run/381_reconcile_and_freeze_r015_correct_forecast_option_loss_results_v100"
R016 = ROOT / "artifacts/current_run/383_execute_r016_opportunity_to_construction_intent_fidelity_canary_v100"
WORKFLOW = ROOT / "workflow/current"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    r015_path = R015 / "r015_correct_forecast_option_loss_results_frozen_v100.json"
    r016_path = R016 / "r016_opportunity_to_construction_intent_fidelity_canary_result_v100.json"
    r015_sha = sha256_file(r015_path)
    r016_sha = sha256_file(r016_path)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    inventory = [
        {
            "question": "MFE/MAE path behavior",
            "authority": "FULL",
            "new_economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
        },
        {
            "question": "Terminal giveback timing",
            "authority": "FULL",
            "new_economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
        },
        {
            "question": "Favorable underlying move versus option response",
            "authority": "FULL",
            "new_economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
        },
        {
            "question": "Operator ID differences",
            "authority": "FULL",
            "new_economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
        },
        {
            "question": "Horizon differences",
            "authority": "FULL",
            "new_economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
        },
        {
            "question": "Existing exact-risk behavior",
            "authority": "FULL",
            "new_economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
        },
        {
            "question": "Already-persisted entry/execution fields",
            "authority": "PARTIAL",
            "new_economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
        },
        {
            "question": "Already-persisted surface/IV fields",
            "authority": "PARTIAL",
            "new_economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
        },
    ]

    result = {
        "decision": "R016_AUTHORITY_GAP_CLOSED_R015_RESEARCH_BOUNDARY_RESTORED_ACCEPTED",
        "next_gate": "SELECT_NEXT_RESEARCH_SEAM_FROM_SUPPORTED_R015_AUTHORITIES_V100",
        "blocker_count": 0,
        "r016_closure": {
            "status": "CLOSED_AUTHORITY_GAP",
            "terminal_disposition": "HISTORICAL_OPPORTUNITY_AUTHORITY_IRRECOVERABLE_UNDER_ACCEPTED_PROVENANCE",
            "authority_gap": {
                "original_opportunity_payloads_absent": "786 / 786",
                "persisted_expected_shas": "786 / 786",
                "exact_historical_adapter_sha256": "91d3bf3556e2dfc8d65635728a6a70422d8dda6c1e208cbfb4a3818e48290608",
                "exact_historical_adapter_bytes_recovered": False,
                "current_adapter_sha256": "e79e199868f03cbd299a44d56778e31618e9a1fb6939e703df62aab59bf89e87",
                "expected_sha_replay_oracle_available": False,
                "opportunity_replay_executed": False,
            },
            "reopen_conditions": [
                "exact historical adapter bytes matching SHA-256 91d3bf...",
                "an original accepted Opportunity payload",
                "another independently accepted artifact proving the historical serialization path",
            ],
            "negative_finding_boundary": "Historical Opportunity intent fidelity is not measurable from accepted preserved authority.",
            "economic_conclusion": False,
        },
        "r015_restored_authority": {
            "decision": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED",
            "classification": "MIXED_Q2_FAILURE_MECHANISMS",
            "result_artifact": str(r015_path),
            "result_sha256": r015_sha,
            "q2_population": 60392,
            "construction_not_aligned": {"count": 54288, "share": 0.8989270102000265, "gross_option_pnl": -5812348.0},
            "alignment_unsupported": {"count": 6104, "share": 0.1010729897999735, "gross_option_pnl": -404452.0},
            "no_positive_excursion": {"count": 41992, "share": 0.6952576493575275, "gross_option_pnl": -4809624.0},
            "positive_excursion_terminal_loss": {"count": 17988, "share": 0.2977874552914293, "gross_option_pnl": -1407176.0},
            "remaining_mfe_state": 412,
            "large_move_gt_4pct": {"candidates": 9280, "mean_favorable_underlying_move": 0.07626, "mean_option_ror": -1.3059, "mfe_positive_rate": 0.2474},
            "q1_correct_forecast_profitable_option": {"count": 16656, "gross_option_pnl": 2227032.0, "mean_ror": 0.7838, "mfe_positive_rate": 1.0},
            "q3_incorrect_forecast_profitable_option": {"count": 12396},
            "construction_alignment_interpretation": "DESCRIPTIVE_NOT_CAUSAL",
            "causal_inference": "NONE",
        },
        "substantially_weakened_explanations": [
            "Forecast direction alone is sufficient",
            "A narrower score/expectancy bucket solves the problem",
            "A supported structural cohort is already profitable",
            "Correct direction plus a sufficiently large underlying move is sufficient",
            "Terminal exit alone explains most Q2 losses",
        ],
        "supported_mechanisms": [
            "weak/mixed upstream directional information",
            "large population of correct-Forecast options that never achieve positive MFE",
            "meaningful minority that achieve positive MFE and later finish negative",
            "option profitability can occur despite incorrect terminal Forecast direction",
            "unresolved construction/payoff compatibility",
            "unresolved path/timing effects",
        ],
        "unresolved_questions": [
            "exact reason aligned/favorable moves fail to monetize",
            "precise strike contribution",
            "precise expiration/DTE contribution",
            "Greek exposure contribution",
            "IV/volatility contribution",
            "bid/ask/execution contribution",
            "causal exit-rule contribution",
            "Opportunity to Construction intent fidelity",
            "exact strategy-family causal attribution",
        ],
        "supported_future_research_inventory": inventory,
        "safety": {
            "opportunity_replay": False,
            "economic_recomputation": 0,
            "phase_b_decision_rows": 0,
            "phase_b_outcomes": 0,
            "phase_b_future_paths": 0,
            "phase_b_quote_partitions": 0,
            "holdout_exposed": False,
            "r011_r015_mutation": 0,
            "production_logic_changed": False,
            "external_data_access": False,
        },
        "evidence": {
            "r016_result_artifact": str(r016_path),
            "r016_result_sha256": r016_sha,
            "r015_frozen_result_artifact": str(r015_path),
            "r015_frozen_result_sha256": r015_sha,
        },
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = OUT / "r016_authority_gap_closure_and_r015_boundary_result_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    result_sha = sha256_file(result_path)

    workflow_entry = {
        "decision": result["decision"],
        "status": "CLOSED_AUTHORITY_GAP",
        "result_artifact": str(result_path),
        "result_sha256": result_sha,
        "terminal_disposition": result["r016_closure"]["terminal_disposition"],
        "original_opportunity_payloads_absent": "786 / 786",
        "exact_historical_adapter_recovered": False,
        "opportunity_replay_executed": False,
        "r015_boundary": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED",
        "blocker_count": 0,
        "next_gate": result["next_gate"],
    }
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r016_opportunity_to_construction_intent_fidelity_attribution_v100"] = workflow_entry
        data["r016_authority_gap_closure_v100"] = workflow_entry
        data["next_gate"] = result["next_gate"]
        data["updated_utc"] = now
        if filename == "signalforge_current_stage_status.json":
            data["active_next_action"] = result["next_gate"]
            data["active_next_stage_id"] = "R015_RESEARCH_BOUNDARY"
            data["active_next_substage_id"] = "SUPPORTED_R015_AUTHORITIES"
        else:
            data["active_next_action"] = result["next_gate"]
            data["active_next_stage_id"] = "R015_RESEARCH_BOUNDARY"
            data["active_next_substage_id"] = "SUPPORTED_R015_AUTHORITIES"
        write_json(path, data)

    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R016 Authority Gap Closed - R015 Research Boundary Restored"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        text += (
            f"\n{marker}\n\nUpdated UTC: `{now}`\n\n"
            f"- Decision: `{result['decision']}`\n"
            "- R016 status: `CLOSED_AUTHORITY_GAP`\n"
            "- Exact historical Opportunity payloads: absent `786 / 786`\n"
            "- Exact historical adapter SHA: `91d3bf...` not recovered\n"
            "- Opportunity replay/economics/Phase B/holdout: `false / 0 / 0 / false`\n"
            "- Research boundary restored: `R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED`\n"
            f"- Next gate: `{result['next_gate']}`\n"
        )
        ledger.write_text(text, encoding="utf-8")

    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {
        "is_ready": True,
        "decision": result["decision"],
        "blocker_count": 0,
        "r016_status": "CLOSED_AUTHORITY_GAP",
        "r015_boundary": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED",
        "opportunity_replay": False,
        "phase_b_accessed": 0,
        "holdout_exposed": False,
        "next_gate": result["next_gate"],
    })
    (terminal / "errors.txt").write_text("No execution error. R016 authority gap closed; no Opportunity replay or economics executed.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R016 closure decision={result['decision']} r015_boundary=restored replay=false economics=0 phase_b=0 holdout=false blocker_count=0 next_gate={result['next_gate']}\n", encoding="utf-8")

    lock_path = WORKFLOW / "CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        lock["files"][filename] = {"sha256": sha256_file(path), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    write_json(lock_path, lock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
