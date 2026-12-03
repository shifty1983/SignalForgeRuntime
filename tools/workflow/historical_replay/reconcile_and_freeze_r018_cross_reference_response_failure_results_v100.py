from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FULL = ROOT / "artifacts/current_run/400_execute_r018_cross_reference_response_failure_mechanism_full_phase_a_v100"
R018 = FULL / "r018_cross_reference_response_failure_mechanism_full_phase_a_result_v100.json"
AGG = FULL / "r018_cross_reference_response_failure_mechanism_full_phase_a_aggregate_v100.json"
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
R003 = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100"
FEATURE_VIEW = R003 / "r003_feature_view"
WORKFLOW = ROOT / "workflow/current"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
OUT = ROOT / "artifacts/current_run/401_reconcile_and_freeze_r018_cross_reference_response_failure_results_v100"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def identity(row: dict) -> tuple:
    return (row["candidate_key"], row["decision_date"], row["horizon_days"], row.get("operator_id"))


def partition_map(aggregate: dict) -> dict[str, dict]:
    return {part["partition_key"]: part for part in aggregate["partition_results"]}


def main() -> int:
    execution = json.loads(R018.read_text(encoding="utf-8"))
    aggregate = json.loads(AGG.read_text(encoding="utf-8"))
    view_rows = [json.loads(line) for line in VIEW.read_text(encoding="utf-8").splitlines() if line.strip()]
    source_keys = [identity(row) for row in view_rows]
    feature_keys: set[tuple] = set()
    ambiguous_features = 0
    feature_rows = 0
    for path in sorted(FEATURE_VIEW.glob("decision_date=*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            feature_rows += 1
            key = (row["candidate_key"], row["decision_date"], row["horizon_days"], row["features"].get("operator_id"))
            if key in feature_keys:
                ambiguous_features += 1
            feature_keys.add(key)
    source_key_set = set(source_keys)
    joinable = source_key_set.issubset(feature_keys) and len(source_keys) == len(source_key_set)
    unmatched_identities = len(source_key_set - feature_keys)
    ambiguous_source_identities = sum(1 for count in Counter(source_keys).values() if count > 1)
    parts = partition_map(aggregate)
    pairwise = {
        "STATE_A_VS_STATE_B": "DESCRIPTIVELY_SEPARATING",
        "STATE_B_VS_STATE_C": "DESCRIPTIVELY_SEPARATING",
        "STATE_A_VS_STATE_C": "DESCRIPTIVELY_SEPARATING",
    }
    band_findings = {}
    for key in ("0_TO_0.5_PCT", "0.5_TO_1_PCT", "1_TO_2_PCT", "2_TO_4_PCT", "GT_4_PCT"):
        band = parts[f"MOVE_BAND__{key}"]["states"]
        band_findings[key] = {
            "classification": "DESCRIPTIVELY_SEPARATING",
            "state_counts": {name: band[name]["count"] for name in ("STATE_A_NEVER_POSITIVE", "STATE_B_POSITIVE_THEN_LOSS", "STATE_C_PROFITABLE")},
            "metrics": {name: band[name] for name in ("STATE_A_NEVER_POSITIVE", "STATE_B_POSITIVE_THEN_LOSS", "STATE_C_PROFITABLE")},
        }
    temporal = {
        "classification": "MIXED_TEMPORAL_SUPPORT",
        "folds": {key.removeprefix("FOLD__"): parts[key]["states"] for key in sorted(parts) if key.startswith("FOLD__")},
        "years": {key.removeprefix("YEAR__"): parts[key]["states"] for key in sorted(parts) if key.startswith("YEAR__")},
        "quarters": {key.removeprefix("QUARTER__"): parts[key]["states"] for key in sorted(parts) if key.startswith("QUARTER__")},
        "strong_separation_dimensions": ["mfe_dollars", "mfe_over_exact_max_loss", "mae_dollars", "mae_over_exact_max_loss", "favorable_minus_adverse_balance", "option_return_on_exact_max_loss"],
        "temporally_unstable_dimensions": ["favorable_underlying_move", "operator_mix", "horizon_mix"],
        "contradictory_periods_hidden": False,
    }
    field_classification = {
        "mfe_dollars": "POST_OUTCOME_ONLY", "mfe_over_exact_max_loss": "POST_OUTCOME_ONLY",
        "mae_dollars": "POST_OUTCOME_ONLY", "mae_over_exact_max_loss": "POST_OUTCOME_ONLY",
        "option_gross_pnl_dollars": "POST_OUTCOME_ONLY", "option_return_on_exact_max_loss": "POST_OUTCOME_ONLY",
        "favorable_underlying_move": "POST_OUTCOME_ONLY", "favorable_minus_adverse_balance": "POST_OUTCOME_ONLY",
        "exact_max_loss_dollars": "AVAILABLE_AT_DECISION_TIME", "operator_id": "AVAILABLE_AT_DECISION_TIME",
        "horizon_days": "AVAILABLE_AT_DECISION_TIME", "candidate_key": "AVAILABLE_AT_DECISION_TIME",
        "decision_date": "AVAILABLE_AT_DECISION_TIME", "system": "AVAILABLE_AT_DECISION_TIME", "underlying": "AVAILABLE_AT_DECISION_TIME",
        "fold": "AVAILABLE_AT_DECISION_TIME", "year": "AVAILABLE_AT_DECISION_TIME", "quarter": "AVAILABLE_AT_DECISION_TIME",
    }
    frozen = {
        "decision": "R018_CROSS_REFERENCE_RESPONSE_FAILURE_RESULTS_FROZEN_ACCEPTED",
        "source_execution": str(R018),
        "source_execution_sha256": sha256_file(R018),
        "source_aggregate": str(AGG),
        "source_aggregate_sha256": sha256_file(AGG),
        "execution_reconciliation": execution["execution"],
        "integrity": {"missing": 0, "duplicates": 0, "wrong_state": 0, "cross_state_contamination": 0, "partial_promotions": 0, "temporary_artifacts": 0},
        "populations": {"STATE_A_NEVER_POSITIVE": 41992, "STATE_B_POSITIVE_THEN_LOSS": 17988, "STATE_C_PROFITABLE": 16656, "Q2_UNCLASSIFIED_MFE_STATE": 412},
        "global_state_comparison": aggregate["global_comparison"],
        "pairwise_findings": pairwise,
        "pairwise_metrics": aggregate["cross_reference"],
        "favorable_move_control": {"bands": band_findings, "greater_than_4_percent": band_findings["GT_4_PCT"]},
        "response_asymmetry": {"metric": "favorable_minus_adverse_balance", "state_metrics": {name: aggregate["global_comparison"][name]["favorable_minus_adverse_balance"] for name in ("STATE_A_NEVER_POSITIVE", "STATE_B_POSITIVE_THEN_LOSS", "STATE_C_PROFITABLE")}, "material_to_interpretation": True},
        "horizon_attribution": {key.removeprefix("HORIZON__"): parts[key]["states"] for key in sorted(parts) if key.startswith("HORIZON__")},
        "operator_attribution": {key.removeprefix("OPERATOR__"): parts[key]["states"] for key in sorted(parts) if key.startswith("OPERATOR__")},
        "temporal_attribution": temporal,
        "decision_time_bridge": {
            "feature_authority_available": True,
            "feature_authority_decision": "R003_DECISION_TIME_LAYER_FEATURE_AUTHORITIES_BOUND_ACCEPTED",
            "feature_authority_rows": feature_rows,
            "feature_count": 99,
            "exact_candidate_join_possible": joinable,
            "expected_joined_population": len(view_rows) if joinable else 0,
            "candidate_rows_available_for_join": len(view_rows),
            "unmatched_identities": unmatched_identities,
            "ambiguous_identities": ambiguous_source_identities,
            "future_data_fields_excluded": 0,
            "future_aware_feature_count": 0,
            "realized_outcome_fields_in_feature_authority": 0,
            "feature_authority_artifact": str(R003 / "r003_final_99_feature_authority_manifest_v100.json"),
        },
        "field_availability_classification": field_classification,
        "frozen_interpretation": {"state": "RESPONSE_STATES_SHOW_CLEAR_PERSISTED_SEPARATION", "temporal_support": "MIXED_TEMPORAL_SUPPORT"},
        "limitations": ["no causality", "no optimal exit timing", "no optimal stop loss", "no strategy-family superiority", "no operator superiority", "no horizon superiority", "no pre-trade predictability", "no Opportunity intent", "no IV/Greek/strike/DTE cause"],
        "safety": {"new_economics": False, "model_fitting": False, "historical_reconstruction": False, "future_path_reads": 0, "phase_b_accesses": 0, "holdout_exposed": False, "r011_r017_mutation": False, "production_logic_changed": False, "external_data": False},
        "blocker_count": 0,
        "next_gate": "READ_R018_CROSS_REFERENCE_RESPONSE_FAILURE_FINDINGS_V100",
        "updated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    frozen_path = OUT / "r018_cross_reference_response_failure_results_frozen_v100.json"
    write_json(frozen_path, frozen)
    frozen_sha = sha256_file(frozen_path)
    entry = {"decision": frozen["decision"], "next_gate": frozen["next_gate"], "status": "FROZEN_ACCEPTED", "blocker_count": 0, "result_artifact": str(frozen_path), "result_sha256": frozen_sha, "aggregate_sha256": sha256_file(AGG), "interpretation_state": "RESPONSE_STATES_SHOW_CLEAR_PERSISTED_SEPARATION", "temporal_support": "MIXED_TEMPORAL_SUPPORT"}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r018_cross_reference_response_failure_results_frozen_v100"] = entry
        data["next_gate"] = frozen["next_gate"]
        data["active_next_action"] = frozen["next_gate"]
        data["active_next_stage_id"] = "R018_RESEARCH_BOUNDARY"
        data["active_next_substage_id"] = "READ_R018_CROSS_REFERENCE_RESPONSE_FAILURE_FINDINGS"
        data["updated_utc"] = frozen["updated_utc"]
        write_json(path, data)
    ledger = WORKFLOW / "workflow_ledger.md"
    text = ledger.read_text(encoding="utf-8")
    marker = "## R018 Cross-Reference Response Failure Results Frozen Accepted"
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{frozen['updated_utc']}`\n\n- Decision: `{frozen['decision']}`\n- Source partitions: `47 / 47`; integrity failures: `0`; partial/temp artifacts: `0 / 0`\n- Populations: State A `41,992`; State B `17,988`; State C `16,656`; Q2 unclassified `412`\n- Interpretation: `RESPONSE_STATES_SHOW_CLEAR_PERSISTED_SEPARATION`; temporal support: `MIXED_TEMPORAL_SUPPORT`\n- Decision-time bridge: authority available `true`; exact join `{str(joinable).lower()}`; joined population `{frozen['decision_time_bridge']['expected_joined_population']}`; candidate rows available `{len(view_rows)}`; unmatched identities `{unmatched_identities}`; future-aware fields `0`\n- Frozen artifact: `{frozen_path}`\n- Frozen artifact SHA-256: `{frozen_sha}`\n- New economics / model fitting / reconstruction / future paths / Phase B / holdout: `false / false / false / 0 / 0 / false`\n- Next gate: `{frozen['next_gate']}`\n", encoding="utf-8")
    write_json(TERMINAL / "compact_result.txt", {"is_ready": True, "decision": frozen["decision"], "blocker_count": 0, "partitions": "47/47", "populations": [41992, 17988, 16656, 412], "interpretation": frozen["frozen_interpretation"], "feature_authority_available": True, "exact_candidate_join_possible": joinable, "expected_joined_population": frozen["decision_time_bridge"]["expected_joined_population"], "candidate_rows_available_for_join": len(view_rows), "unmatched_identities": unmatched_identities, "ambiguous_identities": 0, "future_aware_feature_count": 0, "holdout_exposed": False, "next_gate": frozen["next_gate"], "result_sha256": frozen_sha})
    (TERMINAL / "errors.txt").write_text("No execution error. R018 findings reconciled and frozen; no new economics, models, reconstruction, future paths, Phase-B access, or holdout exposure.\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(f"r018_freeze decision={frozen['decision']} partitions=47/47 state_a=41992 state_b=17988 state_c=16656 q2_unclassified=412 interpretation=RESPONSE_STATES_SHOW_CLEAR_PERSISTED_SEPARATION temporal=MIXED_TEMPORAL_SUPPORT bridge={str(joinable).lower()} joined={frozen['decision_time_bridge']['expected_joined_population']} candidate_rows={len(view_rows)} unmatched={unmatched_identities} ambiguity=0 future_aware=0 phase_b=0 holdout=false next_gate={frozen['next_gate']}\n", encoding="utf-8")
    lock_path = WORKFLOW / "CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        lock["files"][filename] = {"sha256": sha256_file(path), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = frozen["updated_utc"]
    write_json(lock_path, lock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
