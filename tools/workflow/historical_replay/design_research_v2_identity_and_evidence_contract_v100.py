import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
CLOSURE = ROOT / "artifacts/current_run/409_close_r011_r019b_discovery_stream_and_design_research_v2_roadmap_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/410_design_research_v2_identity_and_evidence_contract_v100"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main():
    closure = json.loads(CLOSURE.read_text(encoding="utf-8"))
    contract_version = "2.0.0"
    timing_classes = [
        "PRE_DECISION",
        "DECISION_TIME",
        "CONSTRUCTION_TIME",
        "VALUATION_TIME",
        "ENTRY_EXECUTION_TIME",
        "POST_ENTRY_OBSERVATION",
        "EXIT_TIME",
        "OUTCOME_ONLY",
    ]
    identity = {
        "artifact_type": "signalforge_research_v2_canonical_identity_schema",
        "schema_version": contract_version,
        "canonical_identity": {
            "decision_event_id": {"scope": "global", "cardinality": "one_to_many_downstream", "immutable": True},
            "state_snapshot_id": {"scope": "global", "cardinality": "many_candidates_to_one_snapshot_allowed", "immutable": True},
            "forecast_request_id": {"scope": "global", "cardinality": "one_to_many_outputs_allowed", "immutable": True},
            "forecast_output_id": {"scope": "global", "cardinality": "one_to_many_opportunities_allowed", "immutable": True},
            "opportunity_request_id": {"scope": "global", "cardinality": "one_to_many_outputs_allowed", "immutable": True},
            "opportunity_output_id": {"scope": "global", "cardinality": "one_to_many_construction_requests_allowed", "immutable": True},
            "construction_request_id": {"scope": "global", "cardinality": "one_to_many_candidates_allowed", "immutable": True},
            "candidate_key": {"scope": "global", "cardinality": "one_to_one_structure_identity", "immutable": True},
            "system_id": {"scope": "global", "cardinality": "one_to_many_candidates_allowed", "immutable": True},
            "operator_id": {"scope": "global", "cardinality": "one_to_many_candidates_allowed", "immutable": True},
            "valuation_request_id": {"scope": "global", "cardinality": "one_to_many_valuation_rows_allowed", "immutable": True},
            "execution_attempt_id": {"scope": "global", "cardinality": "one_to_many_attempts_per_candidate_allowed", "immutable": True},
            "trade_instance_id": {"scope": "global", "cardinality": "one_to_many_paths_and_outcomes_allowed", "immutable": True},
            "realized_path_id": {"scope": "global", "cardinality": "one_to_many_observations", "immutable": True},
        },
        "canonical_candidate_identity": {
            "field_order": ["decision_event_id", "construction_request_id", "candidate_key", "system_id", "operator_id", "horizon_days", "structure_hash"],
            "required_partition_field": "decision_date",
            "minimal_immutable_key": "decision_event_id + construction_request_id + candidate_key + system_id + operator_id + horizon_days + structure_hash",
            "decision_date_semantics": "required partition and consistency field; never a substitute for identity",
            "candidate_key_semantics": "deterministic opaque identifier generated from the exact construction request, system/operator lineage, horizon, and canonical structure hash",
            "distinct_structure_rule": "two economically distinct structures must never share the same canonical candidate identity",
            "collision_response": "hard failure; no overwrite and no fuzzy disambiguation",
        },
        "identifier_rules": {
            "global_identifiers": ["decision_event_id", "state_snapshot_id", "forecast_request_id", "forecast_output_id", "opportunity_request_id", "opportunity_output_id", "construction_request_id", "candidate_key", "system_id", "operator_id", "valuation_request_id", "execution_attempt_id", "trade_instance_id", "realized_path_id"],
            "encoding": "ASCII lowercase prefixed UUID/ULID or deterministic SHA-256 identifier; exact generator must be versioned",
            "human_labels": "never identity authority",
        },
    }
    lineage = {
        "artifact_type": "signalforge_research_v2_lineage_graph",
        "schema_version": contract_version,
        "edges": [
            {"from": "decision_event", "to": "state_snapshot", "cardinality": "one_to_many_allowed", "required_keys": ["decision_event_id", "state_snapshot_id"]},
            {"from": "state_snapshot", "to": "forecast_request", "cardinality": "one_to_many", "required_keys": ["state_snapshot_id", "forecast_request_id"]},
            {"from": "forecast_request", "to": "forecast_output", "cardinality": "one_to_many", "required_keys": ["forecast_request_id", "forecast_output_id"]},
            {"from": "forecast_output", "to": "opportunity_request", "cardinality": "one_to_many", "required_keys": ["forecast_output_id", "opportunity_request_id"]},
            {"from": "opportunity_request", "to": "opportunity_output", "cardinality": "one_to_many", "required_keys": ["opportunity_request_id", "opportunity_output_id"]},
            {"from": "opportunity_output", "to": "construction_request", "cardinality": "one_to_many", "required_keys": ["opportunity_output_id", "construction_request_id"]},
            {"from": "construction_request", "to": "candidate", "cardinality": "one_to_many", "required_keys": ["construction_request_id", "candidate_key", "system_id", "operator_id"]},
            {"from": "candidate", "to": "structure_leg", "cardinality": "one_to_many", "required_keys": ["candidate_key", "structure_hash", "leg_index"]},
            {"from": "candidate", "to": "valuation", "cardinality": "one_to_many", "required_keys": ["candidate_key", "valuation_request_id"]},
            {"from": "candidate", "to": "execution_attempt", "cardinality": "one_to_many", "required_keys": ["candidate_key", "execution_attempt_id"]},
            {"from": "candidate", "to": "realized_path", "cardinality": "one_to_many", "required_keys": ["candidate_key", "realized_path_id"]},
            {"from": "realized_path", "to": "path_observation", "cardinality": "one_to_many", "required_keys": ["realized_path_id", "observation_sequence_index"]},
            {"from": "candidate", "to": "terminal_outcome", "cardinality": "zero_or_one_per_policy", "required_keys": ["candidate_key", "realized_path_id", "outcome_policy_id"]},
        ],
        "lineage_rule": "every downstream row carries exact parent identity or an exact declared one-to-many bridge",
        "reconstruction_rule": "post-hoc identity reconstruction is prohibited",
    }
    timing = {
        "artifact_type": "signalforge_research_v2_timing_class_contract",
        "schema_version": contract_version,
        "timing_classes": timing_classes,
        "field_rule": "every persisted field has exactly one timing_class, event_timestamp, and availability_timestamp when applicable",
        "timestamp_rule": "event_timestamp describes occurrence; availability_timestamp describes when the value was usable by the relevant decision",
        "ordering": ["PRE_DECISION", "DECISION_TIME", "CONSTRUCTION_TIME", "VALUATION_TIME", "ENTRY_EXECUTION_TIME", "POST_ENTRY_OBSERVATION", "EXIT_TIME", "OUTCOME_ONLY"],
        "post_entry_not_pretrade": True,
    }
    predictor = {
        "artifact_type": "signalforge_research_v2_predictor_eligibility_contract",
        "schema_version": contract_version,
        "prospective_rule": "predictor_eligible=true only when availability_timestamp <= decision_cutoff_timestamp",
        "management_rule": "for live-management research, availability_timestamp <= management_decision_timestamp",
        "required_view_fields": ["predictor_eligible", "eligibility_cutoff_timestamp", "availability_timestamp", "timing_class", "leakage_flag"],
        "field_name_inference": False,
        "outcome_fields_as_predictors": False,
        "future_aware_fields_allowed_pretrade": False,
    }
    provenance = {
        "artifact_type": "signalforge_research_v2_provenance_contract",
        "schema_version": contract_version,
        "required_metadata": ["artifact_type", "schema_version", "producer", "producer_version", "source_artifact_paths", "source_shas", "input_semantic_hashes", "output_sha256", "row_grain", "row_count", "decision_date_range", "timing_classification", "creation_timestamp", "workflow_gate", "predecessor_authority"],
        "authority_rule": "accepted artifacts must reference durable paths and exact source SHA values",
        "derived_view_rule": "research views are derived and never independent source authority",
        "missing_source_rule": "missing provenance is a blocker, not an inferred value",
    }
    hashing = {
        "artifact_type": "signalforge_research_v2_semantic_hash_contract",
        "schema_version": contract_version,
        "physical_sha_rule": "SHA-256 of exact persisted bytes",
        "semantic_hash_rule": "SHA-256 of canonical UTF-8 JSON rows sorted by declared identity and serialized with sorted keys, no insignificant whitespace, and explicit nulls",
        "hash_targets": ["state_snapshot", "forecast_output", "opportunity_output", "construction_request", "candidate", "structure", "surface_snapshot", "valuation", "execution_attempt", "terminal_outcome", "realized_path", "path_observation"],
        "canonical_sort_keys": ["decision_date", "decision_event_id", "construction_request_id", "candidate_key", "system_id", "operator_id", "horizon_days", "structure_hash", "realized_path_id", "observation_sequence_index"],
        "physical_and_semantic_hash_separate": True,
        "hash_change_rule": "any identity, timing, grain, or value change produces a new semantic hash",
    }
    versioning = {
        "artifact_type": "signalforge_research_v2_schema_versioning_contract",
        "schema_version": contract_version,
        "compatibility": {"additive_field": "minor_version_if_optional_and_nonsemantic", "semantic_change": "new_minor_or_major_as_reviewed", "identity_change": "new_major", "grain_change": "new_major", "breaking_change": "new_major"},
        "required_version_fields": ["schema_version", "producer_version", "contract_id"],
        "no_silent_upgrade": True,
        "migration_rule": "migration requires explicit predecessor, transformation, validation, and new output SHA",
    }
    cardinality = {
        "artifact_type": "signalforge_research_v2_cardinality_contract",
        "schema_version": contract_version,
        "relationships": lineage["edges"],
        "ambiguity_rule": "undeclared one-to-many or many-to-one relationships fail validation",
        "broadcast_rule": "coarser features broadcast to candidates require inherited=true, native_grain, source_record_id, and broadcast_parent_id",
    }
    path = {
        "artifact_type": "signalforge_research_v2_path_identity_contract",
        "schema_version": contract_version,
        "required_path_identity": ["realized_path_id", "decision_event_id", "decision_date", "candidate_key", "system_id", "operator_id", "trade_instance_id", "horizon_days", "path_source", "producer", "producer_version"],
        "required_observation_fields": ["realized_path_id", "candidate_key", "observation_timestamp", "underlying_observation", "option_structure_observation", "executable_observation_where_applicable", "quote_provenance", "observation_sequence_index", "source_authority"],
        "ordering": "observation_sequence_index is deterministic and timestamps are validated; no grouping solely by candidate/date/horizon when structures can collide",
        "bindability": "100 percent for supported complete paths; exact identity only",
        "fuzzy_join": False,
    }
    failure_tests = {
        "artifact_type": "signalforge_research_v2_identity_failure_test_specification",
        "schema_version": contract_version,
        "tests": [
            "candidate_identity_duplicate",
            "system_id_missing_or_disappears",
            "operator_id_missing_or_disappears",
            "opportunity_lineage_missing",
            "path_to_candidate_unbindable",
            "structure_leg_to_candidate_unbindable",
            "feature_grain_coarsened_without_declaration",
            "future_aware_field_in_pretrade_view",
            "output_grain_differs_from_manifest",
            "one_to_many_relationship_ambiguous",
            "timing_class_missing_or_multiple",
            "semantic_hash_parity_failure",
            "physical_sha_mismatch",
            "undeclared_fuzzy_join",
        ],
        "implementation_status": "SPECIFIED_NOT_IMPLEMENTED_IN_THIS_GATE",
        "failure_behavior": "hard blocker before acceptance",
    }
    invariants = {
        "artifact_type": "signalforge_research_v2_minimum_acceptance_invariants",
        "schema_version": contract_version,
        "required_percentages": {"candidate_lineage_completeness": 100, "system_identity_coverage": 100, "opportunity_lineage_coverage": 100, "construction_lineage_coverage": 100, "structure_identity_coverage": 100, "decision_time_feature_timing_classification": 100, "path_to_candidate_bindability_for_supported_complete_paths": 100, "terminal_outcome_bindability_for_supported_outcomes": 100},
        "required_zero_counts": {"undeclared_fuzzy_joins": 0, "future_predictor_leakage": 0},
        "unsupported_rule": "unsupported data remains explicit UNSUPPORTED and is not fabricated into completeness",
        "acceptance_rule": "all invariants must be evidenced in durable manifests before a V2 artifact is accepted",
    }
    greeks = {
        "artifact_type": "signalforge_research_v2_greeks_contract_requirements",
        "schema_version": contract_version,
        "required_future_fields": ["delta", "gamma", "theta", "vega", "rho_if_used", "calculation_timestamp", "model", "assumptions", "surface_authority", "rate_inputs", "dividend_inputs", "producer", "producer_version"],
        "calculated_in_this_gate": False,
    }
    limitations = {
        "artifact_type": "signalforge_research_v2_historical_limitations",
        "schema_version": contract_version,
        "opportunity_intent": {"historical_status": "NOT_RECOVERABLE_UNDER_ACCEPTED_PROVENANCE", "future_requirement": "MANDATORY_PERSISTENCE"},
        "system_identity": {"historical_status": "PARTIALLY_LOST_AT_DECISION_TIME_FEATURE_GRAIN", "future_requirement": "MANDATORY_THROUGH_ALL_DOWNSTREAM_ARTIFACTS"},
        "path_identity": {"historical_status": "AUTHORITY_PRESENT_BUT_IDENTITY_CONTRACT_INSUFFICIENT", "future_requirement": "EXACT_CANDIDATE_BOUND_PATH_IDENTITY"},
        "explicit_greeks": {"historical_status": "NOT_RELIABLY_PERSISTED", "future_requirement": "PERSIST_ONLY_WHEN_GENUINELY_PRODUCED"},
    }
    artifacts = {
        "canonical_identity_schema": identity,
        "lineage_graph": lineage,
        "timing_class_contract": timing,
        "predictor_eligibility_contract": predictor,
        "provenance_contract": provenance,
        "semantic_hash_contract": hashing,
        "schema_versioning_contract": versioning,
        "cardinality_contract": cardinality,
        "path_identity_contract": path,
        "failure_test_specification": failure_tests,
        "minimum_acceptance_invariants": invariants,
        "greeks_contract_requirements": greeks,
        "historical_limitations": limitations,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, value in artifacts.items():
        target = OUT / f"{name}_v100.json"
        write(target, value)
        paths[name] = {"path": str(target), "sha256": sha(target)}
    result = {
        "artifact_type": "signalforge_research_v2_identity_and_evidence_contract_v100",
        "schema_version": contract_version,
        "decision": "RESEARCH_V2_IDENTITY_AND_EVIDENCE_CONTRACT_V100_DESIGNED",
        "blocker_count": 0,
        "is_ready": True,
        "next_gate": "BUILD_RESEARCH_V2_DATA_GAP_MATRIX_V100",
        "contract_id": "RESEARCH_V2_IDENTITY_AND_EVIDENCE_CONTRACT_V100",
        "canonical_candidate_identity": identity["canonical_candidate_identity"],
        "timing_classes": timing_classes,
        "predictor_rule": predictor["prospective_rule"],
        "historical_limitations": limitations,
        "artifact_paths": paths,
        "source_closure": {"path": str(CLOSURE), "sha256": sha(CLOSURE), "decision": closure["decision"]},
        "safety": {"new_economics": False, "model_fitting": False, "historical_reconstruction": False, "data_fabrication": False, "phase_b_accesses": 0, "holdout_exposed": False, "production_logic_changed": False, "r011_r019b_evidence_mutated": False, "external_data": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    result["result_sha256"] = sha(result_path)
    write(OUT / "research_v2_identity_and_evidence_contract_v100.json", result)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    terminal.joinpath("compact_result.txt").write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
    terminal.joinpath("errors.txt").write_text("No execution error. Research V2 identity/evidence contract designed; no research execution or economics performed.\n", encoding="utf-8")
    terminal.joinpath("run_console.txt").write_text("v2_identity_contract decision=%s blocker_count=%d next_gate=%s\n" % (result["decision"], result["blocker_count"], result["next_gate"]), encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
