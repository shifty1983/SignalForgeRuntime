from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/386_design_selected_post_r015_research_seam_v100"
R015 = ROOT / "artifacts/current_run/381_reconcile_and_freeze_r015_correct_forecast_option_loss_results_v100"
SELECTION = ROOT / "artifacts/current_run/385_select_next_research_seam_from_supported_r015_authorities_v100/selected_post_r015_research_seam_v100.json"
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
    frozen = R015 / "r015_correct_forecast_option_loss_results_frozen_v100.json"
    move_report = R015 / "r015_favorable_move_report_v100.json"
    frozen_sha = sha256_file(frozen)
    selection_sha = sha256_file(SELECTION)
    move_keys = [item["key"] for item in json.loads(move_report.read_text(encoding="utf-8"))]
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    result = {
        "decision": "R017_NO_POSITIVE_MFE_RESPONSE_ATTRIBUTION_V100_DESIGNED",
        "next_gate": "EXECUTE_R017_NO_POSITIVE_MFE_RESPONSE_ATTRIBUTION_CANARY_V100",
        "blocker_count": 0,
        "study_identity": {
            "name": "R017_NO_POSITIVE_MFE_RESPONSE_ATTRIBUTION_V100",
            "central_question": "Why do 41,992 of 60,392 Q2 options never achieve positive option MFE despite correct Forecast direction?",
            "boundary": "PHASE_A_ONLY_DESCRIPTIVE_ATTRIBUTION",
        },
        "authorities": {
            "r015_frozen_artifact": str(frozen),
            "r015_frozen_sha256": frozen_sha,
            "selection_artifact": str(SELECTION),
            "selection_sha256": selection_sha,
            "full_fields": ["decision_date", "candidate_key", "system", "underlying", "horizon_days", "operator_id", "favorable_underlying_move", "mfe", "mae", "realized_option_pnl", "realized_option_ror", "exact_max_loss", "fold", "year", "quarter"],
            "unsupported_fields": ["executable_intrahorizon_observations", "observation_timestamps", "bid_ask", "liquidity", "surface_iv", "legs", "strikes", "expirations", "dte", "greeks"],
            "intrahorizon_classification": "SUMMARY_MFE_MAE_ONLY",
        },
        "populations": {
            "primary": {"definition": "R015 Q2 and MFE <= 0", "expected_rows": 41992, "q2_rows": 60392},
            "reference_a": {"definition": "R015 Q2 and MFE > 0 and terminal outcome < 0", "expected_rows": 17988},
            "reference_b": {"definition": "R014/R015 Q1 correct Forecast and profitable option", "expected_rows": 16656},
            "binding": "DIRECT_FROZEN_CANDIDATE_LEVEL_BINDING_NO_RECONSTRUCTION",
        },
        "response_metrics": {
            "favorable_underlying_move": "abs(realized_underlying_return)",
            "mfe_dollars": "persisted MFE",
            "mae_dollars": "persisted MAE",
            "mfe_over_exact_max_loss": "MFE / exact_max_loss when exact_max_loss > 0",
            "mae_over_exact_max_loss": "MAE / exact_max_loss when exact_max_loss > 0",
            "terminal_ror": "realized_option_pnl / exact_max_loss when exact_max_loss > 0",
            "mfe_per_favorable_move": "MFE / favorable_underlying_move when favorable_underlying_move > 0; otherwise null",
            "undefined_values": "null; no imputation, epsilon, or fabricated sensitivity",
        },
        "favorable_move_bands": {"source": str(move_report), "keys": move_keys, "reuse_exact_r015_boundaries": True, "include_gt_4pct_stress": True},
        "response_states": {
            "NEAR_ZERO_RESPONSE": "MFE == 0",
            "NONPOSITIVE_RESPONSE_WITH_MATERIAL_ADVERSE_EXCURSION": "MFE <= 0 and MAE < 0",
            "OTHER_SUPPORTED_RESPONSE_STATE": "primary rows not in either preceding state",
            "cutoff_policy": "fixed sign conventions only; no outcome-optimized thresholds",
        },
        "diagnostics": {
            "mae_attribution": ["MAE", "MAE/exact_max_loss", "MAE/MFE where MFE != 0", "favorable move", "terminal RoR"],
            "horizons": [5, 10, 20, 40],
            "operators": "every sufficiently supported persisted operator_id; no selection or elimination",
            "temporal": ["fold", "year", "quarter"],
            "references": ["primary vs reference_a", "primary vs reference_b"],
            "large_move_stress": {"band": "GT_4_PCT", "prior_candidates": 9280, "prior_mean_favorable_move": 0.07626, "prior_mean_option_ror": -1.3059, "prior_mfe_positive_rate": 0.2474},
            "exact_risk": "use persisted exact_max_loss; no result-optimized risk bands",
        },
        "interpretation_states": ["OPTION_RESPONSE_WEAK_DESPITE_LARGE_FAVORABLE_MOVE", "OPTION_RESPONSE_FAILURE_PRIMARILY_SMALL_MOVE_ASSOCIATED", "RESPONSE_FAILURE_OPERATOR_DEPENDENT", "RESPONSE_FAILURE_HORIZON_DEPENDENT", "RESPONSE_FAILURE_TEMPORALLY_CONCENTRATED", "MIXED_NO_POSITIVE_MFE_RESPONSE_FAILURE", "INSUFFICIENT_VALID_EVIDENCE"],
        "causal_limits": ["no strike/expiration/DTE/theta/delta/IV/liquidity/execution/Opportunity/exit causality", "no repair recommendation or operator/horizon filter"],
        "execution_architecture": {
            "economic_replay_required": False,
            "historical_reconstruction_required": False,
            "external_data_required": False,
            "planned_units": 39,
            "checkpoint_grain": "one COMPLETE checkpoint per deterministic aggregate partition",
            "partitions": ["primary binding", "five favorable-move bands", "four horizons", "operator partitions", "six temporal folds", "four quarters", "two reference comparisons", "GT_4_PCT stress"],
            "completion_contract": ["COMPLETE unit checkpoints", "deterministic aggregate materialization", "final result artifact", "reconciliation/freeze"],
            "worker": "in-process bounded aggregate preferred; no durable worker required by design",
        },
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "new_economics_executed": False, "opportunity_replay": False, "prior_studies_mutated": False, "production_logic_changed": False, "external_data_access": False},
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = OUT / "r017_no_positive_mfe_response_attribution_design_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    result_sha = sha256_file(result_path)

    entry = {"decision": result["decision"], "status": "DESIGNED", "result_artifact": str(result_path), "result_sha256": result_sha, "population_rows": 41992, "planned_units": 39, "blocker_count": 0, "next_gate": result["next_gate"], "r015_boundary": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED"}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r017_no_positive_mfe_response_attribution_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["active_next_action"] = result["next_gate"]
        data["active_next_stage_id"] = "R017_NO_POSITIVE_MFE_ATTRIBUTION"
        data["active_next_substage_id"] = "CANARY"
        data["updated_utc"] = now
        write_json(path, data)

    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R017 No-Positive-MFE Attribution Designed"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{result['decision']}`\n- Primary population: `41,992`\n- References: `17,988 / 16,656`\n- Replay/reconstruction/Phase B: `false / false / 0`\n- Planned units: `39`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")

    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "study": "R017_NO_POSITIVE_MFE_RESPONSE_ATTRIBUTION_V100", "primary_rows": 41992, "reference_rows": [17988, 16656], "planned_units": 39, "replay": False, "reconstruction": False, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": result["next_gate"]})
    (terminal / "errors.txt").write_text("No execution error. R017 Phase-A attribution design frozen; no economics or replay executed.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R017 design decision={result['decision']} primary=41992 references=17988/16656 units=39 replay=false reconstruction=false phase_b=0 blocker_count=0 next_gate={result['next_gate']}\n", encoding="utf-8")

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
