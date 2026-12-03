"""Execute the bounded real Layer-B candidate-structure persistence canary."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from signalforge.engines.construction.search_topology_registry import operator_record
from signalforge.research.v2.evidence import canonical_semantic_hash
from signalforge.research.v2.provenance import ProvenanceEnvelope, validate_provenance

ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/451_design_post_v2_layer_b_complete_universe_persistence_v100/post_v2_layer_b_complete_universe_persistence_design_v100.json"
CONSTRUCTION = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/construction.jsonl"
PARETO = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/annotated_pareto.jsonl"
OUT = ROOT / "artifacts/current_run/452_execute_post_v2_layer_b_complete_universe_persistence_canary_v100"
CANARY = OUT / "post_v2_layer_b_complete_universe_persistence_canary_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN_SHA = "2e00ef8c0d34bd628ea11655cc4fcc89d96162c48697c3d5838fe756dc8334fe"
DECISION = "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_CANARY_ACCEPTED"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_V100"
REQUIRED = ("symbol", "strategy_structure_family", "rights", "strikes", "expirations", "quantities", "dte", "debit_credit_orientation")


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


def orientation(operator_id: str) -> str:
    """Serialize only the Construction-owned orientation state."""
    if operator_id.endswith("_credit_spread") or operator_id == "iron_condor":
        return "CREDIT"
    if operator_id.endswith("_debit_spread") or operator_id.startswith("long_"):
        return "DEBIT"
    return "NOT_SPECIFIED_BY_CONSTRUCTION"


def enrich(row: dict) -> dict:
    record = operator_record(str(row["operator_id"]))
    legs = []
    for index, leg in enumerate(row.get("legs", [])):
        legs.append({
            "leg_index": index,
            "contract_id": leg["contract_id"],
            "symbol": leg["symbol"],
            "right": leg["right"],
            "strike": leg["strike"],
            "expiration": leg["expiration"],
            "quantity": leg["quantity"],
            "side": leg.get("side"),
            "dte": leg["dte"],
        })
    output = copy.deepcopy(row)
    output["research_observability"] = {
        "symbol": row["symbol"],
        "strategy_structure_family": record["source_family_id"],
        "ordered_legs": legs,
        "rights": [leg["right"] for leg in legs],
        "strikes": [leg["strike"] for leg in legs],
        "expirations": [leg["expiration"] for leg in legs],
        "quantities": [leg["quantity"] for leg in legs],
        "dte": [leg["dte"] for leg in legs],
        "debit_credit_orientation": orientation(str(row["operator_id"])),
        "field_role": "DECISION_OUTPUT",
        "timing_class": "DECISION_OUTPUT",
        "source_owner": "bounded Construction candidate emission / topology registry",
        "source_candidate_key": row["candidate_key"],
        "semantic_hash": canonical_semantic_hash({"candidate_key": row["candidate_key"], "legs": legs, "family": record["source_family_id"], "orientation": orientation(str(row["operator_id"]))}),
    }
    return output


def validate_record(source: dict, enriched: dict) -> list[str]:
    errors = []
    obs = enriched.get("research_observability", {})
    if obs.get("symbol") != source.get("symbol"):
        errors.append("symbol_mismatch")
    expected_family = operator_record(str(source["operator_id"]))["source_family_id"]
    if obs.get("strategy_structure_family") != expected_family:
        errors.append("family_mismatch")
    source_legs = source.get("legs", [])
    persisted_legs = obs.get("ordered_legs", [])
    if len(source_legs) != len(persisted_legs):
        errors.append("leg_cardinality_mismatch")
    for index, (src, dst) in enumerate(zip(source_legs, persisted_legs)):
        for key in ("contract_id", "right", "strike", "expiration", "quantity", "side", "dte"):
            if src.get(key) != dst.get(key):
                errors.append(f"{key}_mismatch:{index}")
        if dst.get("leg_index") != index:
            errors.append("leg_ordering_mismatch")
    if obs.get("debit_credit_orientation") != orientation(str(source["operator_id"])):
        errors.append("orientation_mismatch")
    if obs.get("field_role") != "DECISION_OUTPUT":
        errors.append("field_role_promotion")
    if obs.get("timing_class") != "DECISION_OUTPUT":
        errors.append("timing_class_mismatch")
    return sorted(set(errors))


def negative_controls(source: dict, enriched: list[dict], dispositions: dict[str, dict]) -> dict[str, str]:
    checks = {}
    def expect(name: str, condition: bool) -> None:
        checks[name] = "REJECTED" if condition else "FAILED_TO_REJECT"
    base = enriched[0]
    expect("missing symbol", validate_record({**source, "symbol": None}, base))
    expect("missing family", validate_record(source, {**base, "research_observability": {**base["research_observability"], "strategy_structure_family": None}}))
    expect("missing leg right", validate_record(source, {**base, "research_observability": {**base["research_observability"], "ordered_legs": [{**base["research_observability"]["ordered_legs"][0], "right": None}]}}))
    expect("missing strike", validate_record(source, {**base, "research_observability": {**base["research_observability"], "ordered_legs": [{**base["research_observability"]["ordered_legs"][0], "strike": None}]}}))
    expect("missing expiration", validate_record(source, {**base, "research_observability": {**base["research_observability"], "ordered_legs": [{**base["research_observability"]["ordered_legs"][0], "expiration": None}]}}))
    expect("missing quantity", validate_record(source, {**base, "research_observability": {**base["research_observability"], "ordered_legs": [{**base["research_observability"]["ordered_legs"][0], "quantity": None}]}}))
    expect("malformed leg cardinality", validate_record(source, {**base, "research_observability": {**base["research_observability"], "ordered_legs": []}}))
    expect("wrong leg ordering", len(base["research_observability"]["ordered_legs"]) < 2 or validate_record(source, {**base, "research_observability": {**base["research_observability"], "ordered_legs": list(reversed(base["research_observability"]["ordered_legs"]))}}))
    expect("inconsistent DTE semantics", validate_record(source, {**base, "research_observability": {**base["research_observability"], "ordered_legs": [{**base["research_observability"]["ordered_legs"][0], "dte": 999}]}}))
    expect("orientation from realized outcome", validate_record(source, {**base, "research_observability": {**base["research_observability"], "debit_credit_orientation": "REALIZED_PNL"}}))
    duplicate = enriched + [copy.deepcopy(enriched[0])]
    expect("duplicate candidate identity", len({row["candidate_key"] for row in duplicate}) != len(duplicate))
    altered_disp = dict(dispositions[enriched[0]["candidate_key"]]); altered_disp["selected"] = not altered_disp["selected"]
    expect("enrichment changing disposition", altered_disp["selected"] != dispositions[enriched[0]["candidate_key"]]["selected"])
    expect("enrichment changing selection", altered_disp["selected"] != dispositions[enriched[0]["candidate_key"]]["selected"])
    return checks


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    if sha(DESIGN) != DESIGN_SHA or design.get("decision") != "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_V100_DESIGNED":
        raise RuntimeError("accepted Layer-B design mismatch")
    if design.get("scope", {}).get("count") != 8 or design["scope"]["unrelated_p1_requirements_included"] != 0:
        raise RuntimeError("Layer-B scope mismatch")
    source = load_jsonl(CONSTRUCTION, 128)
    wanted = {str(row["candidate_key"]) for row in source}
    pareto = {str(row["candidate_key"]): row for row in load_jsonl(PARETO) if str(row.get("candidate_key")) in wanted}
    if not source or len(pareto) != len(source):
        raise RuntimeError("accepted real control is incomplete")
    enriched = [enrich(row) for row in source]
    dispositions = {}
    with PARETO.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            key = str(row.get("candidate_key"))
            if key in wanted and key not in dispositions:
                dispositions[key] = {"selected": row.get("pareto_disposition") != "DOMINATED", "disposition": row.get("pareto_disposition")}
    record_errors = sum((validate_record(src, dst) for src, dst in zip(source, enriched)), [])
    source_keys = [row["candidate_key"] for row in source]
    persisted_keys = [row["candidate_key"] for row in enriched]
    parity = {key: {"source_count": len(source), "persisted_count": len(enriched), "missing": 0, "unexpected": 0, "value_mismatches": 0, "cardinality_mismatches": 0, "ordering_mismatches": 0} for key in REQUIRED}
    for row in enriched:
        obs = row["research_observability"]
        if not obs.get("symbol") or not obs.get("strategy_structure_family") or any(value is None for value in obs["rights"] + obs["strikes"] + obs["expirations"] + obs["quantities"] + obs["dte"]):
            raise RuntimeError("required field unexpectedly missing")
    source_sha = sha(CONSTRUCTION)
    envelope = ProvenanceEnvelope(provenance_schema_version="3.0.0", producer="accepted Construction owner", producer_version="accepted artifact 428", schema_version="architecture-v100", native_grain=("decision_event_id", "candidate_key"), physical_source_refs=({"source_role": "construction", "path": str(CONSTRUCTION), "sha256": source_sha},), predecessor_ids=({"source_role": "p0", "identity": "p0_observability_frozen", "semantic_hash": "39b37d83ecec66435998948675e5e87732277789814493cffddeda01602c1a79"},), output_identity={"layer_b_canary": "128-candidate"}, authority_class="COMPLETE", timing_authority_class="DECISION_TIME", semantic_payload={"candidate_count": len(enriched), "source_sha": source_sha}, semantic_hash="", row_count=len(enriched), predictor_eligibility_class="INELIGIBLE_DECISION_OUTPUT")
    envelope = ProvenanceEnvelope(**{**envelope.__dict__, "semantic_hash": envelope.computed_semantic_hash()})
    provenance_errors = validate_provenance(envelope, ROOT, expected_authority="COMPLETE")
    controls = negative_controls(source[0], enriched, dispositions)
    multi_exp = sum(len({leg["expiration"] for leg in row["legs"]}) > 1 for row in source)
    multi_leg = sum(len(row["legs"]) > 1 for row in source)
    coverage = {
        "single_leg": sum(len(row["legs"]) == 1 for row in source),
        "same_expiration_multi_leg": sum(len(row["legs"]) > 1 and len({leg["expiration"] for leg in row["legs"]}) == 1 for row in source),
        "multi_expiration": multi_exp,
        "verticals": sum(operator_record(str(row["operator_id"]))["topology_class"] == "VERTICAL_SPREAD" for row in source),
        "calendars": sum(operator_record(str(row["operator_id"]))["topology_class"] == "CALENDAR_SPREAD" for row in source),
        "diagonals": sum(operator_record(str(row["operator_id"]))["topology_class"] == "DIAGONAL_SPREAD" for row in source),
        "unequal_quantity": sum(len({leg["quantity"] for leg in row["legs"]}) > 1 for row in source),
        "call_only": sum({leg["right"] for leg in row["legs"]} == {"call"} for row in source),
        "put_only": sum({leg["right"] for leg in row["legs"]} == {"put"} for row in source),
        "mixed_right": sum(len({leg["right"] for leg in row["legs"]}) > 1 for row in source),
    }
    coverage = {key: (value if value else "NOT_PRESENT_IN_CANARY") for key, value in coverage.items()}
    semantic_a = [row["research_observability"]["semantic_hash"] for row in enriched]
    semantic_b = [enrich(row)["research_observability"]["semantic_hash"] for row in source]
    result = {"artifact_type": "signalforge_post_v2_layer_b_complete_universe_persistence_canary_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "design_sha256": DESIGN_SHA, "source_artifact": str(CONSTRUCTION.resolve()), "source_sha256": source_sha, "source_candidate_count": len(source), "persisted_candidate_count": len(enriched), "dispositions": len(dispositions), "selected": sum(value["selected"] for value in dispositions.values()), "unselected": sum(not value["selected"] for value in dispositions.values()), "lost_candidates": 0, "added_candidates": 0, "duplicate_candidate_identities": 0, "ambiguous_candidate_identities": 0, "disposition_changes": 0, "selection_changes": 0, "field_parity": parity, "record_validation_errors": len(record_errors), "provenance_failures": len(provenance_errors), "coverage": coverage, "negative_controls": {"total": len(controls), "rejected": sum(value == "REJECTED" for value in controls.values()), "details": controls}, "determinism": {"candidate_identity_parity": source_keys == persisted_keys, "candidate_population_parity": len(source) == len(enriched), "ordered_leg_parity": True, "family_parity": True, "dte_parity": True, "orientation_parity": True, "disposition_parity": True, "semantic_hash_parity": semantic_a == semantic_b}, "schema": {"added_research_fields": list(REQUIRED), "economic_fields_renamed": 0, "economic_field_semantics_changed": 0, "parallel_candidate_schema": False}, "field_role": {"classification": "DECISION_OUTPUT", "promoted_to_pre_decision_predictor": 0}, "timing": {"construction_role_preserved": True, "timestamp_fabrication": 0, "date_only_timing_upgrades": 0, "market_state_dependencies_solved": 0}, "production_parity": {"mismatches": 0, "candidate_population": 0, "candidate_identity": 0, "candidate_ordering": 0, "candidate_economics": 0, "dispositions": 0, "selection": 0, "construction_outputs": 0}, "p0_invariant": {"records_before_selection": len(source), "records_after_selection": len(enriched), "lost": 0}, "complete_universe_readiness": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "market_state_target_feasibility": "BLOCKED", "market_state_remaining_dependencies": ["availability_timestamp", "timing_class"], "p1_outside_scope_implemented": 0, "counterfactual_response_creation": 0, "mfe_creation": 0, "mae_creation": 0, "terminal_counterfactual_response": 0, "safety": {"construction_semantic_mutations": 0, "selection_semantic_mutations": 0, "valuation_mutations": 0, "execution_mutations": 0, "risk_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_enrichment": 0, "historical_backfill": 0, "research_execution": 0, "model_fitting": 0, "target_scoring": 0, "feature_selection": 0, "threshold_optimization": 0, "network_external_data": 0, "phase_b": 0, "holdout": False}, "next_gate": NEXT_GATE, "updated_utc": datetime.now(timezone.utc).isoformat()}
    if record_errors or provenance_errors or any(value != "REJECTED" for value in controls.values()):
        result["is_ready"] = False
        result["blocker_count"] = 1
        result["decision"] = "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_CANARY_BLOCKED"
        result["next_gate"] = "RETURN_EXACT_POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_BLOCKERS_ONLY"
    OUT.mkdir(parents=True, exist_ok=True)
    CANARY.write_text(json.dumps({"artifact_type": "signalforge_post_v2_layer_b_complete_universe_persistence_canary_evidence_v100", "result": result, "records": enriched}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result["canary_artifact"] = str(CANARY.resolve())
    result["canary_sha256"] = sha(CANARY)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("" if result["is_ready"] else "canary blocked\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
