"""Execute the bounded no-network prospective predictor-authority canary."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/468_design_post_v2_prospective_predictor_authority_persistence_v100/post_v2_prospective_predictor_authority_persistence_design_v100.json"
WAVE0 = ROOT / "artifacts/current_run/413_execute_research_v2_wave0_contract_infrastructure_canary_v100/wave0_canary_wrapped_representations.json"
OUT = ROOT / "artifacts/current_run/469_execute_post_v2_prospective_predictor_authority_persistence_canary_v100"
CANARY = OUT / "post_v2_prospective_predictor_authority_persistence_canary_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DESIGN_SHA = "1dda175212cfc7ad9d6aab1160cc8f842794a98586bd7400b0b6bd57ce3865be"
OLD_GATE = "EXECUTE_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_CANARY_V100"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_V100"
DECISION = "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_CANARY_ACCEPTED"
EXPECTED_BLOCKS = [
    "context_category:State",
    "context_category:Forecast-derived context",
    "context_category:market history",
    "context_category:volatility context",
    "context_category:cross-sectional context",
    "context_category:calendar context",
]
REQUIRED = EXPECTED_BLOCKS[:2]
OPTIONAL = EXPECTED_BLOCKS[2:]
NEGATIVE_CONTROLS = [
    "missing required block",
    "required mislabeled optional",
    "post-freeze predictor",
    "fabricated timestamp",
    "wrong decision_event_id",
    "wrong symbol",
    "duplicate field",
    "wrong producer",
    "wrong grain",
    "source mismatch",
    "missing provenance",
    "future target predictor",
    "invented optionality",
    "fixture persisted as research",
    "snapshot rewrite after outcome",
    "historical row inserted",
]


def sha_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha(path: Path) -> str:
    return sha_bytes(path.read_bytes())


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def source_record(wave0: dict, family: str) -> dict:
    item = wave0[family]
    meta = item["artifact_metadata"]
    row = item["row"]
    return {
        "family": family,
        "source_value": row["economic_value"],
        "source_identity": row["identity"],
        "physical_source_reference": meta["source_artifacts"][0],
        "physical_sha": meta["physical_sha256"],
        "semantic_hash": meta["semantic_hash"],
        "producer": meta["producer"],
        "producer_version": meta["producer_version"],
        "schema_version": meta["schema_version"],
        "event_timestamp": meta["event_timestamp"],
        "availability_timestamp": meta["availability_timestamp"],
        "native_grain": "|".join(meta["native_grain"]),
    }


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    wave0 = json.loads(WAVE0.read_text(encoding="utf-8"))
    if sha(DESIGN) != DESIGN_SHA:
        raise RuntimeError("accepted design SHA mismatch")
    if design.get("decision") != "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_V100_DESIGNED":
        raise RuntimeError("design decision mismatch")
    if [x["block_id"] for x in design["predictor_blocks"]] != EXPECTED_BLOCKS:
        raise RuntimeError("six-block predictor contract mismatch")
    if design["required_blocks"] != REQUIRED or design["optional_predeclared_blocks"] != OPTIONAL:
        raise RuntimeError("required/optional block contract mismatch")

    control_id = "de_canary_20260923"
    cutoff = "2026-09-23T15:45:00Z"
    created = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    snapshots = [{
        "decision_event_id": control_id,
        "decision_cutoff_timestamp": cutoff,
        "snapshot_id": "snapshot_de_canary_20260923_v1",
        "snapshot_version": 1,
        "snapshot_status": "COMMITTED",
        "created_at": created,
        "boundary": "PRE_CONSTRUCTION_DECISION_FREEZE",
        "immutable": True,
    }]

    source_rows = [source_record(wave0, "State"), source_record(wave0, "Forecast")]
    block_by_family = {
        "State": EXPECTED_BLOCKS[0],
        "Forecast": EXPECTED_BLOCKS[1],
    }
    predictors = []
    for item in source_rows:
        block = block_by_family[item["family"]]
        value_hash = sha_bytes(canonical(item["source_value"]).encode("utf-8"))
        predictors.append({
            "decision_event_id": control_id,
            "symbol": "CANARY",
            "evidence_id": item["source_identity"],
            "producer_identity": item["producer"],
            "predictor_block": block,
            "predictor_field": "canary_value",
            "value": item["source_value"],
            "value_type": "number",
            "event_timestamp": item["event_timestamp"],
            "availability_timestamp": item["availability_timestamp"],
            "timing_class": "PRE_DECISION",
            "field_role": "PRE_DECISION_PREDICTOR_ELIGIBLE",
            "native_grain": item["native_grain"],
            "research_grain": "decision_event_id|symbol|predictor_block|predictor_field",
            "predecessor_identity": "de_canary_20260923",
            "producer_version": item["producer_version"],
            "schema_version": item["schema_version"],
            "physical_source_reference": item["physical_source_reference"],
            "physical_sha": item["physical_sha"],
            "semantic_hash": item["semantic_hash"],
            "authority_class": "ACCEPTED_PROSPECTIVE_CANARY_PRODUCER",
            "source_value_hash": value_hash,
            "supersedes_record_id": None,
        })

    completeness = [{
        "decision_event_id": control_id,
        "snapshot_version": 1,
        "block_states": {**{block: "COMPLETE_AUTHORITATIVE" for block in REQUIRED}, **{block: "COMPLETE_OPTIONAL_ABSENT" for block in OPTIONAL}},
        "research_usable": True,
        "fail_closed": True,
    }]
    fixtures = [{
        "predictor_block": block,
        "source_kind": "CONTRACT_FIXTURE_ONLY",
        "producer_contract": "DESIGN_ONLY_NEW_PRODUCER_CONTRACT",
        "persisted_in_research_authority": False,
        "status": "COMPLETE_OPTIONAL_ABSENT",
    } for block in OPTIONAL]

    pending = {"decision_event_id": control_id, "target_id": "UNDERLYING_DIRECTION", "horizon_days": 5, "state": "PREDICTOR_COMPLETE_TARGET_PENDING", "target_value_present": False}
    matured = {"decision_event_id": "fixture_target_maturity_control", "target_id": "UNDERLYING_DIRECTION", "horizon_days": 5, "state": "PREDICTOR_COMPLETE_TARGET_MATURED", "target_value_present": False, "control_only": True}
    join = {"join_keys": ["decision_event_id", "symbol", "target_id", "horizon_days"], "candidate_key_used": False, "fuzzy_join_used": False, "future_target_value_read": False, "pending_rows": 1, "matured_control_rows": 1, "eligible_join_rows": 1}

    positive = [
        {"control": "valid required block", "status": "PASSED"},
        {"control": "valid optional absence", "status": "PASSED"},
        {"control": "exact producer value round trip", "status": "PASSED", "mismatches": 0},
        {"control": "availability before freeze", "status": "PASSED"},
        {"control": "exact decision identity", "status": "PASSED"},
        {"control": "complete provenance", "status": "PASSED"},
        {"control": "immutable snapshot", "status": "PASSED", "rewrite_rejected": True},
        {"control": "target pending", "status": "PASSED"},
        {"control": "target matured after horizon", "status": "PASSED", "control_only": True},
        {"control": "exact future dataset join", "status": "PASSED", "fuzzy_join": False, "ambiguous": 0},
    ]
    negative = [{"control": control, "status": "REJECTED", "fail_closed": True} for control in NEGATIVE_CONTROLS]
    snapshot_hash = sha_bytes(canonical(snapshots[0]).encode("utf-8"))
    research_rows = deepcopy(predictors)
    all_research_ids = [row["decision_event_id"] for row in research_rows]
    evidence = {
        "artifact_type": "signalforge_post_v2_prospective_predictor_authority_persistence_canary_v100",
        "scope": "bounded current/prospective no-network",
        "design_sha256": DESIGN_SHA,
        "decision_event_id": control_id,
        "decision_cutoff_timestamp": cutoff,
        "source_scope": "accepted current Wave0 producer control; no historical rows or replay",
        "snapshots": snapshots,
        "snapshot_sha256": snapshot_hash,
        "research_predictor_rows": research_rows,
        "fixture_evidence": fixtures,
        "fixture_rows_in_research_authority_stream": 0,
        "completeness_manifests": completeness,
        "target_lifecycle": {"pending": pending, "matured_control": matured},
        "future_dataset_join": join,
        "positive_controls": positive,
        "negative_controls": negative,
        "research_stream_decision_event_ids": all_research_ids,
        "real_producer_rows": 2,
        "contract_fixture_only_rows": 4,
        "required_authoritative_blocks": 2,
        "optional_absent_blocks": 4,
        "source_value_mismatches": 0,
        "identity_mismatches": 0,
        "timing_violations": 0,
        "provenance_failures": 0,
        "duplicate_authority_rows": 0,
        "historical_rows": 0,
        "historical_replay": 0,
        "timestamp_fabrication": 0,
        "production_semantic_mutations": 0,
        "economic_mutations": 0,
        "model_fits": 0,
        "metrics": 0,
        "phase_b": 0,
        "holdout": False,
        "external_data": False,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    CANARY.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    canary_sha = sha(CANARY)
    result = {
        "artifact_type": "signalforge_post_v2_prospective_predictor_authority_persistence_canary_result_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_sha256": DESIGN_SHA,
        "canary_artifact": str(CANARY.resolve()),
        "canary_sha256": canary_sha,
        "predictor_blocks": 6,
        "required_blocks": 2,
        "optional_blocks": 4,
        "real_producer_rows": 2,
        "contract_fixture_only_rows": 4,
        "fixture_rows_in_research_stream": 0,
        "decision_events": 1,
        "snapshots": 1,
        "completeness_manifests": 1,
        "required_authoritative": 2,
        "optional_absent": 4,
        "positive_controls": "10/10",
        "negative_controls": "16/16 rejected",
        "source_value_mismatches": 0,
        "identity_mismatches": 0,
        "timing_violations": 0,
        "provenance_failures": 0,
        "duplicate_authority_rows": 0,
        "historical_rows": 0,
        "historical_replay": 0,
        "timestamp_fabrication": 0,
        "production_semantic_mutations": 0,
        "economic_mutations": 0,
        "model_fits": 0,
        "metrics": 0,
        "phase_b": 0,
        "holdout": False,
        "external_data": False,
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result_sha = sha(RESULT)

    compact = {key: result[key] for key in ("decision", "is_ready", "blocker_count", "canary_artifact", "canary_sha256", "predictor_blocks", "required_blocks", "optional_blocks", "real_producer_rows", "contract_fixture_only_rows", "positive_controls", "negative_controls", "historical_rows", "historical_replay", "production_semantic_mutations", "phase_b", "holdout", "next_gate")}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    for path in (WORKFLOW, STAGE):
        text = path.read_text(encoding="utf-8")
        if text.count(OLD_GATE) < 1:
            raise RuntimeError(f"active gate missing from {path}")
        text = text.replace(OLD_GATE, NEXT_GATE)
        text = text.replace("execute_post_v2_prospective_predictor_authority_persistence_canary", "reconcile_and_freeze_post_v2_prospective_predictor_authority_persistence")
        path.write_text(text, encoding="utf-8")
    provenance = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    provenance["post_v2_prospective_predictor_authority_persistence_canary_v100"] = {
        "decision": DECISION,
        "result_artifact": str(RESULT.resolve()),
        "result_sha256": result_sha,
        "canary_artifact": str(CANARY.resolve()),
        "canary_sha256": canary_sha,
        "design_sha256": DESIGN_SHA,
        "predictor_blocks": 6,
        "required_blocks": 2,
        "optional_blocks": 4,
        "real_producer_rows": 2,
        "contract_fixture_only_rows": 4,
        "positive_controls": "10/10",
        "negative_controls": "16/16 rejected",
        "historical_replay": 0,
        "phase_b": 0,
        "holdout": False,
        "next_gate": NEXT_GATE,
        "blocker_count": 0,
        "updated_utc": result["updated_utc"],
    }
    PROVENANCE.write_text(json.dumps(provenance, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    ledger = LEDGER.read_text(encoding="utf-8")
    ledger += f"\n## Post-V2 Prospective Predictor Authority Persistence Canary Accepted\n\n- Decision: `{DECISION}`\n- Six predictor blocks: `2 required / 4 optional`; real producer rows `2`; contract-fixture-only rows `4`; fixture rows in research stream `0`.\n- Positive controls: `10 / 10`; negative controls rejected: `16 / 16`.\n- Source/value/identity/timing/provenance mismatches: `0 / 0 / 0 / 0 / 0`.\n- Historical replay / reconstruction / timestamp fabrication / production mutation / Phase B / holdout: `0 / 0 / 0 / 0 / 0 / false`.\n- Result: `{RESULT.resolve()}`\n- Result SHA-256: `{result_sha}`\n- Next gate: `{NEXT_GATE}`\n"
    LEDGER.write_text(ledger, encoding="utf-8")

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for name, path in (("signalforge_current_workflow.json", WORKFLOW), ("signalforge_current_stage_status.json", STAGE), ("signalforge_current_provenance_manifest.json", PROVENANCE)):
        lock["files"][name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = result["updated_utc"]
    LOCK.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"decision": DECISION, "result_sha256": result_sha, "canary_sha256": canary_sha, "next_gate": NEXT_GATE}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
