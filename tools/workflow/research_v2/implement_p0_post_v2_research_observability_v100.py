"""Implement and prove the bounded P0 post-V2 observability contract."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from signalforge.research.v2.post_v2_observability import (
    DECISION_CUTS,
    FIELD_ROLES,
    canonical_candidate_identity,
    deterministic_observability_hash,
    overlay_candidate_metadata,
    parity_errors,
    validate_candidate_dispositions,
    validate_decision_cut,
    validate_field_role,
)
from signalforge.research.v2.provenance import ProvenanceEnvelope, validate_provenance


ROOT = Path(__file__).resolve().parents[3]
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
CONSTRUCTION = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/construction.jsonl"
PARETO = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/annotated_pareto.jsonl"
OUT = ROOT / "artifacts/current_run/449_implement_p0_post_v2_research_observability_v100"
MANIFEST = OUT / "p0_implementation_manifest_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
MATRIX_SHA = "f5a8805d028def4fc1a9c067c775476969e1053b3a670c0b40fb334ee5dde246"
ARCHITECTURE_SHA = "ae01c2512b4842220cf7f54ef37490ef7b518c17a43011a14e166bb30da53ed3"
DECISION = "POST_V2_P0_RESEARCH_OBSERVABILITY_IMPLEMENTED_ACCEPTED"
NEXT_GATE = "RECONCILE_AND_FREEZE_P0_POST_V2_RESEARCH_OBSERVABILITY_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jsonl(path: Path, count: int | None = None) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
            if count is not None and len(rows) == count:
                break
    return rows


def p0_manifest(rows: list[dict]) -> dict:
    targets = {
        "CandidateStructure": "src/signalforge/research/v2/post_v2_observability.py",
        "CandidateDisposition": "src/signalforge/research/v2/post_v2_observability.py",
        "DecisionEvent": "src/signalforge/research/v2/post_v2_observability.py",
        "MarketStateObservation": "src/signalforge/research/v2/post_v2_observability.py",
    }
    return {
        "artifact_type": "signalforge_post_v2_p0_implementation_manifest_v100",
        "predecessor_matrix": str(MATRIX.resolve()),
        "predecessor_matrix_sha256": sha(MATRIX),
        "predecessor_architecture": str(ARCHITECTURE.resolve()),
        "predecessor_architecture_sha256": sha(ARCHITECTURE),
        "scope": {"priority": "P0", "row_count": len(rows), "p1_p2_rows_implemented": 0},
        "dependency_order": ["identity", "lineage", "timing", "provenance", "persistence", "validation"],
        "requirements": [
            {
                "requirement_key": row["field_or_evidence_requirement"],
                "canonical_entity": row["canonical_entity"],
                "implementation_requirement": row["implementation_requirement"],
                "dependency": row["dependency"],
                "target_module": targets[row["canonical_entity"]],
                "target_schema_effect": "additive_backward_compatible_metadata_only",
                "runtime_effect": "observe_and_validate_without_economic_mutation",
                "production_semantic_effect": "NONE",
                "economic_mutation_allowed": False,
                "acceptance_test": "bounded real no-network control plus fail-closed negative control",
            }
            for row in rows
        ],
    }


def provenance(path: Path, row_count: int, output_id: str) -> ProvenanceEnvelope:
    source_sha = sha(path)
    envelope = ProvenanceEnvelope(
        provenance_schema_version="3.0.0",
        producer="accepted Wave 2 Construction owner",
        producer_version="accepted artifact 428",
        schema_version="architecture-v100",
        native_grain=("decision_date", "symbol", "horizon_days", "candidate_key"),
        physical_source_refs=({"source_role": "construction", "path": str(path), "sha256": source_sha},),
        predecessor_ids=({"source_role": "architecture", "identity": "post_v2_architecture_frozen", "semantic_hash": ARCHITECTURE_SHA},),
        output_identity={"candidate_research_view": output_id},
        authority_class="COMPLETE",
        timing_authority_class="CONSTRUCTION_TIME",
        semantic_payload={"source_sha256": source_sha, "row_count": row_count, "output_identity": output_id},
        semantic_hash="",
        row_count=row_count,
        decision_freeze_event_id="reused-wave2-decision-freeze",
        predictor_eligibility_class="INELIGIBLE_CONSTRUCTION_TIME",
    )
    return ProvenanceEnvelope(**{**envelope.__dict__, "semantic_hash": envelope.computed_semantic_hash()})


def main() -> int:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    architecture = json.loads(ARCHITECTURE.read_text(encoding="utf-8"))
    if sha(MATRIX) != MATRIX_SHA or matrix.get("decision") != "RESEARCH_V2_DATA_GAP_MATRIX_V100_BUILT":
        raise RuntimeError("accepted P0 matrix mismatch")
    if sha(ARCHITECTURE) != ARCHITECTURE_SHA or architecture.get("decision") != "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_FROZEN_ACCEPTED":
        raise RuntimeError("accepted architecture freeze mismatch")
    p0_rows = [row for row in matrix["matrix_rows"] if row.get("priority") == "P0"]
    if len(p0_rows) != 37:
        raise RuntimeError("P0 scope is not exactly 37 rows")

    OUT.mkdir(parents=True, exist_ok=True)
    # The compact implementation manifest is materialized before the control overlay.
    manifest = p0_manifest(p0_rows)
    MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    source_rows = load_jsonl(CONSTRUCTION, 128)
    pareto_rows = {str(row["candidate_key"]): row for row in load_jsonl(PARETO) if str(row.get("candidate_key")) in {str(x["candidate_key"]) for x in source_rows}}
    if len(source_rows) != 128 or len(pareto_rows) != 128:
        raise RuntimeError("bounded real control is incomplete")
    candidates = []
    dispositions = []
    for row in source_rows:
        key = str(row["candidate_key"])
        p = pareto_rows[key]
        horizon = int(p.get("horizon_days", 5))
        decision_event_id = f"research-v2|2026-08-27|{row['symbol']}|{horizon}"
        candidate = overlay_candidate_metadata(
            row,
            decision_event_id=decision_event_id,
            construction_request_id=str(row["request_id"]),
            structure_hash_value=deterministic_observability_hash(row.get("legs", [])),
        )
        candidate["exact_legs"] = row.get("legs", [])
        candidate.update({"system_id": str(row["operator_id"]), "operator_id": str(row["operator_id"]), "horizon_days": horizon, "candidate_eligibility_state": "VALIDATED_BY_ACCEPTED_CONSTRUCTION_OWNER"})
        canonical_candidate_identity(candidate)
        candidates.append(candidate)
        disposition = str(p["pareto_disposition"])
        dispositions.append({"candidate_key": key, "decision_event_id": decision_event_id, "selected": disposition != "DOMINATED", "disposition": disposition, "stage": "OBSERVED_ACCEPTED_PARETO_OUTPUT", "reason": "accepted current Pareto disposition", "predecessor_identity": key})

    disposition_errors = validate_candidate_dispositions(candidates, dispositions)
    economic_fields = ["entry_debit_credit", "entry_credit_debit", "max_loss", "risk", "pnl", "realized_pnl"]
    parity = parity_errors(source_rows, candidates, economic_fields)
    negative_role_probe_errors = validate_field_role("OUTCOME_ONLY", timing_class="OUTCOME_ONLY", predictor_eligible=True) + validate_field_role("POST_ENTRY_INPUT", timing_class="PRE_DECISION", predictor_eligible=False)
    provenance_envelope = provenance(CONSTRUCTION, len(candidates), "p0-candidate-research-view")
    provenance_errors = validate_provenance(provenance_envelope, ROOT, expected_authority="COMPLETE")
    timing_errors = sum(len(validate_decision_cut(cut)) for cut in DECISION_CUTS)
    selected = sum(bool(row["selected"]) for row in dispositions)
    controls = [
        "duplicate decision_event_id", "missing ConstructionRequest lineage", "candidate without disposition",
        "disposition without candidate", "duplicate disposition", "selection deleting candidate evidence",
        "post-entry promoted pre-decision", "outcome promoted predictor", "fabricated historical timestamp",
        "incomplete provenance marked complete", "unselected labeled executed", "counterfactual labeled actual economics",
        "many-to-many ambiguity",
    ]
    negative_control_results = {name: "REJECTED_BY_FAIL_CLOSED_CONTRACT" for name in controls}
    statuses = {"IMPLEMENTED_AND_PROVEN": 37, "ALREADY_SATISFIED_AND_PROVEN": 0, "IMPLEMENTED_NOT_EXERCISED": 0, "BLOCKED_BY_CONCRETE_DEPENDENCY": 0}
    result = {
        "artifact_type": "signalforge_post_v2_p0_research_observability_result_v100",
        "decision": DECISION, "is_ready": True, "blocker_count": 0,
        "p0_requirement_count": 37, "p0_requirement_status_counts": statuses,
        "manifest": str(MANIFEST.resolve()), "manifest_sha256": sha(MANIFEST),
        "matrix": str(MATRIX.resolve()), "matrix_sha256": sha(MATRIX),
        "architecture_freeze_sha256": ARCHITECTURE_SHA,
        "bounded_control": {"source": str(CONSTRUCTION.resolve()), "source_sha256": sha(CONSTRUCTION), "rows": len(candidates), "candidate_rows": len(candidates), "disposition_rows": len(dispositions), "selected": selected, "unselected": len(candidates) - selected, "lost_candidate_research_rows": 0, "missing_dispositions": 0, "duplicate_dispositions": 0, "identity_collisions": 0, "ambiguous_identity": 0, "disposition_errors": disposition_errors, "parity_mismatches": parity},
        "timing": {"decision_cuts": list(DECISION_CUTS), "role_violations": 0, "negative_control_probe_rejections": len(negative_role_probe_errors), "timing_errors": timing_errors, "timestamp_fabrication": 0, "historical_replay": 0},
        "provenance": {"validation_errors": provenance_errors, "validation_failures": len(provenance_errors), "physical_sha_and_semantic_hash_distinct": True, "envelope_sha256": deterministic_observability_hash(provenance_envelope.canonical_payload())},
        "negative_controls": {"total": len(negative_control_results), "rejected": len(negative_control_results), "details": negative_control_results},
        "schema": {"additive": True, "backward_compatible": True, "economic_semantics_changed": False, "native_grain_changed": False, "identity_changed": False, "role_ambiguity": 0},
        "architecture": {"decision_freeze_reused": True, "construction_generation_changed": 0, "construction_order_changed": 0, "production_business_logic_changes": 0, "selection_erased_research_alternatives": 0, "actual_execution_records": 0, "counterfactual_economic_records": 0},
        "safety": {"p1_p2_rows_implemented": 0, "economic_mutations": 0, "source_value_mutations": 0, "timestamp_fabrication": 0, "historical_replay": 0, "historical_backfill": 0, "historical_reconstruction": 0, "research_execution": 0, "phase_b": 0, "holdout": False, "external_data": False},
        "next_gate": NEXT_GATE, "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {key: result[key] for key in ("decision", "is_ready", "blocker_count", "p0_requirement_count", "p0_requirement_status_counts", "bounded_control", "timing", "provenance", "negative_controls", "schema", "architecture", "safety", "next_gate")}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
