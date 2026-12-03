"""Reconcile and freeze prospective predictor-authority persistence."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/468_design_post_v2_prospective_predictor_authority_persistence_v100/post_v2_prospective_predictor_authority_persistence_design_v100.json"
DESIGN_RESULT = ROOT / "artifacts/current_run/468_design_post_v2_prospective_predictor_authority_persistence_v100/result_v100.json"
CANARY = ROOT / "artifacts/current_run/469_execute_post_v2_prospective_predictor_authority_persistence_canary_v100/post_v2_prospective_predictor_authority_persistence_canary_v100.json"
CANARY_RESULT = ROOT / "artifacts/current_run/469_execute_post_v2_prospective_predictor_authority_persistence_canary_v100/result_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
DEPENDENCY = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_implementation_dependency_manifest_v100.json"
TIMING = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/470_reconcile_and_freeze_post_v2_prospective_predictor_authority_persistence_v100"
FROZEN = OUT / "post_v2_prospective_predictor_authority_persistence_frozen_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DESIGN_SHA = "1dda175212cfc7ad9d6aab1160cc8f842794a98586bd7400b0b6bd57ce3865be"
CANARY_SHA = "7be26789e475002734ff247b6457227c516ad424eeb565a4e413509fe636ee0d"
CANARY_RESULT_SHA = "2055165e6963c90573c222dcbce4e75c8fea12b3f9dee516f3b905d1f4625415"
TIMING_SHA = "cbf61ee3aaa18dd25bfa45fd67c3dcc2ae8246059a77806fac97f7fc2b2def85"
OLD_GATE = "RECONCILE_AND_FREEZE_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_V100"
ACTIVE_OLD_GATE = "EXECUTE_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_CANARY_V100"
NEXT_GATE = "DESIGN_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_ACTIVATION_V100"
OLD_SUBSTAGE = "reconcile_and_freeze_post_v2_prospective_predictor_authority_persistence"
ACTIVE_OLD_SUBSTAGE = "execute_post_v2_prospective_predictor_authority_persistence_canary"
NEXT_SUBSTAGE = "design_post_v2_prospective_predictor_authority_persistence_activation"
DECISION = "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED"
KEY = "research_v2_prospective_predictor_authority_persistence_frozen_v100"
BLOCKS = [
    "context_category:State",
    "context_category:Forecast-derived context",
    "context_category:market history",
    "context_category:volatility context",
    "context_category:cross-sectional context",
    "context_category:calendar context",
]
REQUIRED = BLOCKS[:2]
OPTIONAL = BLOCKS[2:]
TARGETS = [
    "UNDERLYING_DIRECTION",
    "UNDERLYING_RETURN_MAGNITUDE",
    "UNDERLYING_REALIZED_VOLATILITY",
    "UNDERLYING_ADVERSE_EXCURSION",
    "UNDERLYING_REALIZED_VARIANCE",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, field: str, old: str, new: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"{re.escape(old)}"'
    updated, count = re.subn(pattern, rf'\1"{new}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"missing workflow field {field}={old}")
    return updated


def append_object(text: str, key: str, entry: dict) -> str:
    if f'"{key}"' in text:
        raise RuntimeError(f"workflow entry already exists: {key}")
    pos = text.rfind("}")
    prefix = text[:pos].rstrip()
    if not prefix.endswith(","):
        prefix += ","
    return prefix + "\n  " + json.dumps(key) + ": " + json.dumps(entry, indent=2).replace("\n", "\n  ") + "\n" + text[pos:]


def require_file_hash(path: Path, expected: str) -> None:
    actual = sha(path)
    if actual.lower() != expected.lower():
        raise RuntimeError(f"SHA mismatch for {path}: {actual} != {expected}")


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    design_result = json.loads(DESIGN_RESULT.read_text(encoding="utf-8"))
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    canary_result = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    dependency = json.loads(DEPENDENCY.read_text(encoding="utf-8"))
    timing = json.loads(TIMING.read_text(encoding="utf-8"))
    architecture = json.loads(ARCHITECTURE.read_text(encoding="utf-8"))
    workflow_contract = json.loads((ROOT / "workflow/current/workflow_contract.json").read_text(encoding="utf-8"))
    current_manifest = json.loads(PROVENANCE.read_text(encoding="utf-8"))

    require_file_hash(DESIGN, DESIGN_SHA)
    require_file_hash(CANARY, CANARY_SHA)
    require_file_hash(CANARY_RESULT, CANARY_RESULT_SHA)
    require_file_hash(TIMING, TIMING_SHA)
    if design_result.get("decision") != "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_V100_DESIGNED" or design_result.get("blocker_count") != 0:
        raise RuntimeError("design predecessor not accepted")
    if canary_result.get("decision") != "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_CANARY_ACCEPTED" or canary_result.get("blocker_count") != 0:
        raise RuntimeError("canary predecessor not accepted")
    if canary_result.get("design_sha256") != DESIGN_SHA:
        raise RuntimeError("canary design binding mismatch")
    if design.get("predictor_blocks") and [item["block_id"] for item in design["predictor_blocks"]] != BLOCKS:
        raise RuntimeError("exact six-block accounting mismatch")
    if design.get("required_blocks") != REQUIRED or design.get("optional_predeclared_blocks") != OPTIONAL:
        raise RuntimeError("required/optional accounting mismatch")
    if canary_result.get("predictor_blocks") != 6 or canary_result.get("required_blocks") != 2 or canary_result.get("optional_blocks") != 4:
        raise RuntimeError("canary block counts mismatch")
    if canary_result.get("real_producer_rows") != 2 or canary_result.get("contract_fixture_only_rows") != 4 or canary_result.get("fixture_rows_in_research_stream") != 0:
        raise RuntimeError("real/fixture isolation mismatch")
    if canary_result.get("positive_controls") != "10/10" or canary_result.get("negative_controls") != "16/16 rejected":
        raise RuntimeError("control suite mismatch")
    if any(canary_result.get(key) for key in ("historical_rows", "historical_replay", "production_semantic_mutations", "economic_mutations", "model_fits", "metrics", "phase_b")) or canary_result.get("holdout") is not False or canary_result.get("external_data") is not False:
        raise RuntimeError("canary safety mismatch")
    if timing.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED":
        raise RuntimeError("timing authority decision mismatch")
    if architecture.get("decision") != "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_FROZEN_ACCEPTED":
        raise RuntimeError("architecture decision mismatch")
    if dependency.get("historical_backfill_policy") != "NO_AUTOMATIC_HISTORICAL_BACKFILL":
        raise RuntimeError("historical backfill policy mismatch")
    if matrix.get("decision") != "RESEARCH_V2_DATA_GAP_MATRIX_V100_BUILT" or matrix.get("unclassified_requirements") != 0 or matrix.get("duplicate_requirement_keys") != 0:
        raise RuntimeError("data-gap matrix accounting mismatch")
    if not workflow_contract or not current_manifest:
        raise RuntimeError("workflow contract/current manifest unavailable")

    by_id = {item["block_id"]: item for item in design["predictor_blocks"]}
    new_producers = [by_id[block] for block in OPTIONAL]
    persistence_only = [by_id[block] for block in REQUIRED]
    manifest_states = design["research_schema"]["completeness_manifest"]["block_states"]
    first_event = {"decision_event_id": "NONE", "reason": "accepted canary did not declare a first fully authoritative prospective event; fixture evidence cannot establish one", "fixture_derived": False}
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    frozen = {
        "artifact_type": "signalforge_post_v2_prospective_predictor_authority_persistence_frozen_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "authoritative_design": {"path": str(DESIGN.resolve()), "sha256": DESIGN_SHA},
        "authoritative_canary": {"path": str(CANARY.resolve()), "sha256": CANARY_SHA},
        "authoritative_canary_result": {"path": str(CANARY_RESULT.resolve()), "sha256": CANARY_RESULT_SHA},
        "timing_authority": {"path": str(TIMING.resolve()), "sha256": TIMING_SHA, "decision": timing["decision"]},
        "architecture": {"path": str(ARCHITECTURE.resolve()), "sha256": sha(ARCHITECTURE)},
        "predictor_blocks": BLOCKS,
        "required_core": {"count": 2, "block_ids": REQUIRED, "contracts": persistence_only, "semantic_recomputation": "PROHIBITED", "alternate_producer": "PROHIBITED", "source_value_mismatch": "PROHIBITED"},
        "optional_predeclared": {"count": 4, "block_ids": OPTIONAL, "contracts": new_producers, "absence_state": "COMPLETE_OPTIONAL_ABSENT", "invalid_states": ["REQUIRED_FIELD_MISSING", "TIMING_INSUFFICIENT", "PROVENANCE_INCOMPLETE", "PRODUCER_NOT_AVAILABLE", "INVALID_IDENTITY"], "runtime_created_optionality": "PROHIBITED"},
        "producer_contracts": {"new_producer_count": 4, "new_producers": new_producers, "persistence_only_count": 2, "persistence_only": persistence_only, "production_business_logic_changes": 0},
        "source_value_parity": {"proof": "10/10 canary controls accepted", "mismatches": 0, "checks": ["field identity", "value", "native grain", "research grain", "producer identity", "semantic hash"], "proxy_substitution": 0},
        "timing": {"frozen_authority": "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED", "decision_freeze": "PRE_CONSTRUCTION_DECISION_FREEZE", "eligibility": design["decision_freeze"]["eligibility"], "unknown_timing": "ineligible", "equal_timestamp_rule": "explicit causal authority required"},
        "snapshot": {"schema": design["research_schema"]["snapshot"], "one_per_decision_event": True, "immutable_after_commit": True, "correction": "explicit supersession/version lineage only", "duplicate_canonical_snapshot": "PROHIBITED", "accepted_count": 1},
        "completeness_manifest": {"schema": design["research_schema"]["completeness_manifest"], "all_blocks_accounted": True, "required_core_distinguished": True, "optional_absence_permitted_only_by_contract": True, "silent_missing_block": "PROHIBITED", "unclassified_block": "PROHIBITED", "accepted_count": 1},
        "append_only_authority": {"prior_events_overwritten": "PROHIBITED", "silent_mutation": "PROHIBITED", "duplicate_authority_identities": "PROHIBITED", "correction": "supersession lineage required"},
        "fixture_isolation": {"contract_fixture_only": True, "fixture_rows": 4, "fixture_rows_in_research_stream": 0, "fixture_leakage": 0, "may_become_production_authority": False},
        "real_producer_evidence": {"rows": 2, "classification": "REAL_PRODUCER_EVIDENCE", "fixture_inflation": 0},
        "historical_boundary": {"predictive_study": "NOT_AUTHORIZED_DUE_TO_PREDICTOR_AUTHORITY", "interpretation": "HISTORICAL_PREDICTIVE_SKILL_NOT_IDENTIFIABLE_UNDER_FROZEN_PREDICTOR_AUTHORITY", "backfill": "PROHIBITED", "timestamp_upgrades": "PROHIBITED", "fabrication": "PROHIBITED", "reconstruction": "PROHIBITED", "state_limitation": "HISTORICAL_STATE_TIMING_NOT_REPAIRABLE_WITHOUT_FABRICATION", "forecast_historical_repair": "DEFERRED"},
        "target_lifecycle": {"target_ids": TARGETS, "states": design["research_schema"]["target_maturity"], "maturity_rule": "exact horizon completion", "premature_maturity": "PROHIBITED", "canary_pending": True, "canary_matured_control_only": True},
        "horizons": {"supported": design["preserved"]["horizons"], "old_historical_folds_reused": False, "new_temporal_contract_required": True},
        "first_fully_authoritative_prospective_event": first_event,
        "future_dataset_join": {**design["future_dataset_builder"], "join_keys": ["decision_event_id", "symbol", "target_id", "horizon_days"], "candidate_key": False, "fuzzy_join": False, "nearest_date": False, "ambiguous_many_to_many": False},
        "readiness": {"persistence_mechanics": "COMPLETE_ACCEPTED", "long_run_collection": "NOT_STARTED", "predictive_research": "NOT_STARTED_PROSPECTIVELY", "requires": design["future_study_readiness"]["requires"], "no_minimum_day_count_invented": True},
        "matrix_reconciliation": {"prior_counts": matrix["priority_counts"], "updated_counts": matrix["priority_counts"], "physically_proven": ["six-block accounting", "required/optional completeness mechanics", "timing eligibility mechanics", "source-value parity mechanics", "provenance envelope mechanics", "fixture isolation mechanics"], "long_run_evidence_accumulated": False, "remaining_prospective_requirements": dependency["implementation_order"] + ["prospective decision-event accumulation", "required-core completeness over time", "target maturity accumulation", "new prospective temporal validation contract", "missingness review", "activation/idempotency/failure-isolation proof"]},
        "workflow_state": {"architecture": "COMPLETE_ACCEPTED", "p0": "COMPLETE_ACCEPTED", "layer_a_timing_authority": "COMPLETE_ACCEPTED", "layer_a_target_feasibility": "COMPLETE_ACCEPTED", "predictive_skill_design": "COMPLETE_ACCEPTED", "predictive_skill_canary": "COMPLETE_ACCEPTED", "historical_predictive_skill_phase_a": "NOT_AUTHORIZED_DUE_TO_PREDICTOR_AUTHORITY", "prospective_predictor_authority_persistence": "COMPLETE_ACCEPTED", "long_run_collection": "NOT_STARTED", "phase_b": "SEALED", "holdout": "UNEXPOSED"},
        "safety": {"historical_reconstruction": 0, "historical_fabrication": 0, "historical_backfill": 0, "timestamp_fabrication": 0, "proxy_substitution": 0, "new_feature_engineering": 0, "model_fitting": 0, "predictions": 0, "metric_computation": 0, "feature_selection": 0, "target_ranking": 0, "option_outcome_reads": 0, "layer_b_response_reads": 0, "production_semantic_mutations": 0, "economic_mutations": 0, "external_data": 0, "phase_b": 0, "holdout": False},
        "next_dependency": {"class": "PROSPECTIVE_PREDICTOR_PERSISTENCE_ACTIVATION_DESIGN", "next_gate": NEXT_GATE, "collection_started": False},
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    FROZEN.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    frozen_sha = sha(FROZEN)
    result = {"artifact_type": "signalforge_post_v2_prospective_predictor_authority_persistence_freeze_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": frozen_sha, "design_sha256": DESIGN_SHA, "canary_sha256": CANARY_SHA, "canary_result_sha256": CANARY_RESULT_SHA, "predictor_blocks": 6, "required_blocks": 2, "optional_blocks": 4, "new_producer_contracts": 4, "persistence_only_contracts": 2, "unclassified": 0, "duplicates": 0, "real_producer_rows": 2, "contract_fixture_rows": 4, "fixture_leakage": 0, "snapshots": 1, "completeness_manifests": 1, "positive_controls": "10/10", "negative_controls": "16/16 rejected", "first_fully_authoritative_prospective_event": "NONE", "persistence_mechanics": "COMPLETE_ACCEPTED", "long_run_collection": "NOT_STARTED", "predictive_research": "NOT_STARTED_PROSPECTIVELY", "matrix_counts": matrix["priority_counts"], "phase_b": 0, "holdout": False, "production_mutations": 0, "economic_mutations": 0, "next_gate": NEXT_GATE, "updated_utc": now}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result_sha = sha(RESULT)
    TERMINAL.mkdir(parents=True, exist_ok=True)
    TERMINAL.joinpath("compact_result.txt").write_text(json.dumps({**result, "result_sha256": result_sha}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.joinpath("errors.txt").write_text("", encoding="utf-8")
    TERMINAL.joinpath("run_console.txt").write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": result_sha, "frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": frozen_sha, "predictor_blocks": 6, "required_blocks": 2, "optional_blocks": 4, "new_producer_contracts": 4, "persistence_only_contracts": 2, "real_producer_rows": 2, "contract_fixture_rows": 4, "fixture_leakage": 0, "positive_controls": "10/10", "negative_controls": "16/16 rejected", "first_fully_authoritative_prospective_event": "NONE", "persistence_mechanics": "COMPLETE_ACCEPTED", "long_run_collection": "NOT_STARTED", "phase_b": 0, "holdout": False, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        current = json.loads(path.read_text(encoding="utf-8"))
        current["active_next_action"] = NEXT_GATE
        current["active_next_substage_id"] = NEXT_SUBSTAGE
        current["next_gate"] = NEXT_GATE
        current[KEY] = entry
        if path is PROVENANCE:
            current["generated_utc"] = now
        path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    section = (f"## Post-V2 Prospective Predictor Authority Persistence Frozen Accepted\n\n- Decision: `{DECISION}`.\n- Exact six-block contract frozen: `2` required core and `4` optional predeclared; new-producer contracts `4`; persistence-only contracts `2`.\n- Canary evidence retained: real producer rows `2`, fixture rows `4`, fixture leakage `0`, snapshots/manifests `1/1`, controls `10/10` and `16/16 rejected`.\n- Historical predictive study remains unauthorized; backfill, fabrication, replay, and production semantic mutation remain `0`; predictive research and long-run collection remain not started.\n- Frozen artifact: `{FROZEN.resolve()}`; SHA-256: `{frozen_sha}`.\n- Result artifact: `{RESULT.resolve()}`; SHA-256: `{result_sha}`.\n- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Prospective Predictor Authority Persistence Frozen Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"decision": DECISION, "frozen_sha256": frozen_sha, "result_sha256": result_sha, "next_gate": NEXT_GATE}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
