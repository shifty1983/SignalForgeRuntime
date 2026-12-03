"""Freeze the Research V2 implementation plan without implementing it."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
MATRIX_DIR = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100"
OUT_DIR = ROOT / "artifacts/current_run/412_review_research_v2_data_gap_matrix_and_freeze_implementation_plan_v100"
MATRIX_PATH = MATRIX_DIR / "research_v2_data_gap_matrix_v100.json"
CONTRACT_RESULT = ROOT / "artifacts/current_run/410_design_research_v2_identity_and_evidence_contract_v100/result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "RESEARCH_V2_IMPLEMENTATION_PLAN_V100_FROZEN_ACCEPTED"
NEXT_GATE = "EXECUTE_RESEARCH_V2_WAVE0_CONTRACT_INFRASTRUCTURE_CANARY_V100"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def wave_for(row: dict) -> int:
    family = row["field_family"]
    if family in {"Timing", "Provenance", "Semantic Hash"}:
        return 0
    if row["priority"] == "P0_IDENTITY_BLOCKER":
        return 1
    if family == "Path":
        return 5
    if family == "Opportunity":
        return 6
    if row["remediation_class"] == "PERSISTENCE_ONLY":
        return 4
    if row["remediation_class"] == "NEW_PRODUCER_REQUIRED":
        return 9
    if row["priority"] == "P2_EXPLANATORY_ENHANCEMENT":
        return 8
    return 7


def research_group(row: dict) -> str:
    text = " ".join(row.get("notes", [])) + " " + row.get("required_by_research_stage", "")
    for label in ("V2-B Forecast", "V2-C Monetization", "V2-D Decision quality", "V2-E Post-entry state"):
        if label.split()[0] in text or label in text:
            return label
    family = row["field_family"]
    return "shared infrastructure" if family in {"Identity", "Timing", "Provenance", "Semantic Hash"} else "shared infrastructure"


def owner_for(row: dict) -> str:
    owner = row.get("prospective_owner") or "shared V2 contract infrastructure owner"
    return owner


def build() -> dict:
    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
    rows = matrix["fields"]
    ids = [r["field_id"] for r in rows]
    assert len(rows) == 186 and len(set(ids)) == 186
    classes = Counter(r["remediation_class"] for r in rows)
    assert classes == Counter({"PERSISTENCE_ONLY": 117, "LINEAGE_BINDING_ONLY": 54, "NEW_PRODUCER_REQUIRED": 13, "SCHEMA_ONLY": 2})
    assert all(r.get("prospective_owner") for r in rows)
    assert all(r.get("required_by_research_stage") for r in rows)

    timing_requirements = {
        "timing_class_absent": sum(not r.get("timing_class") for r in rows),
        "event_timestamp_absent": len(rows),
        "availability_timestamp_absent": sum(not r.get("availability_timestamp_persisted") for r in rows),
        "availability_semantics_not_authoritative": len(rows),
    }
    timing_value_state = {
        "FIELD_VALUE_ABSENT": sum(r["historical_status"] == "HISTORICALLY_IRRECOVERABLE" for r in rows),
        "FIELD_VALUE_PRESENT_BUT_V2_TIMING_METADATA_ABSENT": sum(r["historical_status"] != "HISTORICALLY_IRRECOVERABLE" for r in rows),
    }
    provenance_missing = {
        "producer": len(rows),
        "producer_version": len(rows),
        "schema_version": len(rows),
        "physical_sha": len(rows),
        "semantic_hash": len(rows),
        "source_path": len(rows),
        "source_sha": len(rows),
        "native_grain": len(rows),
        "row_count": len(rows),
        "decision_date_coverage": len(rows),
        "timing_metadata": len(rows),
        "predecessor_authority": len(rows),
    }
    provenance_authority_state = {
        "NO_SOURCE_AUTHORITY": sum(r["historical_status"] == "HISTORICALLY_IRRECOVERABLE" for r in rows),
        "EXISTING_AUTHORITY_NOT_YET_WRAPPED_IN_V2_PROVENANCE": sum(r["historical_status"] != "HISTORICALLY_IRRECOVERABLE" for r in rows),
    }

    grouped = defaultdict(list)
    for row in rows:
        grouped[(wave_for(row), row["priority"], row["remediation_class"], owner_for(row))].append(row["field_id"])
    tasks = []
    for index, ((wave, priority, remediation, owner), field_ids) in enumerate(sorted(grouped.items()), 1):
        task_id = f"V2-W{wave}-{index:02d}"
        tasks.append({
            "task_id": task_id,
            "wave": wave,
            "priority": priority,
            "field_ids": sorted(field_ids),
            "owner": owner,
            "files_modules": ["shared V2 identity/evidence envelope", owner],
            "dependency_tasks": [f"V2-W{wave - 1}-*" ] if wave else [],
            "acceptance_tests": ["identity preservation", "timing correctness", "lineage coverage", "provenance coverage", "semantic hash parity", "source-value parity", "no new future leakage"],
            "economic_mutation_allowed": False,
            "historical_backfill_requirement": "bounded only when explicitly required by the dependent research stage",
            "expected_artifact": f"wave_{wave}_task_{index:02d}_evidence.json",
            "next_task": f"V2-W{wave}-{index + 1:02d}" if index < len(grouped) else NEXT_GATE,
        })

    p0 = defaultdict(list)
    p1 = defaultdict(list)
    for row in rows:
        if row["priority"] == "P0_IDENTITY_BLOCKER":
            family = row["field_family"].lower().replace("/", "_")
            p0[family].append({"field": row["field_id"], "owner": owner_for(row), "source": row["historical_source"], "remediation_class": row["remediation_class"], "implementation_wave": wave_for(row), "dependent_stage": research_group(row)})
        elif row["priority"] == "P1_RESEARCH_BLOCKER":
            p1[research_group(row)].append(row["field_id"])

    persistence = defaultdict(list)
    lineage = defaultdict(list)
    schema = []
    new_producers = []
    for row in rows:
        if row["remediation_class"] == "PERSISTENCE_ONLY":
            persistence[owner_for(row)].append(row["field_id"])
        elif row["remediation_class"] == "LINEAGE_BINDING_ONLY":
            lineage[row["field_family"]].append({"field_id": row["field_id"], "upstream_identity": "predecessor canonical identity", "drop_seam": row["required_by_research_stage"], "downstream_artifact": row["native_grain"], "required_propagated_identity": row["field_id"]})
        elif row["remediation_class"] == "SCHEMA_ONLY":
            schema.append({"field_id": row["field_id"], "defect": row["notes"]})
        else:
            new_producers.append({"field_id": row["field_id"], "owner": owner_for(row), "inputs_already_exist": row["historical_status"] != "HISTORICALLY_IRRECOVERABLE", "external_data_needed": False, "classification": "EXPLANATORY_ENHANCEMENT", "research_stage": research_group(row)})

    identity_owners = {
        "decision_event_id": {"owner": "prospective decision-event owner", "mode": "GENERATED_HERE", "semantics": "deterministic semantic hash of decision date and canonical decision inputs"},
        "state_snapshot_id": {"owner": "State producer", "mode": "GENERATED_HERE", "semantics": "deterministic semantic hash of decision event and state snapshot"},
        "forecast_request_id": {"owner": "Forecast producer", "mode": "GENERATED_HERE", "semantics": "deterministic composite identity of decision event, underlying, and horizon"},
        "forecast_output_id": {"owner": "Forecast producer", "mode": "GENERATED_HERE", "semantics": "deterministic semantic hash of request and output payload"},
        "opportunity_request_id": {"owner": "Opportunity producer", "mode": "GENERATED_HERE", "semantics": "deterministic composite identity of inherited Forecast lineage and intent request"},
        "opportunity_output_id": {"owner": "Opportunity producer", "mode": "GENERATED_HERE", "semantics": "deterministic semantic hash of request and output payload"},
        "construction_request_id": {"owner": "bounded candidate generator", "mode": "GENERATED_HERE", "semantics": "deterministic composite identity of inherited Opportunity lineage and construction inputs"},
        "candidate_identity": {"owner": "bounded candidate generator", "mode": "GENERATED_HERE", "semantics": "canonical composite of inherited lineage, candidate key, system, operator, horizon, and structure hash"},
        "valuation_request_id": {"owner": "valuation producer", "mode": "GENERATED_HERE", "semantics": "deterministic composite identity of candidate identity and valuation request"},
        "execution_attempt_id": {"owner": "execution producer", "mode": "GENERATED_HERE", "semantics": "deterministic composite identity of candidate identity and execution observation"},
        "realized_path_id": {"owner": "outcome/path materializer", "mode": "GENERATED_HERE", "semantics": "deterministic composite identity of immutable candidate identity and path horizon"},
    }
    root_fixes = [
        {"root_fix": "shared V2 provenance envelope", "affected": [r["field_id"] for r in rows if r["field_family"] in {"Provenance", "Timing", "Semantic Hash"}], "count": sum(r["field_family"] in {"Provenance", "Timing", "Semantic Hash"} for r in rows)},
        {"root_fix": "canonical candidate identity propagation", "affected": [r["field_id"] for r in rows if r["field_family"] in {"Identity", "Construction", "Structure", "Valuation", "Execution"}], "count": sum(r["field_family"] in {"Identity", "Construction", "Structure", "Valuation", "Execution"} for r in rows)},
        {"root_fix": "immutable realized path identity", "affected": [r["field_id"] for r in rows if r["field_family"] in {"Path", "Outcome"}], "count": sum(r["field_family"] in {"Path", "Outcome"} for r in rows)},
        {"root_fix": "Opportunity intent lineage persistence", "affected": [r["field_id"] for r in rows if r["field_family"] == "Opportunity"], "count": sum(r["field_family"] == "Opportunity" for r in rows)},
    ]

    minimum = {}
    for stage in ["V2-B", "V2-C", "V2-D", "V2-E"]:
        minimum[stage] = {"required_waves": sorted({wave_for(r) for r in rows if stage in r.get("notes", []) or stage in r.get("required_by_research_stage", "")}), "required_fields": sorted(r["field_id"] for r in rows if stage in r.get("notes", []) or stage in r.get("required_by_research_stage", ""))}

    result = {
        "artifact_type": "signalforge_research_v2_implementation_plan_result_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "matrix_sha256": sha256(MATRIX_PATH),
        "contract_sha256": sha256(CONTRACT_RESULT),
        "field_count": len(rows),
        "field_remediation_counts": dict(classes),
        "timing_gap_counts": timing_requirements,
        "timing_value_state_counts": timing_value_state,
        "provenance_missing_component_counts": provenance_missing,
        "provenance_authority_state_counts": provenance_authority_state,
        "zero_economic_mutation_principle": "EXISTING ECONOMIC LOGIC MUST NOT BE CHANGED TO SATISFY V2 IDENTITY, LINEAGE, TIMING, OR PROVENANCE REQUIREMENTS.",
        "implementation_waves": [{"wave": i, "name": ["CONTRACT_INFRASTRUCTURE", "P0_IDENTITY_LINEAGE", "TIMING_PREDICTOR_ELIGIBILITY", "PROVENANCE_COMPLETION", "EXISTING_VALUE_PERSISTENCE", "PATH_OUTCOME_IDENTITY", "OPPORTUNITY_INTENT_PERSISTENCE", "REMAINING_P1_RESEARCH_BLOCKERS", "P2_EXPLANATORY_ENHANCEMENTS", "NEW_PRODUCERS"][i], "economic_mutation_allowed": False} for i in range(10)],
        "p0_by_family": dict(p0),
        "p1_by_research_group": {k: sorted(v) for k, v in p1.items()},
        "shared_root_fixes": root_fixes,
        "identity_owners": identity_owners,
        "minimum_research_requirements": minimum,
        "explicit_greeks_required_to_begin": {"V2-B": False, "V2-C": False, "V2-D": False, "V2-E": False},
        "persistence_only_by_owner": {k: sorted(v) for k, v in persistence.items()},
        "lineage_only_by_drop_family": {k: v for k, v in lineage.items()},
        "schema_only": schema,
        "new_producers": new_producers,
        "historical_backfill_policy": {"exact_replay_available": sorted(r["field_id"] for r in rows if r["historical_backfill_status"] == "REPLAYABLE"), "partial_replay": sorted(r["field_id"] for r in rows if "PARTIALLY" in r["historical_backfill_status"]), "impossible": sorted(r["field_id"] for r in rows if "IMPOSSIBLE" in r["historical_backfill_status"]), "unnecessary": "Do not backfill without an explicit dependent research need."},
        "wave_acceptance_contract": ["identity preservation", "timing correctness", "lineage coverage", "provenance coverage", "semantic hash parity", "source-value parity", "economic-value parity where applicable", "no new future leakage", "economic value changes = 0 for Waves 0-7"],
        "tasks": tasks,
        "task_count": len(tasks),
        "safety": {"source_producer_mutations": 0, "schema_mutations": 0, "replays": 0, "new_producer_creation": 0, "new_economics": False, "historical_reconstruction": False, "model_fitting": False, "phase_b_accesses": 0, "holdout_exposed": False, "production_economics_changed": False, "external_data": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = OUT_DIR / "research_v2_implementation_plan_manifest_v100.json"
    write_json(manifest, result)
    result_path = OUT_DIR / "result_v100.json"
    result["manifest_path"] = str(manifest)
    result["manifest_sha256"] = sha256(manifest)
    write_json(result_path, result)
    report = OUT_DIR / "research_v2_implementation_plan_v100.md"
    report.write_text("# Research V2 Implementation Plan\n\n" + json.dumps({k: result[k] for k in ["decision", "field_count", "field_remediation_counts", "timing_gap_counts", "provenance_missing_component_counts", "task_count", "next_gate", "safety"]}, indent=2) + "\n", encoding="utf-8")
    compact = {"artifact_type": result["artifact_type"], "decision": DECISION, "is_ready": True, "blocker_count": 0, "field_count": 186, "task_count": result["task_count"], "manifest_path": str(manifest), "manifest_sha256": result["manifest_sha256"], "result_path": str(result_path), "result_sha256": sha256(result_path), "next_gate": NEXT_GATE, "safety": result["safety"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text("Research V2 implementation plan frozen; no implementation, replay, economics, or producer creation executed.\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(build(), sort_keys=True))
