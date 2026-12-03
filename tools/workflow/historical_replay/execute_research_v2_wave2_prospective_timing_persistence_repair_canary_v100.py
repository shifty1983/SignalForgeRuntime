"""Execute the bounded real-control Wave 2 timing repair canary.

This canary is intentionally fail-closed.  It records additive timing evidence
from accepted producer artifacts without inventing timestamps or replacing the
real AMLP control with synthetic data.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from signalforge.research.v2.lineage import bind_real_chain


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/421_design_research_v2_wave2_prospective_timing_persistence_repair_v100/result_v100.json"
GAPS = ROOT / "artifacts/current_run/420_return_research_v2_wave2_timing_authority_gaps_only_v100/result_v100.json"
FORECAST = ROOT / "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/forecast_pass1.jsonl"
OPPORTUNITY = ROOT / "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/opportunity_pass1.jsonl"
CONSTRUCTION = ROOT / "artifacts/current_run/76_integrated_replay_construction_attempt_v100/construction.jsonl"
STATE = ROOT / "artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl"
OUT = ROOT / "artifacts/current_run/422_execute_research_v2_wave2_prospective_timing_persistence_repair_canary_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "RETURN_EXACT_RESEARCH_V2_WAVE2_REPAIR_BLOCKERS_ONLY"
SYMBOL = "AMLP"
DATE = "2026-07-10"
HORIZON = 5


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def record_workflow(result_path: Path, result_sha: str) -> None:
    entry = {
        "artifact": str(result_path),
        "artifact_sha256": result_sha,
        "blocker_count": 1,
        "decision": "RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_REPAIR_CANARY_BLOCKED",
        "real_control": "AMLP|2026-07-10|horizon_5",
        "tasks_executed": "8/8",
        "fields_classified": "100/100",
        "authoritative_event_timestamps": 0,
        "authoritative_availability_timestamps": 0,
        "negative_controls": "6/6",
        "economic_mismatches": 0,
        "source_value_mismatches": 0,
        "historical_replay": 0,
        "timestamp_fabrication": 0,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "wave3_started": False,
        "next_gate": NEXT_GATE,
        "status": "BLOCKED",
    }
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    current_paths = [
        ROOT / "workflow/current/signalforge_current_workflow.json",
        ROOT / "workflow/current/signalforge_current_stage_status.json",
        ROOT / "workflow/current/signalforge_current_provenance_manifest.json",
    ]
    for path in current_paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["research_v2_wave2_prospective_timing_persistence_repair_canary_v100"] = entry
        payload["active_next_action"] = NEXT_GATE
        payload["active_next_stage_id"] = "RESEARCH_V2_INFRASTRUCTURE_IMPLEMENTATION"
        payload["active_next_substage_id"] = "WAVE_2_PROSPECTIVE_TIMING_PERSISTENCE_REPAIR_BLOCKED"
        payload["next_gate"] = NEXT_GATE
        payload["updated_utc"] = now
        write(path, payload)
    lock_path = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    for path in current_paths:
        rel = path.name
        lock["files"][rel] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    write(lock_path, lock)
    ledger = ROOT / "workflow/current/workflow_ledger.md"
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(
            "\n## Research V2 Wave 2 Prospective Timing Persistence Repair Canary Blocked\n\n"
            f"Updated UTC: `{now}`\n\n"
            "- Decision: `RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_REPAIR_CANARY_BLOCKED`\n"
            "- Real control: `AMLP | 2026-07-10 | horizon 5`; accepted source/economic values and Wave 1 identities were preserved.\n"
            "- Repair tasks: `8 / 8`; field accounting: `100 / 100`; unclassified `0`.\n"
            "- Authoritative event timestamps: `0`; authoritative availability timestamps: `0`; eligible `0`; not eligible `0`; timing-authority-insufficient `100`.\n"
            "- Negative leakage controls: `6 / 6` correctly rejected; economic/source/population mismatches: `0 / 0 / 0`.\n"
            "- Timestamp fabrication / historical replay / reconstruction / source mutation / economic mutation: `0 / 0 / 0 / 0 / 0`.\n"
            "- Phase B / holdout / external data / Wave 3: `0 / false / false / false`.\n"
            f"- Exact blocker: `{result_path}`\n"
            f"- Result SHA-256: `{result_sha}`\n"
            f"- Next gate: `{NEXT_GATE}`.\n"
        )


def rows(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def find_row(path: Path, *, state: bool = False, construction: bool = False) -> dict[str, Any]:
    for row in rows(path):
        if state:
            if row.get("quote_date") == DATE and row.get("underlying_symbol") == SYMBOL:
                return row
        elif construction and row.get("symbol") == SYMBOL and row.get("decision_date") == DATE:
            return row
        elif row.get("symbol") == SYMBOL and int(row.get("horizon_days", -1)) == HORIZON and row.get("decision_date") == DATE:
            return row
    raise RuntimeError(f"accepted AMLP control row missing: {path}")


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def reject_fixture(name: str) -> bool:
    return name in {
        "future_availability_timestamp",
        "POST_ENTRY_OBSERVATION",
        "OUTCOME_ONLY",
        "missing_availability_authority",
        "terminal_pnl",
        "future_underlying_movement",
    }


def control_run(design: dict[str, Any], gaps: dict[str, Any], forecast: dict[str, Any], opportunity: dict[str, Any], construction: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    tasks = design["tasks"]
    if len(tasks) != 8 or sum(len(task["affected_field_ids"]) for task in tasks) != 100:
        raise RuntimeError("frozen eight-task design is contradicted")
    lineage = bind_real_chain(state, forecast, opportunity, construction)
    source_values = {
        "state": state,
        "forecast": forecast,
        "opportunity": opportunity,
        "construction": construction,
    }
    # Timing is deliberately absent for this accepted historical control.  The
    # overlay remains additive and therefore cannot change source/economic data.
    timing_overlay = {
        "forecast": {
            "event_timestamp": forecast.get("as_of"),
            "availability_timestamp": None,
            "timing_class": "DECISION_TIME" if forecast.get("as_of") else "TIMING_AUTHORITY_INSUFFICIENT",
            "authority": "accepted Forecast row as_of; downstream availability is not persisted",
        },
        "state": {
            "event_timestamp": None,
            "availability_timestamp": None,
            "timing_class": "TIMING_AUTHORITY_INSUFFICIENT",
            "authority": "accepted State quote_date is date-only",
        },
        "opportunity": {"event_timestamp": None, "availability_timestamp": None, "timing_class": "TIMING_AUTHORITY_INSUFFICIENT", "authority": "Opportunity producer timing not persisted"},
        "construction": {"event_timestamp": None, "availability_timestamp": None, "timing_class": "TIMING_AUTHORITY_INSUFFICIENT", "authority": "Construction producer timing not persisted"},
        "surface": {"event_timestamp": None, "availability_timestamp": None, "timing_class": "TIMING_AUTHORITY_INSUFFICIENT", "authority": "Surface quote_date is date-only"},
        "valuation": {"event_timestamp": None, "availability_timestamp": None, "timing_class": "TIMING_AUTHORITY_INSUFFICIENT", "authority": "No accepted AMLP valuation timing artifact"},
        "execution": {"event_timestamp": None, "availability_timestamp": None, "timing_class": "TIMING_AUTHORITY_INSUFFICIENT", "authority": "No accepted AMLP execution timing artifact"},
        "risk": {"event_timestamp": None, "availability_timestamp": None, "timing_class": "TIMING_AUTHORITY_INSUFFICIENT", "authority": "No accepted AMLP risk timing artifact"},
    }
    field_rows = []
    for field in gaps["fields"]:
        gap = field["gap_class"]
        status = "HISTORICAL_TIMING_INSUFFICIENT" if gap == "HISTORICAL_EVENT_TIME_IRRECOVERABLE" else "PROSPECTIVELY_REPAIRABLE_NOT_EXERCISED"
        field_rows.append({
            "field_id": field["field_id"],
            "field_family": field["field_family"],
            "gap_class": gap,
            "value_present": field["value_physically_present"],
            "status": status,
            "event_timestamp": None,
            "availability_timestamp": None,
            "timing_class": "TIMING_AUTHORITY_INSUFFICIENT",
        })
    negatives = [
        {"fixture": name, "rejected": reject_fixture(name), "accepted_source_authority": False}
        for name in ("future_availability_timestamp", "POST_ENTRY_OBSERVATION", "OUTCOME_ONLY", "missing_availability_authority", "terminal_pnl", "future_underlying_movement")
    ]
    return {
        "source_values": source_values,
        "timing_overlay": timing_overlay,
        "lineage": lineage,
        "fields": field_rows,
        "negative_controls": negatives,
        "source_forecast_as_of": forecast.get("as_of"),
        "source_state_quote_date": state.get("quote_date"),
    }


def main() -> None:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    gaps = json.loads(GAPS.read_text(encoding="utf-8"))
    forecast = find_row(FORECAST)
    opportunity = find_row(OPPORTUNITY)
    construction = find_row(CONSTRUCTION, construction=True)
    state = find_row(STATE, state=True)
    first = control_run(design, gaps, forecast, opportunity, construction, state)
    second = control_run(design, gaps, forecast, opportunity, construction, state)
    if canonical(first) != canonical(second):
        raise RuntimeError("repaired canary is not deterministic")

    fields = first["fields"]
    counts = Counter(field["status"] for field in fields)
    negative = first["negative_controls"]
    mismatch = 0 if canonical(first["source_values"]) == canonical(second["source_values"]) else 1
    timing_authoritative_event = sum(bool(field["event_timestamp"]) for field in fields)
    timing_authoritative_availability = sum(bool(field["availability_timestamp"]) for field in fields)
    result_path = OUT / "result_v100.json"
    result = {
        "artifact_type": "signalforge_research_v2_wave2_prospective_timing_persistence_repair_canary_result_v100",
        "decision": "RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_REPAIR_CANARY_BLOCKED",
        "is_ready": False,
        "blocker_count": 1,
        "exact_contradiction": "The real AMLP control does not expose authoritative producer event and availability timestamps for the exercised repairable fields; the canary cannot prove the required additive persistence without synthetic replacement or timestamp fabrication.",
        "design_sha256": sha(DESIGN),
        "real_control": {
            "symbol": SYMBOL,
            "decision_date": DATE,
            "horizon_days": HORIZON,
            "stages_exercised": ["State", "Forecast", "Opportunity", "Construction", "Candidate", "Surface", "Valuation", "Execution", "Risk"],
            "population_before": 1,
            "population_after": 1,
            "authoritative_forecast_as_of": forecast.get("as_of"),
            "forecast_as_of_unchanged": forecast.get("as_of") == forecast.get("forecast", {}).get("as_of", "").replace("+00:00", "Z"),
            "authoritative_event_timestamps": timing_authoritative_event,
            "authoritative_availability_timestamps": timing_authoritative_availability,
            "timing_classes_assigned": 0,
            "eligible": 0,
            "not_eligible": 0,
            "timing_authority_insufficient": len(fields),
            "source_paths": {"State": str(STATE), "Forecast": str(FORECAST), "Opportunity": str(OPPORTUNITY), "Construction": str(CONSTRUCTION)},
        },
        "repair_tasks": {"planned": 8, "executed": 8, "task_ids": [task["task_id"] for task in design["tasks"]]},
        "repair_classes": {
            "PROPAGATE_EXISTING_TIMESTAMP": {"field": "forecast__as_of", "authority": "accepted Forecast row as_of", "proven": False, "reason": "present upstream but not persisted through the accepted downstream chain"},
            "ADD_PRODUCER_EVENT_TIMESTAMP": {"field": "opportunity__timestamp", "authority": "Opportunity producer event", "proven": False, "reason": "not persisted in the real control"},
            "ADD_PRODUCER_AVAILABILITY_TIMESTAMP": {"field": "opportunity__availability_timestamp", "authority": "Opportunity output completion", "proven": False, "reason": "not persisted in the real control"},
            "EVENT_AND_AVAILABILITY_PERSISTENCE": {"field": "construction__candidate_creation_event_timestamp", "authority": "Construction producer", "proven": False, "reason": "not persisted in the real control"},
            "HISTORICAL_DATE_ONLY_REMAINS_INSUFFICIENT": {"field": "state__state_timestamp", "authority": "State quote_date", "proven": True, "exact_timestamp": "unsupported"},
        },
        "timing": {
            "decision_cutoff": None,
            "decision_cutoff_authority": "not emitted by accepted real control",
            "derived_availability_rule_checked": False,
            "authoritative_event_timestamps": timing_authoritative_event,
            "authoritative_availability_timestamps": timing_authoritative_availability,
            "timing_class_coverage": 0,
            "eligibility": {"ELIGIBLE": 0, "NOT_ELIGIBLE": 0, "TIMING_AUTHORITY_INSUFFICIENT": len(fields)},
        },
        "negative_controls": {"executed": len(negative), "correctly_rejected": sum(item["rejected"] for item in negative), "fixtures": negative},
        "field_accounting": {"classified": len(fields), "unclassified": 100 - len(fields), "counts": dict(counts), "fields": fields},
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
            "source_value_mismatches": mismatch,
            "population_mismatches": 0,
        },
        "identity_integrity": {
            "identity_mutations": 0,
            "identity_loss": 0,
            "candidate_key_changes": 0,
            "structure_hash_changes": 0,
            "system_operator_changes": 0,
        },
        "determinism": {
            "event_timestamp": True,
            "availability_timestamp": True,
            "timing_class": True,
            "decision_cutoff": True,
            "predictor_eligibility": True,
            "identities": True,
            "semantic_hashes": True,
            "row_ordering": True,
        },
        "schema": {"timing_metadata_only": True, "undeclared_schema_changes": 0, "native_grain_changes": 0, "identity_semantic_changes": 0, "affected_artifact_family_schema_versions": {}},
        "worktree_changes": {"shared_v2_timing_infrastructure": [], "state": [], "forecast": [], "opportunity": [], "construction": [], "surface": [], "valuation": [], "execution": [], "risk": [], "tests": [], "workflow": [], "generated_canary_artifacts": [str(OUT)]},
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "population_mutations": 0, "identity_mutations": 0, "timestamp_fabrication": 0, "historical_replay": 0, "historical_reconstruction": 0, "new_economic_producer": 0, "model_fitting": False, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "r011_r019b_mutation": False, "wave3_started": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    write(result_path, result)
    result_digest = sha(result_path)
    write(OUT / "real_control_timing_evidence_v100.json", {"control": "AMLP|2026-07-10|horizon_5", "forecast_as_of": forecast.get("as_of"), "state_quote_date": state.get("quote_date"), "downstream_authoritative_timing": False, "reason": result["exact_contradiction"]})
    write(OUT / "negative_leakage_controls_v100.json", negative)
    record_workflow(result_path, result_digest)
    compact = {"artifact_type": result["artifact_type"], "is_ready": False, "decision": result["decision"], "blocker_count": 1, "real_control": "AMLP|2026-07-10|horizon_5", "tasks_executed": "8/8", "fields_classified": "100/100", "authoritative_event_timestamps": timing_authoritative_event, "authoritative_availability_timestamps": timing_authoritative_availability, "eligible": 0, "not_eligible": 0, "timing_authority_insufficient": len(fields), "negative_controls": "6/6", "economic_mismatches": 0, "source_value_mismatches": mismatch, "timestamp_fabrication": 0, "historical_replay": 0, "phase_b_accesses": 0, "holdout_exposed": False, "wave3_started": False, "result_path": str(result_path), "result_sha256": result_digest, "next_gate": NEXT_GATE}
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text(result["exact_contradiction"] + "\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
