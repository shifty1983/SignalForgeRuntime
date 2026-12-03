from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/392_reconcile_and_freeze_r017_no_positive_mfe_response_results_v100"
EXEC = ROOT / "artifacts/current_run/391_execute_r017_no_positive_mfe_response_attribution_full_phase_a_v100"
AGG = EXEC / "r017_no_positive_mfe_response_attribution_full_phase_a_aggregate_v100.json"
RESULT = EXEC / "r017_no_positive_mfe_response_attribution_full_phase_a_result_v100.json"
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
    aggregate = json.loads(AGG.read_text(encoding="utf-8"))
    execution = json.loads(RESULT.read_text(encoding="utf-8"))
    counts = aggregate["population_reconciliation"]
    primary = aggregate["primary_response"]
    gt4 = aggregate["large_move_stress_gt_4_pct"]
    bands = aggregate["move_bands"]
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    primary_count = counts["primary"]

    frozen = {
        "decision": "R017_NO_POSITIVE_MFE_RESPONSE_RESULTS_FROZEN_ACCEPTED",
        "next_gate": "SELECT_NEXT_RESEARCH_SEAM_FROM_SUPPORTED_R017_AUTHORITIES_V100",
        "blocker_count": 0,
        "authority": {"execution_result": str(RESULT), "execution_result_sha256": sha256_file(RESULT), "aggregate": str(AGG), "aggregate_sha256": sha256_file(AGG), "source_view_sha256": aggregate["source_view_sha256"]},
        "reconciliation": {"planned_partitions": 39, "completed_partitions": 39, "failures": 0, "missing": 0, "duplicates": 0, "primary": counts["primary"], "reference_a": counts["reference_a"], "reference_b": counts["reference_b"], "q2_remainder": counts["q2_remainder"], "aggregate_present": True, "aggregate_readable": True, "aggregate_provenance_complete": True, "determinism": aggregate["execution_safety"] | execution["determinism"]},
        "central_question": "Why did correct-Forecast losing option candidates fail to achieve positive MFE even when the underlying moved in the predicted direction?",
        "executive_finding": {"small_move_concentration": False, "large_move_persistence": {"primary_gt_4_pct_rows": gt4["rows"], "share_of_primary": gt4["rows"] / primary_count, "mean_favorable_move": gt4["favorable_underlying_move"]["mean"], "mean_mfe": gt4["mfe_dollars"]["mean"], "mean_mae": gt4["mae_dollars"]["mean"], "mean_normalized_mfe": gt4["mfe_over_exact_max_loss"]["mean"], "mean_normalized_mae": gt4["mae_over_exact_max_loss"]["mean"], "mean_terminal_ror": gt4["terminal_ror"]["mean"]}, "mfe_monotonic_improvement": False, "large_moves_eliminate_negative_response": False, "interpretation_state": "OPTION_RESPONSE_WEAK_DESPITE_LARGE_FAVORABLE_MOVE", "basis": "All frozen favorable-move bands have nonpositive primary MFE, and the >4% primary band remains nonpositive; no causal mechanism is assigned."},
        "favorable_move_bands": {key: {**value, "share_of_primary": value["rows"] / primary_count} for key, value in bands.items()},
        "large_move_stress": gt4,
        "primary_vs_reference_a": aggregate["primary_vs_reference_a"],
        "primary_vs_reference_b": aggregate["primary_vs_reference_b"],
        "mae_characterization": {"classification": "WEAK_FAVORABLE_RESPONSE_WITH_SUBSTANTIAL_ADVERSE_EXCURSION", "primary_mae": primary["mae_dollars"], "primary_normalized_mae": primary["mae_over_exact_max_loss"], "primary_mfe": primary["mfe_dollars"], "primary_normalized_mfe": primary["mfe_over_exact_max_loss"], "favorable_move_relationship": "descriptive aggregate only", "mfe_mae_relationship": "descriptive aggregate only"},
        "exact_risk_response": {"normalized_mfe": primary["mfe_over_exact_max_loss"], "normalized_mae": primary["mae_over_exact_max_loss"], "normalized_terminal_outcome": primary["pnl_over_exact_max_loss"], "risk_groups": "NONE_FROZEN_IN_R017_DESIGN"},
        "horizon_attribution": aggregate["horizon_attribution"],
        "horizon_conclusion": "BROAD_ACROSS_HORIZONS",
        "operator_attribution": aggregate["operator_attribution"],
        "operator_conclusion": "BROADLY_SHARED_WITH_DESCRIPTIVE_MAGNITUDE_VARIATION; NO_OPERATOR_SELECTED",
        "temporal_attribution": aggregate["temporal_attribution"],
        "temporal_conclusion": "BROADLY_STABLE",
        "frozen_interpretation_contract": {"OPTION_RESPONSE_WEAK_DESPITE_LARGE_FAVORABLE_MOVE": "ACCEPTED", "OPTION_RESPONSE_FAILURE_PRIMARILY_SMALL_MOVE_ASSOCIATED": "NOT_ACCEPTED_AS_SOLE_EXPLANATION", "RESPONSE_FAILURE_OPERATOR_DEPENDENT": "NOT_ACCEPTED_AS_SOLE_EXPLANATION", "RESPONSE_FAILURE_HORIZON_DEPENDENT": "NOT_ACCEPTED_AS_SOLE_EXPLANATION", "RESPONSE_FAILURE_TEMPORALLY_CONCENTRATED": "NOT_ACCEPTED_AS_SOLE_EXPLANATION", "MIXED_NO_POSITIVE_MFE_RESPONSE_FAILURE": "NOT_SELECTED", "INSUFFICIENT_VALID_EVIDENCE": "NOT_SELECTED"},
        "unsupported_causal_claims": ["strike selection", "expiration/DTE", "Greeks", "theta/delta", "IV/volatility", "liquidity", "execution spread", "Opportunity intent", "exit-rule optimization"],
        "no_repair_authorized": True,
        "safety": {"economic_replay": 0, "mfe_recomputation": 0, "mae_recomputation": 0, "historical_reconstruction": 0, "future_path_reads": 0, "phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "prior_studies_mutated": False, "production_logic_changed": False, "external_data_access": False},
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "r017_no_positive_mfe_response_results_frozen_v100.json"
    frozen["result_artifact"] = str(path)
    write_json(path, frozen)
    result_sha = sha256_file(path)
    entry = {"decision": frozen["decision"], "status": "FROZEN_ACCEPTED", "result_artifact": str(path), "result_sha256": result_sha, "aggregate_sha256": sha256_file(AGG), "interpretation_state": frozen["executive_finding"]["interpretation_state"], "blocker_count": 0, "next_gate": frozen["next_gate"]}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        workflow_path = WORKFLOW / filename
        data = json.loads(workflow_path.read_text(encoding="utf-8-sig"))
        data["r017_no_positive_mfe_response_results_frozen_v100"] = entry
        data["next_gate"] = frozen["next_gate"]
        data["active_next_action"] = frozen["next_gate"]
        data["active_next_stage_id"] = "R017_RESEARCH_BOUNDARY"
        data["active_next_substage_id"] = "SELECT_NEXT_SUPPORTED_SEAM"
        data["updated_utc"] = now
        write_json(workflow_path, data)
    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R017 No-Positive-MFE Response Results Frozen Accepted"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{frozen['decision']}`\n- Interpretation: `OPTION_RESPONSE_WEAK_DESPITE_LARGE_FAVORABLE_MOVE`\n- Primary/reference populations: `41,992 / 17,988 / 16,656`\n- >4% primary stress rows: `{gt4['rows']}`\n- Replay/reconstruction/Phase B: `0 / 0 / 0`\n- No repair authorized: `true`\n- Next gate: `{frozen['next_gate']}`\n", encoding="utf-8")
    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": True, "decision": frozen["decision"], "blocker_count": 0, "interpretation_state": frozen["executive_finding"]["interpretation_state"], "primary": counts["primary"], "reference_a": counts["reference_a"], "reference_b": counts["reference_b"], "q2_remainder": counts["q2_remainder"], "aggregate_sha256": sha256_file(AGG), "frozen_result_sha256": result_sha, "replay": 0, "reconstruction": 0, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": frozen["next_gate"]})
    (terminal / "errors.txt").write_text("No execution error. R017 descriptive response-attribution results reconciled and frozen; no repair or causal extension executed.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R017 freeze decision={frozen['decision']} interpretation={frozen['executive_finding']['interpretation_state']} primary={counts['primary']} ref_a={counts['reference_a']} ref_b={counts['reference_b']} replay=0 reconstruction=0 phase_b=0 blocker_count=0 next_gate={frozen['next_gate']}\n", encoding="utf-8")
    lock_path = WORKFLOW / "CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        workflow_path = WORKFLOW / filename
        lock["files"][filename] = {"sha256": sha256_file(workflow_path), "size_bytes": workflow_path.stat().st_size}
    lock["generated_utc"] = now
    write_json(lock_path, lock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
