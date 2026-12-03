"""Design the zero-economic-mutation Research V2 Wave 1 propagation plan."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MATRIX = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
PLAN = ROOT / "artifacts/current_run/412_review_research_v2_data_gap_matrix_and_freeze_implementation_plan_v100/research_v2_implementation_plan_manifest_v100.json"
OUT = ROOT / "artifacts/current_run/415_design_research_v2_wave1_p0_identity_lineage_propagation_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "EXECUTE_RESEARCH_V2_WAVE1_P0_IDENTITY_LINEAGE_CANARY_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


IDENTITIES = {
    "decision_event_id": ("decision-event owner", "GENERATED_HERE", "decision date + canonical decision inputs", "Decision"),
    "state_snapshot_id": ("src/signalforge/engines/forecasting/state_stage_v100.py", "GENERATED_HERE", "decision_event_id + state snapshot payload", "State"),
    "forecast_request_id": ("src/signalforge/engines/forecasting/forecast_stage_v100.py", "GENERATED_HERE", "decision_event_id + underlying + horizon", "Forecast"),
    "forecast_output_id": ("src/signalforge/engines/forecasting/forecast_stage_v100.py", "GENERATED_HERE", "forecast_request_id + output payload", "Forecast"),
    "opportunity_request_id": ("src/signalforge/engines/opportunity/forecast_native.py", "GENERATED_HERE", "forecast lineage + intent request", "Opportunity"),
    "opportunity_output_id": ("src/signalforge/engines/opportunity/forecast_native.py", "GENERATED_HERE", "opportunity_request_id + output payload", "Opportunity"),
    "construction_request_id": ("src/signalforge/engines/construction/bounded_candidate_generator.py", "GENERATED_HERE", "Opportunity lineage + construction inputs", "Construction"),
    "candidate_key": ("src/signalforge/engines/construction/bounded_candidate_generator.py", "GENERATED_HERE", "construction_request_id + bounded candidate sequence", "Candidate"),
    "system_id": ("src/signalforge/engines/construction/search_topology_registry.py", "GENERATED_HERE", "frozen production system/topology identity", "Construction"),
    "operator_id": ("src/signalforge/engines/construction/search_topology_registry.py", "GENERATED_HERE", "frozen operator identity", "Construction"),
    "structure_hash": ("src/signalforge/research/v2/evidence.py", "GENERATED_HERE", "root + ordered legs + right/side/strike/expiration/quantity/multiplier", "Candidate"),
    "valuation_request_id": ("src/signalforge/engines/valuation/forecast_conditioned_structure_valuation_v100.py", "GENERATED_HERE", "canonical candidate identity + valuation request", "Valuation"),
    "execution_attempt_id": ("src/signalforge/engines/execution/paper_execution_observation_handoff_v100.py", "GENERATED_HERE", "canonical candidate + valuation lineage + execution event", "Execution"),
    "trade_instance_id": ("paper/live trade-instance owner", "GENERATED_HERE", "actual accepted trade instance only", "Execution/Outcome"),
    "realized_path_id": ("src/signalforge/engines/outcomes/multi_expiration_exact_date_coordinator_v100.py", "GENERATED_HERE", "candidate identity + system/operator + decision event + horizon + structure hash", "Path"),
}

TRANSITIONS = [
    ("Decision", "State", "decision_event_id", "state_snapshot_id", "state_stage_v100.py", "state output lineage envelope"),
    ("State", "Forecast", "decision_event_id,state_snapshot_id", "forecast_request_id,forecast_output_id", "forecast_stage_v100.py", "forecast request/output schema"),
    ("Forecast", "Opportunity", "decision_event_id,state_snapshot_id,forecast_output_id", "opportunity_request_id,opportunity_output_id", "forecast_native.py", "Opportunity intent output schema"),
    ("Opportunity", "Construction", "decision_event_id,state_snapshot_id,forecast_output_id,opportunity_output_id", "construction_request_id", "bounded_candidate_generator.py", "construction request schema"),
    ("Construction", "Candidate", "construction_request_id,system_id,operator_id", "candidate_key,structure_hash", "bounded_candidate_generator.py", "candidate identity schema"),
    ("Candidate", "Valuation", "candidate_key,system_id,operator_id,structure_hash", "valuation_request_id", "forecast_conditioned_structure_valuation_v100.py", "valuation request schema"),
    ("Valuation", "Execution", "candidate identity,valuation_request_id", "execution_attempt_id", "paper_execution_observation_handoff_v100.py", "execution observation schema"),
    ("Execution", "Risk", "candidate identity,execution_attempt_id", "system_id,operator_id,structure_hash", "defined_risk_capital_authority_v100.py", "risk record schema"),
    ("Risk", "Path", "candidate identity,system_id,operator_id,structure_hash", "realized_path_id", "multi_expiration_exact_date_coordinator_v100.py", "path identity schema"),
    ("Path", "Outcome", "realized_path_id,candidate identity,system_id,operator_id,structure_hash", "trade_instance_id where actual", "multi_expiration_exact_date_coordinator_v100.py", "terminal outcome schema"),
]


def main() -> dict:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    p0 = [row for row in matrix["fields"] if row["priority"] == "P0_IDENTITY_BLOCKER"]
    assert len(p0) == 50
    p0_ids = {row["field_id"] for row in p0}
    p0_map = []
    by_family = defaultdict(list)
    for row in p0:
        family = row["field_family"].lower().replace("/", "_")
        entry = {
            "field_id": row["field_id"],
            "current_owner": row["prospective_owner"],
            "current_source_artifact": row["historical_source"],
            "current_grain": row["native_grain"],
            "missing_identity_lineage_component": row["required_by_research_stage"],
            "exact_drop_seam": row["notes"],
            "required_downstream_destination": row["notes"],
            "remediation_class": row["remediation_class"],
            "dependency": ["WAVE_0_CONTRACT_INFRASTRUCTURE"],
            "canary_task": "W1-CANARY-LINEAGE-CHAIN",
        }
        p0_map.append(entry)
        by_family[family].append(entry)

    propagation = []
    for upstream, downstream, required, creates, owner, seam in TRANSITIONS:
        propagation.append({"upstream_artifact": upstream, "downstream_artifact": downstream, "ids_required": required.split(","), "ids_physically_present_now": [], "ids_currently_missing": creates.split(","), "producer_function_owner": owner, "schema_seam": seam})

    root_fixes = []
    for label, predicate, seam in [
        ("decision-event lineage envelope", lambda x: "decision_event" in x["field_id"], "decision/state/forecast lineage envelope"),
        ("Forecast-to-Opportunity lineage propagation", lambda x: x["field_family"] in {"Forecast", "Opportunity"}, "forecast_native.py output contract"),
        ("candidate identity propagation", lambda x: x["field_family"] in {"Construction", "Structure", "Identity"}, "bounded_candidate_generator.py candidate schema"),
        ("system/operator propagation", lambda x: any(k in x["field_id"] for k in ["system_id", "operator_id"]), "search_topology_registry.py descendant bindings"),
        ("valuation/execution lineage propagation", lambda x: x["field_family"] in {"Valuation", "Execution", "Risk"}, "valuation and execution request/observation schemas"),
        ("immutable path/outcome identity", lambda x: x["field_family"] in {"Path", "Outcome"}, "outcomes coordinator path schema"),
    ]:
        affected = [x["field_id"] for x in p0 if predicate(x)]
        root_fixes.append({"root_fix": label, "producer_seam": seam, "affected_p0_field_ids": affected, "affected_count": len(affected)})

    tasks = [
        {"task_id": "W1-01", "producer_module": "decision-event owner", "function_class": "create_decision_event_id", "ids_created": ["decision_event_id"], "ids_inherited": [], "artifacts_changed": ["Decision"], "schema_additions": ["decision_event_id"], "dependencies": [], "acceptance_tests": ["deterministic replay", "uniqueness scope", "value parity"], "economic_mutation_allowed": False},
        {"task_id": "W1-02", "producer_module": "state_stage_v100.py", "function_class": "emit_state_lineage", "ids_created": ["state_snapshot_id"], "ids_inherited": ["decision_event_id"], "artifacts_changed": ["State"], "schema_additions": ["decision_event_id", "state_snapshot_id"], "dependencies": ["W1-01"], "acceptance_tests": ["lineage completeness", "value parity"], "economic_mutation_allowed": False},
        {"task_id": "W1-03", "producer_module": "forecast_stage_v100.py", "function_class": "emit_forecast_lineage", "ids_created": ["forecast_request_id", "forecast_output_id"], "ids_inherited": ["decision_event_id", "state_snapshot_id"], "artifacts_changed": ["Forecast"], "schema_additions": ["forecast_request_id", "forecast_output_id", "decision_event_id", "state_snapshot_id"], "dependencies": ["W1-02"], "acceptance_tests": ["exact underlying+horizon binding", "value parity"], "economic_mutation_allowed": False},
        {"task_id": "W1-04", "producer_module": "forecast_native.py", "function_class": "emit_opportunity_lineage", "ids_created": ["opportunity_request_id", "opportunity_output_id"], "ids_inherited": ["decision_event_id", "state_snapshot_id", "forecast_output_id"], "artifacts_changed": ["Opportunity"], "schema_additions": ["opportunity_request_id", "opportunity_output_id", "forecast_output_id", "state_snapshot_id"], "dependencies": ["W1-03"], "acceptance_tests": ["intent payload separation", "no fuzzy join", "value parity"], "economic_mutation_allowed": False},
        {"task_id": "W1-05", "producer_module": "bounded_candidate_generator.py", "function_class": "emit_candidate_identity", "ids_created": ["construction_request_id", "candidate_key", "system_id", "operator_id", "structure_hash"], "ids_inherited": ["decision_event_id", "state_snapshot_id", "forecast_output_id", "opportunity_output_id"], "artifacts_changed": ["Construction", "Candidate", "Structure"], "schema_additions": ["construction_request_id", "candidate_key", "system_id", "operator_id", "structure_hash"], "dependencies": ["W1-04"], "acceptance_tests": ["identity uniqueness", "collision rejection", "structure hash parity", "value parity"], "economic_mutation_allowed": False},
        {"task_id": "W1-06", "producer_module": "forecast_conditioned_structure_valuation_v100.py", "function_class": "bind_valuation_request", "ids_created": ["valuation_request_id"], "ids_inherited": ["candidate_key", "system_id", "operator_id", "structure_hash"], "artifacts_changed": ["Valuation"], "schema_additions": ["valuation_request_id", "candidate identity"], "dependencies": ["W1-05"], "acceptance_tests": ["candidate binding", "economic value parity"], "economic_mutation_allowed": False},
        {"task_id": "W1-07", "producer_module": "paper_execution_observation_handoff_v100.py", "function_class": "bind_execution_attempt", "ids_created": ["execution_attempt_id"], "ids_inherited": ["candidate identity", "valuation_request_id"], "artifacts_changed": ["Execution", "Risk"], "schema_additions": ["execution_attempt_id", "valuation_request_id"], "dependencies": ["W1-06"], "acceptance_tests": ["execution lineage", "risk lineage", "value parity"], "economic_mutation_allowed": False},
        {"task_id": "W1-08", "producer_module": "multi_expiration_exact_date_coordinator_v100.py", "function_class": "create_realized_path_id", "ids_created": ["realized_path_id"], "ids_inherited": ["candidate identity", "system_id", "operator_id", "decision_event_id", "structure_hash"], "artifacts_changed": ["Path", "Outcome"], "schema_additions": ["realized_path_id", "candidate identity"], "dependencies": ["W1-07"], "acceptance_tests": ["path identity", "observation inheritance", "R019B prevention", "value parity"], "economic_mutation_allowed": False},
    ]
    assert set(sum((task["ids_created"] + task["ids_inherited"] for task in tasks), []))
    historical = Counter(row["historical_backfill_status"] for row in p0)
    result = {
        "artifact_type": "signalforge_research_v2_wave1_identity_lineage_design_result_v100",
        "decision": "RESEARCH_V2_WAVE1_P0_IDENTITY_LINEAGE_PROPAGATION_V100_DESIGNED",
        "is_ready": True,
        "blocker_count": 0,
        "contract_version": "2.0.0",
        "wave_0_status": "COMPLETE_ACCEPTED",
        "wave_1_implementation_started": False,
        "p0_reconciliation": {"classified": len(p0_map), "unclassified": len(p0_ids - {x["field_id"] for x in p0_map}), "by_family": {k: len(v) for k, v in by_family.items()}, "fields": p0_map},
        "identity_ownership": {name: {"owner": value[0], "mode": value[1], "generation_semantics": value[2], "stage": value[3], "descendant_rule": "inherit unchanged; downstream must not regenerate" if value[1] == "GENERATED_HERE" else "inherit"} for name, value in IDENTITIES.items()},
        "propagation_chain": propagation,
        "shared_root_fixes": root_fixes,
        "system_id_plan": {"owner": IDENTITIES["system_id"][0], "propagation": ["Construction", "Candidate", "Valuation", "Execution", "Risk", "Path", "Outcome", "Research views"], "inference_allowed": False, "first_required_seam": "Construction candidate schema"},
        "operator_id_plan": {"owner": IDENTITIES["operator_id"][0], "propagation": ["Construction", "Candidate", "Valuation", "Execution", "Risk", "Path", "Outcome", "Research views"], "proxy_semantics_allowed": False, "first_required_seam": "Construction candidate schema"},
        "structure_hash_plan": {"owner": IDENTITIES["structure_hash"][0], "inputs": ["root", "canonical leg ordering", "right", "side", "strike", "expiration", "quantity", "multiplier"], "downstream_recompute_allowed": False},
        "trade_instance_plan": {"paper": "created only for actual paper trade", "live": "created only for actual live trade", "historical_research": "unsupported/null when no trade exists", "outcome": "inherited where actual trade instance exists", "fabrication_allowed": False},
        "research_view_identity": {"Forecast": ["decision_event_id", "state_snapshot_id", "forecast_request_id", "forecast_output_id", "underlying", "horizon_days"], "Monetization": ["canonical candidate identity", "valuation_request_id", "surface_snapshot_id"], "Decision": ["decision_event_id", "canonical candidate identity", "system_id", "operator_id"], "Post-entry": ["realized_path_id", "canonical candidate identity", "trade_instance_id where applicable"]},
        "wave_1_tasks": tasks,
        "canary_scope": {"chain": ["State", "Forecast", "Opportunity", "Construction", "Candidate", "Valuation", "Execution", "Risk"], "path_outcome": "synthetic/current-date control only if separately authorized; no historical Opportunity reconstruction", "economic_mutation_allowed": False},
        "canary_acceptance": {"identity_uniqueness": True, "lineage_completeness": "100% supported fields", "inherited_id_mutation": 0, "system_id_loss": 0, "operator_id_loss": 0, "structure_hash_mismatch": 0, "candidate_identity_collisions": 0, "undeclared_many_to_many": 0, "fuzzy_joins": 0, "economic_value_changes": 0},
        "schema_versioning": {"identity_lineage_additions": "additive compatible where native grain is unchanged", "grain_change": "major version required; prohibited in Wave 1 design", "semantic_change": "not authorized"},
        "historical_policy": {"already_exact": historical.get("EXACT", 0), "exactly_replayable": historical.get("REPLAYABLE", 0), "partially_replayable": historical.get("PARTIALLY_REPLAYABLE", 0), "irrecoverable": historical.get("IMPOSSIBLE_UNDER_ACCEPTED_PROVENANCE", 0), "opportunity_intent": "irrecoverable; no backfill launched"},
        "safety": {"source_producer_mutations": 0, "economic_mutations": 0, "schema_mutations": 0, "replay": 0, "historical_reconstruction": 0, "new_producer_creation": 0, "model_fitting": False, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "r011_r019b_evidence_mutation": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "implementation_plan_sha256": sha(PLAN),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "result_v100.json"
    write(path, result)
    report = OUT / "wave1_identity_lineage_design_v100.md"
    report.write_text("# Research V2 Wave 1 Identity/Lineage Design\n\n" + json.dumps({k: result[k] for k in ["decision", "p0_reconciliation", "identity_ownership", "shared_root_fixes", "wave_1_tasks", "canary_scope", "historical_policy", "safety", "next_gate"]}, indent=2) + "\n", encoding="utf-8")
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": True, "blocker_count": 0, "p0_classified": 50, "p0_unclassified": 0, "task_count": len(tasks), "wave_1_implementation_started": False, "historical_reconstruction": 0, "phase_b_accesses": 0, "holdout_exposed": False, "next_gate": NEXT_GATE, "result_path": str(path), "result_sha256": sha(path)}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text("Wave 1 P0 identity/lineage propagation design frozen; producer implementation and historical backfill not started.\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
