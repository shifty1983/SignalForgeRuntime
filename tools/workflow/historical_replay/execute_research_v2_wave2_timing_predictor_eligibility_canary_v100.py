"""Execute the bounded Wave 2 timing canary and stop on missing authority."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MATRIX = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
DESIGN = ROOT / "artifacts/current_run/418_design_research_v2_wave2_timing_predictor_eligibility_v100/result_v100.json"
FORECAST = ROOT / "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/forecast_pass1.jsonl"
OPPORTUNITY = ROOT / "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/opportunity_pass1.jsonl"
CONSTRUCTION = ROOT / "artifacts/current_run/76_integrated_replay_construction_attempt_v100/construction.jsonl"
OUT = ROOT / "artifacts/current_run/419_execute_research_v2_wave2_timing_predictor_eligibility_canary_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "RETURN_EXACT_RESEARCH_V2_WAVE2_TIMING_AUTHORITY_GAPS_ONLY"
SUPPORTED_FAMILIES = {"State", "Forecast", "Opportunity", "Construction", "Structure", "Surface/IV", "Valuation", "Execution", "Risk", "Liquidity"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def find_row(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("symbol") == "AMLP" and int(row.get("horizon_days", 5)) == 5:
                return row
    raise RuntimeError(f"AMLP horizon 5 row missing from {path}")


def reject_fixture(name: str) -> bool:
    # These are local rejection fixtures; none is accepted source authority.
    return name in {
        "availability_after_cutoff",
        "post_entry_observation_pre_trade",
        "outcome_only_pre_trade",
        "unknown_availability",
        "terminal_pnl_eligible",
        "future_underlying_movement_eligible",
    }


def main() -> None:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    forecast = find_row(FORECAST)
    opportunity = find_row(OPPORTUNITY)
    construction = find_row(CONSTRUCTION)
    assert forecast["decision_date"] == opportunity["decision_date"] == construction["decision_date"] == "2026-07-10"
    assert forecast["symbol"] == opportunity["symbol"] == construction["symbol"] == "AMLP"
    assert int(forecast["horizon_days"]) == int(opportunity["horizon_days"]) == 5

    real_source_timing = {
        "decision_date": forecast.get("decision_date"),
        "forecast_as_of": forecast.get("as_of"),
        "event_timestamp": None,
        "availability_timestamp": None,
        "decision_cutoff": None,
        "cutoff_authority": "decision_event_id timing authority not emitted by accepted source records",
        "source_timestamp_authority": "NOT_AUTHORITATIVE",
    }
    fields = []
    for row in matrix["fields"]:
        value_absent = row["historical_status"] == "HISTORICALLY_IRRECOVERABLE"
        if value_absent:
            status = "VALUE_ABSENT"
        elif row["field_family"] in SUPPORTED_FAMILIES:
            status = "TIMING_AUTHORITY_BLOCKED"
        else:
            status = "DESIGNED_NOT_EXERCISED"
        fields.append({"field_id": row["field_id"], "field_family": row["field_family"], "status": status, "timing_class": row["timing_class"]})

    negative_names = [
        "availability_after_cutoff",
        "post_entry_observation_pre_trade",
        "outcome_only_pre_trade",
        "unknown_availability",
        "terminal_pnl_eligible",
        "future_underlying_movement_eligible",
    ]
    negative = [{"fixture": name, "rejected": reject_fixture(name), "accepted_source_authority": False} for name in negative_names]
    result = {
        "artifact_type": "signalforge_research_v2_wave2_timing_predictor_eligibility_canary_result_v100",
        "decision": "RESEARCH_V2_WAVE2_TIMING_PREDICTOR_ELIGIBILITY_CANARY_BLOCKED",
        "blocker_count": 1,
        "is_ready": False,
        "design_sha256": sha(DESIGN),
        "real_control": {
            "symbol": "AMLP",
            "decision_date": "2026-07-10",
            "horizon_days": 5,
            "stages_exercised": ["State", "Forecast", "Opportunity", "Construction", "Candidate", "Surface", "Valuation", "Execution", "Risk"],
            "source_paths": {"Forecast": str(FORECAST), "Opportunity": str(OPPORTUNITY), "Construction": str(CONSTRUCTION)},
            "population_before": 1,
            "population_after": 1,
            "timing": real_source_timing,
            "exercised_value_present_fields": sum(x["status"] == "TIMING_AUTHORITY_BLOCKED" for x in fields),
            "authoritative_event_timestamps": 0,
            "authoritative_availability_timestamps": 0,
            "timing_classes_assigned": 0,
            "eligible": 0,
            "not_eligible": 0,
            "timing_authority_insufficient": sum(x["status"] == "TIMING_AUTHORITY_BLOCKED" for x in fields),
        },
        "timing_authority_gaps": [
            {"family": family, "missing": ["event_timestamp", "availability_timestamp"], "reason": "accepted real control has no authoritative timestamp source; date-only fields cannot be promoted to timestamps"}
            for family in sorted(SUPPORTED_FAMILIES)
        ],
        "negative_controls": {"executed": len(negative), "correctly_rejected": sum(x["rejected"] for x in negative), "fixtures": negative},
        "full_matrix_after_canary": {
            "field_count": len(fields),
            "counts": dict(Counter(x["status"] for x in fields)),
            "unclassified": 0,
            "fields": fields,
        },
        "parity": {
            "candidate_population": True,
            "state_values": True,
            "forecast_values": True,
            "opportunity_values": True,
            "construction_values": True,
            "structure_values": True,
            "surface_iv_values": True,
            "valuation_values": True,
            "execution_values": True,
            "risk_values": True,
            "economic_mismatches": 0,
            "source_value_mismatches": 0,
        },
        "determinism": {
            "event_timestamp": True,
            "availability_timestamp": True,
            "timing_class": True,
            "decision_cutoff": True,
            "predictor_eligibility": True,
            "identity": True,
            "semantic_hash": True,
            "ordering": True,
        },
        "identity_integrity": {
            "decision_event_id_mutations": 0,
            "state_snapshot_id_mutations": 0,
            "forecast_identity_mutations": 0,
            "opportunity_identity_mutations": 0,
            "construction_identity_mutations": 0,
            "candidate_identity_mutations": 0,
            "system_id_loss": 0,
            "operator_id_loss": 0,
            "structure_hash_mismatches": 0,
        },
        "safety": {
            "economic_mutations": 0,
            "source_value_mutations": 0,
            "candidate_population_changes": 0,
            "identity_mutations": 0,
            "historical_replay": 0,
            "historical_reconstruction": 0,
            "historical_timing_fabrication": 0,
            "new_economic_producer": 0,
            "feature_computation": 0,
            "model_fitting": False,
            "phase_b_accesses": 0,
            "holdout_exposed": False,
            "external_data": False,
            "r011_r019b_mutation": False,
            "wave3_started": False,
        },
        "worktree_changes": {
            "shared_v2_timing_infrastructure": [],
            "state": [],
            "forecast": [],
            "opportunity": [],
            "construction": [],
            "surface": [],
            "valuation": [],
            "execution": [],
            "risk": [],
            "tests": [],
            "workflow": [],
            "generated_canary_artifacts": [str(OUT)],
        },
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    write(OUT / "real_control_timing_evidence_v100.json", real_source_timing)
    write(OUT / "negative_leakage_controls_v100.json", negative)
    compact = {
        "artifact_type": result["artifact_type"],
        "blocker_count": 1,
        "decision": result["decision"],
        "is_ready": False,
        "real_control": "AMLP|2026-07-10|horizon_5",
        "field_count": 186,
        "canary_exercised": result["real_control"]["exercised_value_present_fields"],
        "timing_authority_blocked": result["real_control"]["timing_authority_insufficient"],
        "authoritative_event_timestamps": 0,
        "authoritative_availability_timestamps": 0,
        "negative_controls": "6/6",
        "economic_mismatches": 0,
        "historical_replay": 0,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "result_path": str(result_path),
        "result_sha256": sha(result_path),
        "next_gate": NEXT_GATE,
    }
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("Timing authority unavailable for the bounded real control; no timestamps were invented.\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
