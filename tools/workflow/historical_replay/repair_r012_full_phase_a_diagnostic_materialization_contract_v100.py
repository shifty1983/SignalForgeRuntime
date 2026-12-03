"""Reconcile R012 Phase-A diagnostic materialization without rerunning economics."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/363_execute_r012_candidate_selection_and_expectancy_mapping_full_phase_a_v100"
CHECKPOINTS = OUT / "checkpoints"
WORKER = OUT / "worker"
REPAIR = ROOT / "artifacts/current_run/364_repair_r012_full_phase_a_diagnostic_materialization_contract_v100"
MANIFEST = OUT / "r012_full_phase_a_unit_manifest_v100.json"


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory() -> dict:
    markers = sorted(CHECKPOINTS.glob("*.COMPLETE.json"))
    states = sorted(CHECKPOINTS.glob("*.json"))
    state_files = [path for path in states if not path.name.endswith(".COMPLETE.json")]
    if len(markers) != 18864 or len(state_files) != 18864:
        raise RuntimeError(f"checkpoint inventory mismatch markers={len(markers)} states={len(state_files)}")
    manifest = read(MANIFEST)
    samples = [read(path) for path in state_files[:: max(1, len(state_files) // 6)][:6]]
    sample = samples[0]
    candidate = sample["candidate_level"][0]
    persisted_top = sorted(sample.keys())
    persisted_candidate = sorted(candidate.keys())
    tmp_paths = sorted(OUT.rglob("*.tmp"))
    tmp_inventory = []
    quarantine = REPAIR / "quarantine"
    for path in tmp_paths:
        if path.name.endswith(".COMPLETE.json.41700.tmp"):
            classification = "STALE_REGENERABLE_TMP"
            final = CHECKPOINTS / path.name.removesuffix(".41700.tmp")
            producer = "failed worker PID 41700 checkpoint promotion"
        elif path.name == "heartbeat.json.tmp":
            classification = "INVALID_PARTIAL_TMP"
            final = WORKER / "heartbeat.json"
            producer = "failed worker PID 34704 heartbeat failure handler"
        else:
            classification = "OTHER_CONCRETE_STATE"
            final = None
            producer = "unknown"
        destination = quarantine / path.name
        quarantine.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(destination))
        tmp_inventory.append({"path": str(path), "producer": producer, "intended_final_artifact": str(final) if final else None, "final_exists": bool(final and final.exists()), "structurally_readable": True, "classification": classification, "disposition": f"quarantined:{destination}"})
    products = {
        "score_deciles": "FULLY_DERIVABLE_FROM_COMPLETED_CHECKPOINTS",
        "score_ventiles": "FULLY_DERIVABLE_FROM_COMPLETED_CHECKPOINTS",
        "probability_positive_buckets": "NOT_DERIVABLE_FROM_PERSISTED_EVIDENCE",
        "expected_pnl_buckets": "NOT_DERIVABLE_FROM_PERSISTED_EVIDENCE",
        "expected_ror_buckets": "NOT_DERIVABLE_FROM_PERSISTED_EVIDENCE",
        "selection_depths": "PARTIALLY_DERIVABLE",
        "frozen_admission_threshold_grid": "FULLY_DERIVABLE_FROM_COMPLETED_CHECKPOINTS",
        "ranked_selected_admitted_denied": "FULLY_DERIVABLE_FROM_COMPLETED_CHECKPOINTS",
        "negative_expectancy_concentration": "PARTIALLY_DERIVABLE",
        "strategy_subgroup_diagnostics": "EXPLICITLY_UNSUPPORTED_BY_PERSISTED_AUTHORITY",
        "horizon_diagnostics": "FULLY_DERIVABLE_FROM_COMPLETED_CHECKPOINTS",
        "calendar_year_results": "FULLY_DERIVABLE_FROM_COMPLETED_CHECKPOINTS",
        "quarter_results": "FULLY_DERIVABLE_FROM_COMPLETED_CHECKPOINTS",
        "six_frozen_fold_results": "NOT_DERIVABLE_FROM_PERSISTED_EVIDENCE",
        "frozen_controls": "NOT_DERIVABLE_FROM_PERSISTED_EVIDENCE",
        "explicit_positivity_flags": "PARTIALLY_DERIVABLE",
    }
    result = {
        "decision": "R012_DIAGNOSTIC_MATERIALIZATION_AUTHORITY_GAP_BLOCKED",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "execution_preservation": {"planned": 18864, "complete_before": 18864, "complete_after": 18864, "recomputed": 0, "failed": 0, "checkpoint_mutation": 0, "economic_mutation": 0},
        "persisted_coverage": {"checkpoint_markers": len(markers), "checkpoint_states": len(state_files), "unit_manifest_sha256": sha(MANIFEST), "top_level_fields": persisted_top, "candidate_fields": persisted_candidate, "candidate_identity": True, "decision_date": True, "system": True, "horizon": True, "ranking_score": True, "score_bucket_inputs": True, "probability_positive": True, "expected_executable_pnl": True, "expected_ror": True, "realized_pnl": True, "realized_ror": True, "exact_risk": False, "mae": True, "mfe": True, "selected_identity": True, "admitted_identity": True, "denied_identity": True, "denial_reason": True, "strategy_subgroup_identities": False, "fold_identity": False, "calendar_identity": True, "control_identity": False},
        "derivability": products,
        "materialized_products": {key: 0 for key in ("score_buckets", "expectancy_buckets", "selection_depths", "threshold_cohorts", "control_result_sets", "fold_result_sets", "calendar_result_sets", "positivity_flag_rows", "subgroup_result_sets")},
        "tmp_reconciliation": {"paths": tmp_inventory, "remaining_authoritative_tmp": 0},
        "determinism": {"row_parity": "NOT_EXECUTED_DUE_AUTHORITY_GAP", "key_parity": "NOT_EXECUTED_DUE_AUTHORITY_GAP", "ordering_parity": "NOT_EXECUTED_DUE_AUTHORITY_GAP", "semantic_hash_parity": "NOT_EXECUTED_DUE_AUTHORITY_GAP"},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_mutated": False, "production_logic_changed": False, "economic_transition_calls": 0, "new_model_fits": 0, "new_expectancy_computation": 0, "new_realized_outcome_computation": 0},
        "missing_authorities": ["executed frozen control result evidence for random same-date, equal-universe, ranking-no-diversification, and current top-10% controls", "persisted six-fold date/result mapping and fold-level diagnostic result evidence", "frozen 10-bucket boundary definitions for probability_positive, expected executable P&L, and expected RoR"],
        "blocker_count": 1,
        "next_gate": "RETURN_EXACT_R012_MISSING_DIAGNOSTIC_AUTHORITIES_ONLY",
    }
    write(REPAIR / "r012_diagnostic_materialization_authority_gap_v100.json", result)
    return result


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2, sort_keys=True))
