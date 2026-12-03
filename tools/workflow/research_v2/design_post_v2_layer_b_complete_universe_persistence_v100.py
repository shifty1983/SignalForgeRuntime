"""Design-only bounded Layer-B complete-universe physical-field persistence."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
DEPENDENCY = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_implementation_dependency_manifest_v100.json"
P0_FREEZE = ROOT / "artifacts/current_run/450_reconcile_and_freeze_p0_post_v2_research_observability_v100/p0_post_v2_research_observability_frozen_v100.json"
CONSTRUCTION = ROOT / "src/signalforge/engines/construction/bounded_candidate_generator.py"
REGISTRY = ROOT / "src/signalforge/engines/construction/search_topology_registry.py"
OUT = ROOT / "artifacts/current_run/451_design_post_v2_layer_b_complete_universe_persistence_v100"
DESIGN = OUT / "post_v2_layer_b_complete_universe_persistence_design_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
MATRIX_SHA = "f5a8805d028def4fc1a9c067c775476969e1053b3a670c0b40fb334ee5dde246"
P0_SHA = "39b37d83ecec66435998948675e5e87732277789814493cffddeda01602c1a79"
DECISION = "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_V100_DESIGNED"
NEXT_GATE = "EXECUTE_POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_CANARY_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    p0 = json.loads(P0_FREEZE.read_text(encoding="utf-8"))
    if matrix.get("decision") != "RESEARCH_V2_DATA_GAP_MATRIX_V100_BUILT" or sha(MATRIX) != MATRIX_SHA:
        raise RuntimeError("accepted matrix mismatch")
    if p0.get("decision") != "POST_V2_P0_RESEARCH_OBSERVABILITY_FROZEN_ACCEPTED" or sha(P0_FREEZE) != P0_SHA:
        raise RuntimeError("accepted P0 freeze mismatch")
    keys = ["symbol", "strategy_structure_family", "rights", "strikes", "expirations", "quantities", "dte", "debit_credit_orientation"]
    rows = {row["field_or_evidence_requirement"]: row for row in matrix["matrix_rows"] if row.get("priority") == "P1" and row.get("dependency") == "complete universe persistence"}
    if set(rows) != set(keys) or len(rows) != 8:
        raise RuntimeError("Layer-B scope is not exactly the eight matrix requirements")
    owners = {
        "symbol": {"canonical_owner_module": "src/signalforge/engines/construction/bounded_candidate_generator.py", "native_field": "candidate.symbol", "native_object_grain": "CandidateStructure at decision_event_id|candidate_key", "present_before_selection": True, "persistence_method": "direct copy at candidate emission", "provenance_source": "accepted Construction output / contract symbol"},
        "strategy_structure_family": {"canonical_owner_module": "src/signalforge/engines/construction/search_topology_registry.py", "native_field": "operator_record(source_family_id)", "native_object_grain": "Construction topology operator", "present_before_selection": True, "persistence_method": "direct registry binding by operator_id; no geometry inference", "provenance_source": "search topology registry and family execution order authority"},
        "rights": {"canonical_owner_module": "src/signalforge/engines/construction/bounded_candidate_generator.py", "native_field": "candidate.legs[*].right", "native_object_grain": "ordered candidate leg", "present_before_selection": True, "persistence_method": "direct copy into ordered leg array", "provenance_source": "normalized Construction contract"},
        "strikes": {"canonical_owner_module": "src/signalforge/engines/construction/bounded_candidate_generator.py", "native_field": "candidate.legs[*].strike", "native_object_grain": "ordered candidate leg", "present_before_selection": True, "persistence_method": "direct copy into ordered leg array", "provenance_source": "normalized Construction contract"},
        "expirations": {"canonical_owner_module": "src/signalforge/engines/construction/bounded_candidate_generator.py", "native_field": "candidate.legs[*].expiration", "native_object_grain": "ordered candidate leg", "present_before_selection": True, "persistence_method": "direct copy into ordered leg array", "provenance_source": "normalized Construction contract"},
        "quantities": {"canonical_owner_module": "src/signalforge/engines/construction/bounded_candidate_generator.py", "native_field": "candidate.legs[*].quantity", "native_object_grain": "ordered candidate leg", "present_before_selection": True, "persistence_method": "direct copy into ordered leg array; preserve unequal ratios", "provenance_source": "Construction topology operator emission"},
        "dte": {"canonical_owner_module": "src/signalforge/engines/construction/bounded_candidate_generator.py", "native_field": "candidate.legs[*].dte", "native_object_grain": "ordered candidate leg; request horizon remains separate", "present_before_selection": True, "persistence_method": "direct per-leg copy; no diagonal/calendar collapse", "provenance_source": "normalized contract expiration minus decision date"},
        "debit_credit_orientation": {"canonical_owner_module": "src/signalforge/engines/construction/bounded_candidate_generator.py", "native_field": "Construction candidate-time orientation emitted by topology operator", "native_object_grain": "CandidateStructure at decision_event_id|candidate_key", "present_before_selection": True, "persistence_method": "direct copy of canonical Construction orientation; no valuation/outcome derivation", "provenance_source": "Construction operator/leg-side semantics"},
    }
    ordered_leg_schema = ["leg_index", "contract_id", "symbol", "right", "strike", "expiration", "quantity", "side", "dte"]
    design = {
        "artifact_type": "signalforge_post_v2_layer_b_complete_universe_persistence_design_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "predecessors": {"matrix": str(MATRIX.resolve()), "matrix_sha256": sha(MATRIX), "dependency_manifest": str(DEPENDENCY.resolve()), "p0_freeze": str(P0_FREEZE.resolve()), "p0_freeze_sha256": sha(P0_FREEZE)},
        "scope": {"matrix_requirement_keys": keys, "count": 8, "unrelated_p1_requirements_included": 0, "production_semantic_effect": "NONE", "implementation_started": False},
        "canonical_owners": owners,
        "identity_preservation": {"decision_event_id": "unchanged", "construction_request_id": "unchanged", "candidate_identity": "unchanged", "system_id": "unchanged", "operator_id": "unchanged", "structure_hash_semantics": "unchanged", "selection_semantics": "unchanged"},
        "ordered_leg_representation": {"schema": ordered_leg_schema, "preserve_leg_order": True, "preserve_leg_count": True, "supports": ["single legs", "verticals", "calendars", "diagonals", "unequal quantity ratios", "multi-expiration structures"]},
        "strategy_structure_family": {"source": "search_topology_registry.operator_record(operator_id).source_family_id", "geometry_inference": False, "family_remapping": False},
        "dte_semantics": {"structure_level": "request horizon remains separate metadata", "per_leg": "required and persisted for every ordered leg", "multi_expiration": "preserve one DTE per leg; never invent a single diagonal/calendar DTE", "classification": "BOTH_WITH_PER_LEG_CANONICAL_AND_STRUCTURE_REQUEST_CONTEXT"},
        "debit_credit_orientation": {"source": "Construction/topology candidate-time orientation", "outcome_or_fill_source": False, "future_price_source": False, "terminal_pnl_source": False, "orientation_is_reconstructed": False},
        "schema_extension": {"target": "existing CandidateStructure research record", "additive": True, "parallel_representation": False, "economic_semantics_changed": False, "fields": keys},
        "persistence_seam": {"module": str(CONSTRUCTION.relative_to(ROOT)).replace("\\", "/"), "function": "_emit_candidate / complete rule-compliant candidate emission", "position": "after rule validation and before Pareto/selection thinning", "depends_on_pareto": False, "depends_on_selection": False, "depends_on_execution": False, "depends_on_stage18": False},
        "provenance": {"reuse": "Wave-3 provenance envelope", "producer": "accepted Construction owner", "producer_version": "bounded generator/registry accepted version", "schema_version": "architecture-v100 additive CandidateStructure extension", "predecessor_identity": "candidate identity and decision lineage", "semantic_hash": "canonical ordered-leg and field payload hash", "timing_class": "DECISION_OUTPUT", "field_role": "DECISION_OUTPUT", "authority_class": "COMPLETE only after source parity validation"},
        "timing": {"market_state_availability_timestamp_solved": False, "market_state_timing_class_solved": False, "candidate_fields_classification": "DECISION_OUTPUT", "historical_timestamp_fabrication": 0},
        "canary": {"control": "accepted 128-candidate Wave-2 Construction family", "no_network": True, "no_outcome_stratification": True, "natural_examples_only": True, "required_examples": ["selected and unselected candidates where naturally present", "multi-leg structures", "multi-expiration structures where naturally present", "exact leg ordering"], "no_fabricated_candidate_types": True},
        "positive_controls": ["N candidates before enrichment equals N after enrichment", "N dispositions", "all eight fields present", "direct source-value parity", "leg ordering parity", "leg cardinality parity", "identity parity", "family registry parity", "DTE per-leg parity", "orientation source parity", "selection/disposition parity", "provenance envelope validates"],
        "negative_controls": ["missing symbol", "missing family", "missing right", "missing strike", "missing expiration", "missing quantity", "mismatched leg-array cardinalities", "wrong leg ordering", "invalid DTE semantics", "debit/credit orientation sourced from outcome data", "duplicate candidate identity", "enrichment changing disposition", "enrichment changing selection"],
        "acceptance_criteria": {"candidate_count": "N > 0", "complete_structure_records": "N", "missing_required_fields": 0, "lost_candidates": 0, "duplicate_candidate_identities": 0, "source_value_mismatches": 0, "leg_ordering_mismatches": 0, "leg_cardinality_mismatches": 0, "disposition_mismatches": 0, "selection_changes": 0, "construction_economic_changes": 0, "production_parity_mismatches": 0, "provenance_failures": 0},
        "safety": {"historical_replay": 0, "historical_reconstruction": 0, "historical_enrichment": 0, "counterfactual_outcome_creation": 0, "market_state_research": 0, "structure_response_research": 0, "candidate_quality_research": 0, "model_fitting": 0, "target_scoring": 0, "feature_selection": 0, "threshold_optimization": 0, "phase_b": 0, "holdout": False, "external_data": 0},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN.write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_layer_b_complete_universe_persistence_design_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "design_artifact": str(DESIGN.resolve()), "design_sha256": sha(DESIGN), "matrix_sha256": sha(MATRIX), "p0_freeze_sha256": sha(P0_FREEZE), "matrix_requirement_keys": keys, "requirement_count": 8, "unrelated_p1_requirements_included": 0, "implementation_started": False, "construction_semantic_changes": 0, "market_state_feasibility": "BLOCKED", "historical_replay": 0, "historical_reconstruction": 0, "historical_enrichment": 0, "counterfactual_outcome_creation": 0, "research_execution": 0, "phase_b": 0, "holdout": False, "external_data": 0, "next_gate": NEXT_GATE, "updated_utc": datetime.now(timezone.utc).isoformat()}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
