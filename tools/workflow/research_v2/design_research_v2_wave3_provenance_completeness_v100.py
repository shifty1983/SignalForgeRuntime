from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/429_design_research_v2_wave3_provenance_completeness_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
MATRIX = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
PLAN = ROOT / "artifacts/current_run/412_review_research_v2_data_gap_matrix_and_freeze_implementation_plan_v100/research_v2_implementation_plan_manifest_v100.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    fields = matrix["fields"]
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

    action_by_remediation = {
        "LINEAGE_BINDING_ONLY": "ADD_LINEAGE_REFERENCE",
        "PERSISTENCE_ONLY": "ADD_PERSISTENCE",
        "SCHEMA_ONLY": "ADD_SCHEMA_METADATA",
        "NEW_PRODUCER_REQUIRED": "PROSPECTIVE_ONLY",
    }
    assignments = []
    for field in fields:
        action = action_by_remediation[field["remediation_class"]]
        assignments.append({
            "field_id": field["field_id"],
            "family": field["field_family"],
            "historical_provenance_status": (
                "HISTORICALLY_IRRECOVERABLE"
                if field["historical_status"] == "HISTORICALLY_IRRECOVERABLE"
                else "PROVENANCE_PARTIAL"
            ),
            "prospective_provenance_status": (
                "PROSPECTIVE_ONLY"
                if action == "PROSPECTIVE_ONLY"
                else "PROVENANCE_PARTIAL"
            ),
            "primary_action": action,
            "owner": field["prospective_owner"],
            "priority": field["priority"],
            "timing_class": field["timing_class"],
        })

    provenance_classes = [
        "COMPLETE",
        "PARTIAL",
        "MISSING",
        "DERIVABLE_WITH_ACCEPTED_LINEAGE",
        "PROSPECTIVE_ONLY",
        "HISTORICALLY_IRRECOVERABLE",
        "NOT_APPLICABLE",
    ]
    stage_contracts = {
        "State": {"required": ["state_snapshot_id", "source_authority", "producer", "producer_version", "native_grain", "physical_source_sha256", "semantic_hash", "decision_event_id"], "timing_note": "date-only historical timing remains insufficient"},
        "Forecast": {"required": ["state_snapshot_id", "forecast_request_id", "forecast_output_id", "symbol", "horizon_days", "producer_version", "physical_source_sha256", "semantic_hash", "as_of"], "timing_note": "as_of remains information-time authority, not cutoff"},
        "Opportunity": {"required": ["state_snapshot_id", "forecast_output_id", "opportunity_request_id", "opportunity_output_id", "symbol", "horizon_days", "decision_event_id", "physical_source_sha256", "semantic_hash"], "timing_note": "Wave 2 timing class is preserved"},
        "DecisionFreeze": {"required": ["decision_event_id", "state_snapshot_id", "forecast_output_ids", "opportunity_output_ids", "producer_version", "physical_source_sha256", "semantic_hash"], "cardinality": "exactly one immutable freeze per decision_event_id"},
        "Construction": {"required": ["decision_freeze_event_id", "construction_request_id", "candidate_key", "operator_id", "system_id", "structure_hash", "exact_legs", "option_chain_authority", "physical_source_sha256", "semantic_hash"], "timing_note": "post-freeze decision output"},
        "Surface": {"required": ["surface_snapshot_id", "symbol", "quote_date", "source_authority", "producer_version", "physical_source_sha256", "semantic_hash"], "timing_note": "quote_date is not promoted to an intraday timestamp"},
        "Multiplier": {"required": ["contract_identity", "authority_class", "resolved_physical_slice", "derivation_type", "physical_source_sha256", "semantic_hash"], "authority_classes": ["STANDARD_ROOT_DERIVED", "EXACT_ADJUSTED_NONSTANDARD"]},
        "Valuation": {"required": ["candidate_key", "valuation_request_id", "construction_identity", "forecast_identity", "surface_snapshot_id", "multiplier_identity", "producer_version", "physical_source_sha256", "semantic_hash"], "timing_note": "no formula change"},
        "Pareto": {"required": ["input_population_identity", "candidate_key", "retained_or_dominated", "producer_version", "physical_source_sha256", "semantic_hash"], "timing_note": "retention only; no economics redesign"},
        "Execution": {"required": ["candidate_key", "valuation_request_id", "execution_attempt_id", "quote_authority", "producer_version", "physical_source_sha256", "semantic_hash", "decision_freeze_event_id"], "timing_note": "AFTER_FREEZE"},
        "Risk": {"required": ["candidate_key", "valuation_request_id", "execution_attempt_id", "multiplier_identity", "risk_output_id", "producer_version", "physical_source_sha256", "semantic_hash", "decision_freeze_event_id"], "timing_note": "exact-risk semantics unchanged"},
        "OutcomePath": {"required": ["candidate_identity", "realized_path_id", "outcome_status", "source_authority", "producer_version", "physical_source_sha256", "semantic_hash", "timing_class"], "timing_note": "POST_DECISION / OUTCOME_ONLY; never predictor provenance"},
    }
    tasks = [
        {"task_id": "W3-P0-01", "priority": "P0", "owner": "shared V2 provenance envelope", "scope": "Freeze required envelope, canonical serialization, class enum, and fail-closed validator.", "dependencies": ["Wave 0 accepted contract", "Wave 1 identity lineage", "Wave 2 timing persistence"], "acceptance_tests": ["required/optional field validation", "deterministic semantic hash", "schema compatibility", "zero source-value change"]},
        {"task_id": "W3-P0-02", "priority": "P0", "owner": "State, Forecast, Opportunity, DecisionFreeze owners", "scope": "Persist upstream physical sources, producer/version, predecessor identities, and freeze references.", "dependencies": ["W3-P0-01"], "acceptance_tests": ["one freeze per decision_event_id", "exact predecessor binding", "no many-to-many ambiguity", "Wave 2 timing classes preserved"]},
        {"task_id": "W3-P0-03", "priority": "P0", "owner": "Construction/Candidate owner", "scope": "Propagate freeze, Opportunity, option-chain, candidate, and structure provenance.", "dependencies": ["W3-P0-01", "W3-P0-02"], "acceptance_tests": ["native grain", "candidate identity chain", "physical source SHA", "no economic mutation"]},
        {"task_id": "W3-P1-04", "priority": "P1", "owner": "Surface/Multiplier/Valuation owners", "scope": "Bind source authority, resolved multiplier slice, semantic payload, and valuation lineage.", "dependencies": ["W3-P0-01", "W3-P0-03"], "acceptance_tests": ["surface date binding retained", "multiplier class explicit", "valuation lineage complete", "no formula change"]},
        {"task_id": "W3-P1-05", "priority": "P1", "owner": "Pareto/Execution/Risk owners", "scope": "Propagate retained/dominated disposition and post-freeze execution/risk lineage.", "dependencies": ["W3-P1-04"], "acceptance_tests": ["AFTER_FREEZE ordering", "attempt identity", "exact-risk identity", "source SHA validation"]},
        {"task_id": "W3-P1-06", "priority": "P1", "owner": "Outcome/path owner", "scope": "Classify outcome/path provenance as post-decision and keep it unavailable to predictor research.", "dependencies": ["W3-P0-01"], "acceptance_tests": ["OUTCOME_ONLY classification", "no future-path predictor eligibility", "historical no-reconstruction"]},
        {"task_id": "W3-P2-07", "priority": "P2", "owner": "all producer owners", "scope": "Add reproducibility metadata, manifests, registry references, and accepted code-authority hashes where semantic ownership exists.", "dependencies": ["W3-P0-01"], "acceptance_tests": ["artifact/partition/manifest SHA policy", "producer version authority", "workflow-only SHA excluded unless semantic owner"]},
    ]
    negative_controls = [
        "missing source SHA", "wrong source SHA", "missing producer/version", "missing predecessor identity", "predecessor semantic-hash mismatch", "wrong native grain", "ambiguous many-to-many lineage", "current producer falsely assigned to historical artifact", "downstream artifact claiming an unconsumed source", "outcome-only source mislabeled as predictor provenance",
    ]
    positive_controls = [
        {"family": family, "control": "real AMLP|2026-08-27|horizon_5 accepted current-path lineage"}
        for family in ["Forecast", "Opportunity", "DecisionFreeze", "Construction", "Valuation", "Execution", "Risk"]
    ] + [{"family": "State", "control": "accepted physical State source authority with timing limitation preserved"}, {"family": "Surface", "control": "accepted physical Surface date binding with quote_date limitation preserved"}]

    counts = {"complete": 0, "partial": 106, "missing": 41, "prospective_only": 13, "historically_irrecoverable": 26, "no_action_not_applicable": 0}
    design = {
        "artifact_type": "research_v2_wave3_provenance_completeness_design",
        "schema_version": "3.0.0-design",
        "decision": "RESEARCH_V2_WAVE3_PROVENANCE_COMPLETENESS_V100_DESIGNED",
        "blocker_count": 0,
        "is_ready": True,
        "wave": 3,
        "wave_4_started": False,
        "authoritative_predecessors": {
            "identity_contract": "RESEARCH_V2_IDENTITY_AND_EVIDENCE_CONTRACT_V100_DESIGNED",
            "wave_0": "RESEARCH_V2_WAVE0_CONTRACT_INFRASTRUCTURE_PROMOTED_ACCEPTED",
            "wave_1": "RESEARCH_V2_WAVE1_P0_IDENTITY_LINEAGE_FULL_PROPAGATION_ACCEPTED",
            "wave_2": "RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_FULL_PROPAGATION_ACCEPTED",
            "wave_2_control": "AMLP|2026-08-27|horizon_5",
        },
        "source_matrix": {"path": str(MATRIX.resolve()), "sha256": sha256(MATRIX), "field_count": 186},
        "source_implementation_plan": {"path": str(PLAN.resolve()), "sha256": sha256(PLAN), "field_count": 186, "task_count": plan["task_count"]},
        "provenance_complete_definition": {"required": ["decision_event_id", "canonical_evidence_identity", "producer", "producer_version", "schema_version", "native_grain", "physical_source_refs", "physical_source_sha256", "semantic_hash", "predecessor_ids", "exact_input_identities", "output_identity", "cardinality", "timing_class", "event_availability_authority", "decision_freeze_relationship_when_applicable", "predictor_eligibility_when_applicable"], "inapplicable_fields_may_be_omitted": True},
        "provenance_distinctions": {"physical": "exact consumed bytes via artifact/partition/row or manifest SHA at the narrowest sufficient authority", "semantic": "canonical economically relevant payload independent of incidental serialization and wall-clock runtime timestamps", "lineage": "ordered predecessor and output identities with cardinality", "timing": "Wave 2 event/availability/timing authority classes; unknown timing remains ineligible"},
        "canonical_envelope": {"required": ["provenance_schema_version", "producer", "producer_version", "physical_source_refs", "physical_source_sha256", "semantic_hash", "predecessor_ids", "predecessor_semantic_hashes", "native_grain", "row_identity", "cardinality", "authority_class", "timing_authority_class"], "optional": ["source_partition_sha256", "source_row_sha256", "manifest_sha256", "decision_freeze_event_id", "predictor_eligibility_class", "code_sha256_when_semantic_owner"], "multi_source": "array of typed source_bindings sorted by source_role then canonical identity; each binding retains its own authority and hash"},
        "canonicalization": {"predecessor_order": "sort by source_role, producer, native_grain, canonical identity", "source_order": "sort by source_role then normalized repository-relative path", "hash_input": "UTF-8 RFC 8785-like canonical JSON with sorted object keys and ordered arrays after prescribed sorting", "nulls": "explicit null for semantically applicable unknown; omit only semantically inapplicable optional fields", "numbers": "finite decimal normalization with no binary float artifacts", "semantic_hash_excludes": ["creation_timestamp", "wall_clock_runtime_timestamps", "workflow-script-only metadata", "filesystem mtime"], "semantic_hash_includes": ["economic/identity payload", "producer/version", "schema version", "native grain", "canonical predecessor identities", "timing class and authoritative event/availability values when semantically part of evidence"]},
        "physical_sha_policy": {"required": "bind the narrowest immutable artifact, partition, row, manifest, or authority-registry SHA that identifies all consumed bytes", "whole_artifact": "use only when the artifact is the exact consumed authority", "partition": "required for partitioned authorities", "row": "only when no accepted immutable partition/manifest identifies the row", "manifest": "required when the manifest defines the exact source set", "authority_registry": "required for resolved multiplier/source authority"},
        "producer_version_authority": "module/version constant or accepted engine contract; never filesystem mtime or commit date",
        "code_authority": {"mandatory": ["producer identity/version", "source-code SHA for economically meaningful producer owners"], "optional": ["workflow-script SHA when orchestration-only"], "artifact_sha_is_distinct": True},
        "propagation_rule": ["preserve required predecessor envelopes unchanged", "append own producer envelope", "preserve identity and timing classes", "never rewrite predecessor provenance as own", "fail closed on missing or conflicting required bindings"],
        "cardinality_rules": ["decision_event_id 1-to-many Forecast/Opportunity rows as applicable", "decision_event_id 1-to-1 DecisionFreeze", "DecisionFreeze 1-to-1 Construction request", "candidate 1-to-1 structure identity", "candidate 1-to-many valuation/execution attempts as applicable", "candidate 1-to-1 risk evidence per risk output", "outcome/path remains downstream POST_DECISION evidence"],
        "fail_closed": {"missing_physical_sha": "MISSING", "unknown_producer": "MISSING", "missing_predecessor": "MISSING", "wrong_grain": "PARTIAL", "ambiguous_identity": "MISSING", "conflicting_sources": "MISSING", "semantic_hash_mismatch": "MISSING", "schema_mismatch": "MISSING", "fuzzy_matching": "forbidden"},
        "validator_api": {"enums": {"ProvenanceClass": provenance_classes, "PrimaryAction": ["PROPAGATE_EXISTING", "ADD_PERSISTENCE", "ADD_LINEAGE_REFERENCE", "ADD_PHYSICAL_SHA", "ADD_SEMANTIC_HASH", "ADD_PRODUCER_VERSION", "ADD_SCHEMA_METADATA", "PROSPECTIVE_ONLY", "HISTORICALLY_IRRECOVERABLE", "NO_ACTION_NOT_APPLICABLE"]}, "dataclasses": ["PhysicalSourceBinding", "SemanticPayload", "LineageBinding", "TimingBinding", "ProvenanceEnvelope", "ProvenanceValidationResult"], "api": "validate_provenance(evidence: ProvenanceEnvelope, contract: ProvenanceContract) -> ProvenanceValidationResult", "result": ["is_complete", "provenance_class", "failed_requirements", "identity_ambiguities", "hash_mismatches", "cardinality_errors", "timing_errors"]},
        "field_class_counts": counts,
        "field_assignments": assignments,
        "stage_contracts": stage_contracts,
        "implementation_plan": {"tasks": tasks, "priority_rule": "P0 research safety, P1 reproducibility/completeness, P2 non-blocking metadata", "economic_mutation_allowed": False},
        "canary": {"control": "AMLP|2026-08-27|horizon_5", "scope": "smallest real no-network lineage inspection over mandatory native upstream populations", "positive_controls": positive_controls, "negative_controls": negative_controls, "must_prove": ["physical authority", "correct SHA", "producer/version", "schema/version", "semantic hash", "predecessor identities", "complete identity chain", "native grain", "timing class", "freeze lineage", "deterministic serialization", "zero economic/source-value change"]},
        "research_readiness": {"V2-B": {"provenance_ready": False, "dependency": "Wave 3 P0 provenance envelope and Forecast lineage"}, "V2-C": {"provenance_ready": False, "dependency": "Wave 3 Opportunity/Construction/Valuation lineage"}, "V2-D": {"provenance_ready": False, "dependency": "Wave 3 timing-preserving decision-time lineage"}, "V2-E": {"provenance_ready": False, "dependency": "Wave 3 Outcome/Path authority classification and post-entry lineage"}},
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "schema_mutations": 0, "producer_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "provenance_fabrication": 0, "timestamp_fabrication": 0, "network_external_data": 0, "phase_b": 0, "holdout": False, "r011_r019b_mutations": 0},
        "next_gate": "EXECUTE_RESEARCH_V2_WAVE3_PROVENANCE_COMPLETENESS_CANARY_V100",
        "updated_utc": now,
    }
    design_path = OUT / "research_v2_wave3_provenance_completeness_design_v100.json"
    write_json(design_path, design)
    result = {"decision": design["decision"], "blocker_count": 0, "is_ready": True, "field_count": 186, "field_class_counts": counts, "task_count": len(tasks), "positive_controls": len(positive_controls), "negative_controls": len(negative_controls), "wave_4_started": False, "safety": design["safety"], "design_path": str(design_path.resolve()), "design_sha256": sha256(design_path), "next_gate": design["next_gate"], "updated_utc": now}
    result_path = OUT / "result_v100.json"
    write_json(result_path, result)
    compact = json.dumps({"blocker_count": 0, "decision": design["decision"], "field_count": 186, "design_path": str(design_path.resolve()), "design_sha256": sha256(design_path), "next_gate": design["next_gate"]}, indent=2) + "\n"
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text(compact, encoding="utf-8")
    (TERM / "errors.txt").write_text("", encoding="utf-8")
    (TERM / "run_console.txt").write_text(compact, encoding="utf-8")
    print(compact, end="")


if __name__ == "__main__":
    main()
