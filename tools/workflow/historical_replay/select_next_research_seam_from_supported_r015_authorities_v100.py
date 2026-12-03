from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/385_select_next_research_seam_from_supported_r015_authorities_v100"
R015 = ROOT / "artifacts/current_run/381_reconcile_and_freeze_r015_correct_forecast_option_loss_results_v100"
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
    frozen_path = R015 / "r015_correct_forecast_option_loss_results_frozen_v100.json"
    frozen_sha = sha256_file(frozen_path)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    authority_fields = [
        ("candidate identity", "FULL", "R015 exact row/key parity; Q2 population 60,392", False),
        ("realized option P&L / RoR", "FULL", "R015 frozen Q2 outcome and exact-risk reports", False),
        ("exact max loss / exact-risk normalization", "FULL", "R015 exact-risk normalized reports", False),
        ("favorable underlying move magnitude", "FULL", "R015 favorable-move report; Q2 coverage 60,392", False),
        ("option MFE", "FULL", "R015 MFE/MAE report; Q2 coverage 60,392", False),
        ("option MAE", "FULL", "R015 MFE/MAE report; Q2 coverage 60,392", False),
        ("terminal giveback", "FULL", "R015 terminal-giveback report; Q2 coverage 60,392", False),
        ("operator_id", "FULL", "R015 operator report", False),
        ("horizon", "FULL", "R015 horizon report; horizons 5, 10, 20, 40", False),
        ("temporal fold / year / quarter", "FULL", "R015 six-fold and year/quarter stratification", False),
        ("entry executable value", "NONE", "Not persisted as an accepted R015 authority", True),
        ("terminal executable value", "NONE", "Not persisted as an accepted R015 authority", True),
        ("intermediate executable option observations", "NONE", "Not persisted as an accepted R015 authority", True),
        ("observation timestamps", "NONE", "Not persisted as an accepted R015 authority", True),
        ("accepted bid / ask fields", "NONE", "Not persisted as an accepted R015 authority", True),
        ("accepted liquidity fields", "NONE", "Not persisted as an accepted R015 authority", True),
        ("accepted surface / IV fields", "NONE", "Not persisted as an accepted R015 authority", True),
        ("leg descriptors", "NONE", "R015 frozen authority marks legs/strikes/expirations unsupported", True),
        ("strikes", "NONE", "R015 frozen authority marks legs/strikes/expirations unsupported", True),
        ("expirations", "NONE", "R015 frozen authority marks legs/strikes/expirations unsupported", True),
        ("DTE", "NONE", "R015 frozen authority marks DTE unsupported", True),
        ("option Greeks", "NONE", "Not persisted as an accepted R015 authority", True),
    ]

    authority_matrix = [
        {
            "field": field,
            "authority": level,
            "coverage": "Q2 60,392 rows" if level == "FULL" else "not persisted",
            "reconstruction_required": reconstruction,
            "provenance": source,
        }
        for field, level, source, reconstruction in authority_fields
    ]

    seams = [
        {
            "name": "SEAM_A_NO_POSITIVE_MFE",
            "question": "Why do 69.53% of Q2 options never achieve positive MFE?",
            "support_level": "FULL",
            "available_authority": ["favorable underlying move", "option MFE", "option MAE", "exact-risk normalization", "operator_id", "horizon", "temporal fold/year/quarter", "realized option P&L/RoR"],
            "missing_authority": ["intrahorizon observation path/timestamps", "accepted entry/terminal executable observations", "bid/ask/liquidity/surface/IV", "legs/strikes/expirations/DTE/Greeks"],
            "economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
            "answerability": "FULL",
        },
        {
            "name": "SEAM_B_POSITIVE_MFE_TERMINAL_LOSS",
            "question": "Why do 29.79% achieve positive MFE and then finish negative?",
            "support_level": "PARTIAL",
            "available_authority": ["MFE", "terminal P&L", "terminal giveback", "horizon", "operator_id", "temporal fields"],
            "missing_authority": ["MFE timing", "full executable observation path", "causal exit-rule authority"],
            "economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
            "answerability": "PARTIAL",
        },
        {
            "name": "SEAM_C_OPTION_RESPONSE_SCALING",
            "question": "How does option response scale with favorable underlying movement?",
            "support_level": "FULL",
            "available_authority": ["favorable underlying move", "MFE", "MAE", "final P&L", "exact-risk RoR", "horizon", "operator_id"],
            "missing_authority": ["structural leg/surface fields"],
            "economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
            "answerability": "FULL",
        },
        {
            "name": "SEAM_D_OPERATOR_RESPONSE",
            "question": "Do operator_id values differ materially in monetization response?",
            "support_level": "FULL",
            "available_authority": ["operator_id", "favorable move", "MFE/MAE", "terminal result", "exact risk", "horizon"],
            "missing_authority": ["structural leg/surface fields"],
            "economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
            "answerability": "FULL",
        },
        {
            "name": "SEAM_E_HORIZON_RESPONSE",
            "question": "Does horizon explain the response failure?",
            "support_level": "FULL",
            "available_authority": ["horizons 5, 10, 20, 40", "favorable move", "MFE/MAE", "terminal result", "exact risk", "temporal fields"],
            "missing_authority": ["structural leg/surface fields"],
            "economic_replay_required": False,
            "historical_reconstruction_required": False,
            "phase_b_required": False,
            "answerability": "FULL",
        },
        {
            "name": "SEAM_F_EXECUTION_LIQUIDITY_IV",
            "question": "Do existing execution, liquidity, or IV fields explain failure?",
            "support_level": "NOT_SUPPORTED",
            "available_authority": [],
            "missing_authority": ["accepted execution, liquidity, bid/ask, surface/IV fields"],
            "economic_replay_required": False,
            "historical_reconstruction_required": True,
            "phase_b_required": False,
            "answerability": "NOT_SUPPORTED",
        },
        {
            "name": "SEAM_G_EXACT_STRUCTURE",
            "question": "Can exact legs, strikes, expirations, or DTE be studied?",
            "support_level": "NOT_SUPPORTED",
            "available_authority": [],
            "missing_authority": ["accepted leg descriptors, strikes, expirations, DTE, Greeks"],
            "economic_replay_required": False,
            "historical_reconstruction_required": True,
            "phase_b_required": False,
            "answerability": "NOT_SUPPORTED",
        },
    ]

    result = {
        "decision": "NEXT_RESEARCH_SEAM_FROM_R015_SUPPORTED_AUTHORITIES_SELECTED",
        "next_gate": "DESIGN_SELECTED_POST_R015_RESEARCH_SEAM_V100",
        "blocker_count": 0,
        "authority_matrix": authority_matrix,
        "population_coverage": {"q2_rows": 60392, "q2_share_of_r015_q2": 1.0, "temporal_folds": 6, "years": [2023, 2024, 2025], "horizons": [5, 10, 20, 40]},
        "provenance": {"artifact": str(frozen_path), "artifact_sha256": frozen_sha, "decision": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED"},
        "researchable_seams": seams,
        "intrahorizon_authority": {"classification": "SUMMARY_MFE_MAE_ONLY", "available_fields": ["summary MFE", "summary MAE", "terminal giveback", "terminal outcome"], "timestamps": False, "full_path": False, "first_positive_executable_observation": False, "time_above_entry": False},
        "distinguishable_failure_modes": {"barely_responded": "SUPPORTED", "responded_below_risk": "PARTIAL", "responded_then_gave_back": "SUPPORTED", "operator_specific": "SUPPORTED", "horizon_specific": "SUPPORTED", "execution_iv_liquidity": "UNSUPPORTED"},
        "selected_next_seam": {"name": "SEAM_A_NO_POSITIVE_MFE", "question": "Why do 69.53% of Q2 options never achieve positive MFE despite the persisted favorable-move evidence?", "why_highest_explanatory_leverage": "It directly addresses the largest supported R015 failure population and can distinguish response, risk-normalized, operator, horizon, and temporal mechanisms without replay or reconstruction.", "supporting_authority": ["favorable underlying move", "MFE", "MAE", "exact-risk normalization", "operator_id", "horizon", "temporal fold/year/quarter", "realized option P&L/RoR"], "population": {"q2_no_positive_mfe": 41992, "q2_total": 60392, "share": 0.6953238839581402}, "economic_recomputation_required": False, "historical_reconstruction_required": False, "phase_b_required": False},
        "other_viable_seams": ["SEAM_C_OPTION_RESPONSE_SCALING", "SEAM_D_OPERATOR_RESPONSE", "SEAM_E_HORIZON_RESPONSE", "SEAM_B_POSITIVE_MFE_TERMINAL_LOSS"],
        "excluded_seams": ["SEAM_F_EXECUTION_LIQUIDITY_IV", "SEAM_G_EXACT_STRUCTURE", "Opportunity -> Construction intent fidelity", "causal exit-rule optimization"],
        "closed_layers": ["R011", "R012", "R013", "R014", "R015 execution/materialization", "R016 authority recovery"],
        "safety": {"new_economics_executed": False, "opportunity_replay": False, "historical_reconstruction": False, "phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_r016_mutated": False, "production_logic_changed": False, "external_data_access": False},
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = OUT / "selected_post_r015_research_seam_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    result_sha = sha256_file(result_path)

    entry = {"decision": result["decision"], "status": "SELECTED", "result_artifact": str(result_path), "result_sha256": result_sha, "selected_seam": "SEAM_A_NO_POSITIVE_MFE", "blocker_count": 0, "next_gate": result["next_gate"], "r015_boundary": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED"}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r017_selected_post_r015_research_seam_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["active_next_action"] = result["next_gate"]
        data["active_next_stage_id"] = "R017_POST_R015_RESEARCH"
        data["active_next_substage_id"] = "DESIGN_SELECTED_SEAM_A_NO_POSITIVE_MFE"
        data["updated_utc"] = now
        write_json(path, data)

    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R017 Next Research Seam Selected - No Positive MFE"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{result['decision']}`\n- Selected seam: `SEAM_A_NO_POSITIVE_MFE`\n- Population: `41,992 / 60,392`\n- Replay/reconstruction/Phase B: `false / false / false`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")

    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "selected_seam": "SEAM_A_NO_POSITIVE_MFE", "population": "41992 / 60392", "replay": False, "reconstruction": False, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": result["next_gate"]})
    (terminal / "errors.txt").write_text("No execution error. Selected one supported post-R015 research seam; no economics or replay executed.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R017 seam selection decision={result['decision']} selected=SEAM_A_NO_POSITIVE_MFE population=41992/60392 replay=false reconstruction=false phase_b=0 blocker_count=0 next_gate={result['next_gate']}\n", encoding="utf-8")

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
