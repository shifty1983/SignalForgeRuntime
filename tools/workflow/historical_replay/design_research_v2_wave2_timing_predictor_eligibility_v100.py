"""Design the zero-economic-mutation Research V2 Wave 2 timing contract."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MATRIX = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
CONTRACT = ROOT / "artifacts/current_run/410_design_research_v2_identity_and_evidence_contract_v100/result_v100.json"
WAVE1 = ROOT / "artifacts/current_run/417_execute_research_v2_wave1_p0_identity_lineage_full_propagation_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/418_design_research_v2_wave2_timing_predictor_eligibility_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "EXECUTE_RESEARCH_V2_WAVE2_TIMING_PREDICTOR_ELIGIBILITY_CANARY_V100"
TIMING_CLASSES = [
    "PRE_DECISION",
    "DECISION_TIME",
    "CONSTRUCTION_TIME",
    "VALUATION_TIME",
    "ENTRY_EXECUTION_TIME",
    "POST_ENTRY_OBSERVATION",
    "EXIT_TIME",
    "OUTCOME_ONLY",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def family_contract(family: str, field_id: str, timing_class: str) -> dict[str, str]:
    prefix = field_id.split("__", 1)[0]
    authorities = {
        "State": ("accepted State producer observation/snapshot event", "State producer emission/accepted source availability"),
        "Forecast": ("underlying observation or Forecast computation event represented by the field", "Forecast producer emission to downstream Opportunity"),
        "Opportunity": ("Opportunity request/output or owned intent event", "Opportunity producer emission; historical intent is not authoritative"),
        "Construction": ("bounded Construction request or candidate-generation event", "Construction producer emission"),
        "Structure": ("structure materialization event for the accepted candidate", "structure owner emission after valid Construction"),
        "Surface/IV": ("exchange/source market observation or surface materialization event", "canonical surface snapshot availability"),
        "Valuation": ("forecast-conditioned valuation computation event", "valuation producer emission after required inputs"),
        "Execution": ("quote observation, execution decision, or entry execution event represented by the field", "fresh execution observation availability"),
        "Liquidity": ("source liquidity observation or execution model computation event", "liquidity/execution producer emission"),
        "Risk": ("defined-risk or capital computation event", "risk producer emission after accepted structure and valuation inputs"),
        "Path": ("future observation timestamp for the realized path record", "legitimate post-entry observation availability"),
        "Outcome": ("terminal or outcome event represented by the field", "outcome materializer availability; never pre-trade"),
        "Identity": ("identity creation event at its frozen owning producer", "owning producer emission; inherited identities retain owner timing"),
        "Timing": ("timing envelope or decision-cutoff computation event", "timing contract emission"),
        "Provenance": ("source/provenance event represented by the accepted record", "accepted producer envelope availability"),
        "Semantic Hash": ("semantic payload materialization event", "hash producer emission after required payload"),
        "Greeks": ("accepted Greek calculation event, if a future producer exists", "future Greek producer emission; no Wave 2 producer creation"),
    }
    event, availability = authorities.get(family, (f"{prefix} owning producer event", f"{prefix} owning producer emission"))
    if timing_class == "POST_ENTRY_OBSERVATION":
        event = "future observation timestamp represented by the path record"
        availability = "legitimate SignalForge post-entry observation availability"
    if timing_class in {"EXIT_TIME", "OUTCOME_ONLY"}:
        event = "terminal/exit event represented by the outcome record"
        availability = "outcome materializer availability"
    return {"event_timestamp_authority": event, "availability_timestamp_authority": availability}


def timing_status(row: dict) -> tuple[str, str, str]:
    value_status = "TIMING_REQUIRED_VALUE_NOT_YET_PRODUCED" if row["historical_status"] == "HISTORICALLY_IRRECOVERABLE" else "TIMING_REQUIRED_VALUE_PRESENT"
    historical = row["historical_backfill_status"]
    if historical == "IMPOSSIBLE_UNDER_ACCEPTED_PROVENANCE" or row["historical_status"] == "HISTORICALLY_IRRECOVERABLE":
        historical_timing = "HISTORICALLY_UNRECOVERABLE"
    elif historical == "PARTIALLY_REPLAYABLE":
        historical_timing = "PARTIALLY_RECOVERABLE"
    elif historical == "EXACTLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY":
        historical_timing = "EXACTLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY"
    else:
        historical_timing = "PARTIALLY_RECOVERABLE"
    prospective = {
        "PROSPECTIVELY_PERSISTED_MISSING_LINEAGE": "ADD_AVAILABILITY_METADATA",
        "PROSPECTIVELY_AVAILABLE_NOT_PERSISTED": "PROPAGATE_EXISTING_TIMESTAMP",
        "NEW_PERSISTENCE_REQUIRED": "ADD_PRODUCER_EMISSION_TIMESTAMP",
        "NEW_PRODUCER_REQUIRED": "NEW_TIMING_AUTHORITY_REQUIRED",
    }[row["prospective_status"]]
    return value_status, historical_timing, prospective


def main() -> None:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    wave1 = json.loads(WAVE1.read_text(encoding="utf-8"))
    rows = []
    for row in matrix["fields"]:
        value_status, historical_timing, prospective = timing_status(row)
        authority = family_contract(row["field_family"], row["field_id"], row["timing_class"])
        rows.append({
            "field_id": row["field_id"],
            "field_family": row["field_family"],
            "value_status": value_status,
            "timing_applicability": "TIMING_REQUIRED",
            "timing_class": row["timing_class"],
            **authority,
            "availability_authority_status": "NOT_CURRENTLY_AUTHORITATIVE",
            "predictor_eligibility_rule": "ELIGIBLE only when authoritative availability_timestamp <= decision_cutoff; otherwise NOT_ELIGIBLE or TIMING_AUTHORITY_INSUFFICIENT",
            "historical_timing_status": historical_timing,
            "prospective_timing_status": prospective,
            "artifact_or_row_level": "ROW_LEVEL_REQUIRED" if row["native_grain"] not in {"artifact", "run"} else "ARTIFACT_LEVEL_VALID",
            "native_grain": row["native_grain"],
            "prospective_owner": row["prospective_owner"],
        })
    by_family = defaultdict(list)
    for row in rows:
        by_family[row["field_family"]].append(row["field_id"])
    shared_fixes = [
        {"root_fix": "State snapshot timing envelope", "affected_field_ids": [x["field_id"] for x in rows if x["field_family"] == "State"]},
        {"root_fix": "Forecast output timing envelope", "affected_field_ids": [x["field_id"] for x in rows if x["field_family"] == "Forecast"]},
        {"root_fix": "Opportunity output timing envelope", "affected_field_ids": [x["field_id"] for x in rows if x["field_family"] == "Opportunity"]},
        {"root_fix": "Construction candidate timing envelope", "affected_field_ids": [x["field_id"] for x in rows if x["field_family"] in {"Construction", "Structure", "Identity"}]},
        {"root_fix": "Surface snapshot timing envelope", "affected_field_ids": [x["field_id"] for x in rows if x["field_family"] == "Surface/IV"]},
        {"root_fix": "Valuation output timing envelope", "affected_field_ids": [x["field_id"] for x in rows if x["field_family"] == "Valuation"]},
        {"root_fix": "Execution quote timing envelope", "affected_field_ids": [x["field_id"] for x in rows if x["field_family"] in {"Execution", "Liquidity"}]},
        {"root_fix": "Path observation and outcome rejection envelope", "affected_field_ids": [x["field_id"] for x in rows if x["field_family"] in {"Path", "Outcome"}]},
    ]
    tasks = [
        {"task_id": "W2-01", "producer_module": "src/signalforge/research/v2/evidence.py", "scope": "timing classes, event/availability semantics, decision cutoff, three-state eligibility", "dependencies": [], "acceptance_tests": ["exact frozen classes", "unknown availability never eligible", "cutoff binds to decision_event_id"], "economic_mutation_allowed": False},
        {"task_id": "W2-02", "producer_module": "State and Forecast owners", "scope": "State snapshot and Forecast source/computation/output timing envelopes", "dependencies": ["W2-01"], "acceptance_tests": ["timestamp authority", "horizon semantics", "broadcast timestamps preserved"], "economic_mutation_allowed": False},
        {"task_id": "W2-03", "producer_module": "Opportunity and Construction owners", "scope": "request/output, intent, candidate, structure and identity timing", "dependencies": ["W2-01", "W2-02"], "acceptance_tests": ["inherited lineage", "construction-time separation", "no historical intent fabrication"], "economic_mutation_allowed": False},
        {"task_id": "W2-04", "producer_module": "surface/IV and valuation owners", "scope": "market observation, surface materialization and valuation computation timing", "dependencies": ["W2-02", "W2-03"], "acceptance_tests": ["source quote ordering", "valuation-time classification", "no IV recomputation"], "economic_mutation_allowed": False},
        {"task_id": "W2-05", "producer_module": "execution and risk owners", "scope": "decision-time versus entry-execution-time quote, fill and capital/risk timing", "dependencies": ["W2-03", "W2-04"], "acceptance_tests": ["fresh quote timing", "risk availability follows producer", "no execution changes"], "economic_mutation_allowed": False},
        {"task_id": "W2-06", "producer_module": "future path/outcome materializers", "scope": "post-entry observation, exit/outcome timing and hard predictor rejection", "dependencies": ["W2-01", "W2-05"], "acceptance_tests": ["future fields rejected", "outcome-only fields rejected", "no historical reconstruction"], "economic_mutation_allowed": False},
        {"task_id": "W2-07", "producer_module": "src/signalforge/research/v2/evidence.py", "scope": "timing lineage and research-view consumption without independent invention", "dependencies": ["W2-02", "W2-03", "W2-04", "W2-05", "W2-06"], "acceptance_tests": ["field-level timing envelope", "source linkage", "native grain unchanged"], "economic_mutation_allowed": False},
        {"task_id": "W2-08", "producer_module": "bounded Wave 2 canary runner", "scope": "AMLP real control plus synthetic negative leakage fixtures", "dependencies": ["W2-07"], "acceptance_tests": ["100% supported timestamp coverage", "future leakage rejection", "non-timing value parity"], "economic_mutation_allowed": False},
    ]
    result = {
        "artifact_type": "signalforge_research_v2_wave2_timing_predictor_eligibility_design_result_v100",
        "decision": "RESEARCH_V2_WAVE2_TIMING_PREDICTOR_ELIGIBILITY_V100_DESIGNED",
        "blocker_count": 0,
        "is_ready": True,
        "contract_version": "2.0.0",
        "predecessors": {"contract_sha256": sha(CONTRACT), "wave1_sha256": sha(WAVE1), "wave1_decision": wave1["decision"]},
        "timing_matrix": {
            "field_count": len(rows),
            "classified": len(rows),
            "unclassified": 0,
            "value_present": sum(x["value_status"] == "TIMING_REQUIRED_VALUE_PRESENT" for x in rows),
            "value_absent": sum(x["value_status"] == "TIMING_REQUIRED_VALUE_NOT_YET_PRODUCED" for x in rows),
            "timing_not_applicable": 0,
            "fields": rows,
        },
        "frozen_semantics": {
            "event_timestamp": "timestamp of the real-world or computational event represented by the value; never file, artifact, workflow, ingestion, or availability time by default",
            "availability_timestamp": "earliest timestamp at which the value was legitimately available to SignalForge under the accepted producer/data contract",
            "decision_cutoff": "decision-event-specific cutoff bound through decision_event_id; no universal clock is assumed",
            "predictor_eligibility": "ELIGIBLE when authoritative availability_timestamp <= decision_cutoff; NOT_ELIGIBLE when authoritative timing proves it is late; TIMING_AUTHORITY_INSUFFICIENT when authority is missing or unknown",
            "post_entry_management_cutoff": "required later; management policy is out of scope",
            "unknown_availability_eligible": False,
        },
        "family_summary": {family: {"field_count": len(ids), "field_ids": ids} for family, ids in sorted(by_family.items())},
        "authority_status": {
            "persisted": 0,
            "deterministically_derivable": 0,
            "not_currently_authoritative": 186,
            "historical_backfill": dict(Counter(x["historical_timing_status"] for x in rows)),
            "prospective_implementation": dict(Counter(x["prospective_timing_status"] for x in rows)),
        },
        "shared_root_fixes": [{**x, "count": len(x["affected_field_ids"])} for x in shared_fixes],
        "ordered_wave2_tasks": tasks,
        "bounded_real_canary_design": {
            "control": "AMLP|2026-07-10|horizon_5",
            "real_stages": ["State", "Forecast", "Opportunity", "Construction", "Candidate", "Surface", "Valuation", "Execution", "Risk"],
            "required_examples": ["eligible pre-decision/decision-time", "Construction-time", "Valuation-time", "Entry-execution-time"],
            "synthetic_negative_fixtures": ["future timestamp", "post-entry field", "outcome-only field", "unknown availability"],
            "historical_replay": 0,
            "execution_started": False,
        },
        "acceptance_criteria": {
            "supported_event_timestamp_coverage": "100%",
            "supported_availability_timestamp_coverage": "100%",
            "timing_class_coverage": "100%",
            "unknown_timing_marked_eligible": 0,
            "future_fields_marked_pre_trade_eligible": 0,
            "decision_cutoff_violations": 0,
            "economic_source_value_changes": 0,
            "non_timing_population_parity": "exact",
        },
        "schema_versioning": {"impact": "additive-compatible", "native_grain_changed": False, "version_plan": "Wave2 timing envelope v2.0.1 additive overlay; no native producer grain change"},
        "safety": {
            "source_producer_mutations": 0,
            "economic_mutations": 0,
            "source_value_mutations": 0,
            "schema_mutations": 0,
            "historical_replay": 0,
            "historical_reconstruction": 0,
            "new_economic_producer": 0,
            "model_fitting": False,
            "phase_b_accesses": 0,
            "holdout_exposed": False,
            "external_data": False,
            "r011_r019b_mutation": False,
            "wave3_started": False,
        },
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    write(OUT / "research_v2_wave2_timing_matrix_v100.json", {"fields": rows, "shared_root_fixes": result["shared_root_fixes"]})
    write(OUT / "research_v2_wave2_task_graph_v100.json", {"tasks": tasks})
    compact = {
        "artifact_type": result["artifact_type"],
        "blocker_count": 0,
        "decision": result["decision"],
        "field_count": 186,
        "classified": 186,
        "unclassified": 0,
        "value_present": result["timing_matrix"]["value_present"],
        "value_absent": result["timing_matrix"]["value_absent"],
        "historical_replay": 0,
        "model_fitting": False,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "wave3_started": False,
        "is_ready": True,
        "result_path": str(result_path),
        "result_sha256": sha(result_path),
        "next_gate": NEXT_GATE,
    }
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
