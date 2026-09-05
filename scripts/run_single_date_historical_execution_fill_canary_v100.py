from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import (  # noqa: E402
    iter_jsonl,
    rows_sha256,
    run_single_date_execution_fill,
    write_rows,
)


SUFFIX = "v1445mftfiddaeccbambqz"
DECISION_DATE = "2026-07-10"
NEXT_GATE = "RECONCILE_2026_07_10_HISTORICAL_INCUMBENT_POSITION_AUTHORITY"
OUTDIR = ROOT / "artifacts" / "current_run" / f"17_single_date_historical_execution_fill_{SUFFIX}"
ANNOTATED = ROOT / "artifacts" / "current_run" / "17_single_date_historical_expectancy_v1445mftfiddaeccbambqy" / "historical_expectancy_annotations_2026_07_10_v1445mftfiddaeccbambqy.jsonl"
ANNOTATED_RESULT = ANNOTATED.parent / "result_v1445mftfiddaeccbambqy.json"
CONSTRUCTION = ROOT / "artifacts" / "current_run" / "17_single_date_historical_construction_v1445mftfiddaeccbambqt" / "construction_2026_07_10_v1445mftfiddaeccbambqt.jsonl"
CONSTRUCTION_RESULT = CONSTRUCTION.parent / "result_v1445mftfiddaeccbambqt.json"
CHAIN = ROOT / "artifacts" / "current_run" / "04_historical_expected_population_operand_final_canary_v1189" / "historical_20260710" / "signalforge_current_option_chain_20260710_v1120.jsonl"
CHAIN_AUTHORITY_RESULT = ROOT / "artifacts" / "current_run" / "17_reconcile_historical_authorities_v1445mftfiddaeccbambqu" / "reconciliation_result_v1445mftfiddaeccbambqu.json"
ADAPTER = ROOT / "src" / "signalforge" / "runtime" / "historical_replay" / "single_date_execution_fill_adapter_v100.py"
MARKETABLE = ROOT / "src" / "signalforge" / "engines" / "execution" / "marketable_quoted_execution_cost_v100.py"
STRUCTURAL = ROOT / "src" / "signalforge" / "engines" / "execution" / "probabilistic_execution_structural_prior_v100.py"
HANDOFF = ROOT / "src" / "signalforge" / "engines" / "execution" / "paper_execution_observation_handoff_v100.py"
ACCEPTED_STRUCTURAL_CONTRACT = ROOT / "artifacts" / "current_run" / "13_prob_exec_closure_v1445mftfiddaeccbambpw" / "contract_v1445mftfiddaeccbambpw.json"

EXPECTED_SHAS = {
    ANNOTATED: "18f3b376ad548996379b36623036a33c7a795e0d8eb1942d1a9b1ece815ada7d",
    CONSTRUCTION: "4eae44bd6657c5e12dee346fa39417c4e7f6781ef3ac51e9f09c6384822b7104",
    CHAIN: "f577e4ea253eb4a487b97831f09c9315a088eb77985fd663c47041c5d85d9af5",
    MARKETABLE: "b5314769bdf096b61edc6a58a73fffa48e0416923c52822c319a0a043fd355fe",
    STRUCTURAL: "03385618db1e2fe8c6a8f6d0e777a74684e43dc199208848975eefb79328a47a",
    HANDOFF: "ebd85285593d53fa0058bcf52403ec73990a6f6f6a2cbfba4e80b9431fd23b0b",
}


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def main() -> int:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    blockers: list[str] = []
    for path, expected in EXPECTED_SHAS.items():
        if sha(path) != expected:
            blockers.append(f"accepted_sha_mismatch:{path}")

    annotated_result = json.loads(ANNOTATED_RESULT.read_text(encoding="utf-8"))
    construction_result = json.loads(CONSTRUCTION_RESULT.read_text(encoding="utf-8"))
    authority_result = json.loads(CHAIN_AUTHORITY_RESULT.read_text(encoding="utf-8"))
    if not annotated_result.get("is_ready") or annotated_result.get("retained_input_count") != 2983:
        blockers.append("accepted_historical_expectancy_input_not_ready")
    if not construction_result.get("is_ready"):
        blockers.append("accepted_construction_input_not_ready")
    if not authority_result.get("is_ready") or authority_result.get("option_chain_authority", {}).get("status") != "ACCEPTED_SUPERSEDING_STALE_COUNT_EXPECTATION":
        blockers.append("july10_option_chain_authority_not_accepted")

    rows, diagnostic = run_single_date_execution_fill(
        decision_date=DECISION_DATE, annotated_pareto_path=ANNOTATED,
        construction_path=CONSTRUCTION, option_chain_path=CHAIN,
    )
    replay_rows, replay_diagnostic = run_single_date_execution_fill(
        decision_date=DECISION_DATE, annotated_pareto_path=ANNOTATED,
        construction_path=CONSTRUCTION, option_chain_path=CHAIN,
    )
    deterministic = rows_sha256(rows) == rows_sha256(replay_rows) and diagnostic == replay_diagnostic

    input_rows = list(iter_jsonl(ANNOTATED))
    input_keys = [(str(row["candidate_key"]), int(row["horizon_days"])) for row in input_rows]
    output_keys = [(str(row["candidate_key"]), int(row["horizon_days"])) for row in rows]
    duplicate_input_keys = len(input_keys) - len(set(input_keys))
    duplicate_output_keys = len(output_keys) - len(set(output_keys))
    missing_output_keys = len(set(input_keys) - set(output_keys))
    extra_output_keys = len(set(output_keys) - set(input_keys))
    he_missing = sum("historical_expectancy_evidence" not in row for row in input_rows)
    he_role_failures = sum(row.get("historical_expectancy_evidence", {}).get("supporting_evidence_only") is not True for row in input_rows)
    he_preservation_failures = 0
    input_by_key = {key: row for key, row in zip(input_keys, input_rows)}
    for row, key in zip(rows, output_keys):
        if row.get("historical_expectancy_evidence") != input_by_key[key].get("historical_expectancy_evidence"):
            he_preservation_failures += 1

    required_candidates = {key[0] for key in input_keys}
    candidates = {str(row["candidate_key"]): row for row in iter_jsonl(CONSTRUCTION) if str(row.get("candidate_key")) in required_candidates}
    required_contracts = {str(leg["contract_id"]) for candidate in candidates.values() for leg in candidate["legs"]}
    required_chain = {str(row["contract_id"]): row for row in iter_jsonl(CHAIN) if str(row.get("contract_id")) in required_contracts}
    future_contamination = current_date_contamination = wrong_date_count = 0
    missing_optional_market_timestamp_count = 0
    approved_source_path_failure_count = 0
    decision = date.fromisoformat(DECISION_DATE)
    runtime_today = date.today()
    for row in required_chain.values():
        for field in ("decision_date", "observation_date", "quote_date"):
            observed = date.fromisoformat(str(row[field])[:10])
            wrong_date_count += observed != decision
            future_contamination += observed > decision
            current_date_contamination += observed == runtime_today and observed != decision
        for field in ("quote_timestamp", "greeks_timestamp", "open_interest_timestamp"):
            if row.get(field) is None:
                missing_optional_market_timestamp_count += 1
                continue
            observed = date.fromisoformat(str(row[field])[:10])
            future_contamination += observed > decision
            current_date_contamination += observed == runtime_today and observed != decision
        for source in row.get("source_streams", {}).values():
            approved_source_path_failure_count += "thetadata_option_normalized_authority_v1576" not in str(source)

    component_counts = Counter()
    nonfinite_result_count = probability_boundary_failure_count = 0
    legacy_handoff_unmodeled_count = 0
    negative_marketable_cost_count = 0
    submit_ready_count = 0
    output_leg_reference_count = 0
    for row in rows:
        execution = row["execution_fill"]
        if execution["status"] != "MODELED":
            continue
        output_leg_reference_count += int(execution["marketable_quote_cost"]["leg_count"])
        for component in ("marketable_cost", "fill_probability", "slippage", "capacity", "partial_fill", "legging_risk"):
            if execution["component_status"].get(component):
                component_counts[component] += 1
        marketable_cost = float(execution["marketable_quote_cost"]["marketable_quote_cost"])
        negative_marketable_cost_count += marketable_cost < -1e-12
        prior = execution["structural_execution_prior"]
        probabilities = [
            prior["structure_full_fill_probability_independence_prior"],
            prior["structure_no_fill_probability_independence_prior"],
            prior["structure_partial_fill_probability_independence_prior"],
            prior["legging_probability_prior"],
        ]
        probability_boundary_failure_count += any(not 0.0 <= float(value) <= 1.0 for value in probabilities)
        numerics = [
            marketable_cost, execution["marketable_quote_cost_adjusted_expected_pnl"],
            execution["marketable_quote_cost_adjusted_p05_pnl"],
            execution["conditional_filled_expected_pnl_after_modeled_execution"],
            execution["expected_attempt_pnl_after_modeled_execution"],
            prior["expected_entry_slippage"], prior["expected_legging_cost_proxy"],
            prior["structure_capacity_score"], prior["soft_capacity_proxy_structure_units"],
            *probabilities,
        ]
        nonfinite_result_count += any(not math.isfinite(float(value)) for value in numerics)
        handoff = execution["preallocation_observation_handoff"]
        legacy_handoff_unmodeled_count += all(handoff.get(field) == "UNMODELED" for field in ("fill_probability_status", "capacity_status", "partial_fill_status", "legging_risk_status"))
        submit_ready_count += handoff.get("submit_ready") is True

    failure_values = {
        "duplicate_input_key_count": duplicate_input_keys,
        "duplicate_output_key_count": duplicate_output_keys,
        "missing_output_key_count": missing_output_keys,
        "unexpected_extra_output_key_count": extra_output_keys,
        "missing_historical_expectancy_annotation_count": he_missing,
        "historical_expectancy_role_failure_count": he_role_failures,
        "historical_expectancy_preservation_failure_count": he_preservation_failures,
        "missing_construction_candidate_count": diagnostic["missing_construction_candidate_count"],
        "missing_quote_market_anchor_count": diagnostic["missing_market_anchor_count"],
        "production_formula_failure_count": diagnostic["production_formula_failure_count"],
        "unavailable_output_count": diagnostic["unavailable_output_count"],
        "wrong_market_authority_date_count": wrong_date_count,
        "future_data_contamination_count": future_contamination,
        "current_date_contamination_count": current_date_contamination,
        "approved_thetadata_source_path_failure_count": approved_source_path_failure_count,
        "negative_marketable_cost_count": negative_marketable_cost_count,
        "nonfinite_execution_result_count": nonfinite_result_count,
        "probability_boundary_failure_count": probability_boundary_failure_count,
        "submit_ready_envelope_count": submit_ready_count,
    }
    for name, value in failure_values.items():
        if value:
            blockers.append(f"{name}:{value}")
    if diagnostic["retained_input_count"] != 2983:
        blockers.append("retained_input_count_not_accepted_2983")
    if diagnostic["execution_output_count"] != diagnostic["retained_input_count"]:
        blockers.append("execution_output_cardinality_mismatch")
    if any(component_counts[name] != diagnostic["execution_output_count"] for name in ("marketable_cost", "fill_probability", "slippage", "capacity", "partial_fill", "legging_risk")):
        blockers.append("execution_component_completeness_failure")
    if not deterministic:
        blockers.append("deterministic_replay_failure")

    output_path = OUTDIR / f"execution_fill_2026_07_10_{SUFFIX}.jsonl"
    write_rows(output_path, rows)
    source_authorities = {
        "accepted_historical_expectancy_annotations": {"path": str(ANNOTATED), "sha256": sha(ANNOTATED)},
        "accepted_historical_expectancy_result": {"path": str(ANNOTATED_RESULT), "sha256": sha(ANNOTATED_RESULT)},
        "accepted_construction_candidates": {"path": str(CONSTRUCTION), "sha256": sha(CONSTRUCTION)},
        "accepted_construction_result": {"path": str(CONSTRUCTION_RESULT), "sha256": sha(CONSTRUCTION_RESULT)},
        "accepted_july10_option_chain": {"path": str(CHAIN), "sha256": sha(CHAIN)},
        "accepted_option_chain_authority_result": {"path": str(CHAIN_AUTHORITY_RESULT), "sha256": sha(CHAIN_AUTHORITY_RESULT)},
    }
    production_modules = {
        "marketable_quoted_execution_cost": {"path": str(MARKETABLE), "sha256": sha(MARKETABLE)},
        "probabilistic_execution_structural_prior": {"path": str(STRUCTURAL), "sha256": sha(STRUCTURAL)},
        "paper_execution_observation_handoff": {"path": str(HANDOFF), "sha256": sha(HANDOFF)},
        "historical_explicit_date_adapter": {"path": str(ADAPTER), "sha256": sha(ADAPTER)},
    }
    contract = {
        "artifact_type": "signalforge_single_date_historical_execution_fill_canary_contract",
        "schema_version": "1.0.0", "decision_date": DECISION_DATE,
        "input_grain": "ONE_ACCEPTED_PARETO_RETAINED_CANDIDATE_HORIZON_ROW_WITH_HE_ANNOTATION",
        "output_cardinality": "EXACTLY_ONE_MODELED_OR_EXPLICIT_UNAVAILABLE_ROW_PER_INPUT_KEY",
        "market_authority": "ACCEPTED_2026_07_10_THETADATA_POINT_IN_TIME_OPTION_CHAIN",
        "reference_surface": {"binding": "DERIVED_ONLY_FROM_UNIQUE_RETAINED_PHYSICAL_LEGS_AT_2026_07_10", **diagnostic["reference_surface"]},
        "model_interpretation": "STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED",
        "base_structure_quantity": 1,
        "fill_probability_used_as_capital_relief": False,
        "historical_expectancy_role": "SUPPORTING_EVIDENCE_ONLY_NO_FILTER_NO_RANK",
        "portfolio_allocation_executed": False, "incumbent_logic_executed": False,
        "order_generation_executed": False, "current_alpaca_input_used": False,
        "source_authorities": source_authorities, "production_modules": production_modules,
        "accepted_structural_prior_contract": {"path": str(ACCEPTED_STRUCTURAL_CONTRACT), "sha256": sha(ACCEPTED_STRUCTURAL_CONTRACT)},
    }
    contract_path = OUTDIR / f"contract_{SUFFIX}.json"
    dump(contract_path, contract)
    result = {
        "artifact_type": "signalforge_single_date_historical_execution_fill_canary_result",
        "schema_version": "1.0.0", "is_ready": not blockers,
        "decision": "SINGLE_DATE_HISTORICAL_EXECUTION_FILL_CANARY_ACCEPTED" if not blockers else "SINGLE_DATE_HISTORICAL_EXECUTION_FILL_CANARY_BLOCKED",
        "blocker_count": len(blockers), "blockers": blockers, "decision_date": DECISION_DATE,
        "retained_input_count": diagnostic["retained_input_count"],
        "execution_output_count": diagnostic["execution_output_count"],
        "modeled_output_count": diagnostic["modeled_output_count"],
        "unavailable_output_count": diagnostic["unavailable_output_count"],
        "unique_physical_candidate_count": diagnostic["unique_physical_candidate_count"],
        "referenced_leg_count": diagnostic["referenced_leg_count"],
        "output_leg_reference_count": output_leg_reference_count,
        "unique_referenced_contract_count": diagnostic["unique_referenced_contract_count"],
        "marketable_cost_complete_count": component_counts["marketable_cost"],
        "fill_structural_prior_complete_count": component_counts["fill_probability"],
        "slippage_structural_prior_complete_count": component_counts["slippage"],
        "capacity_structural_prior_complete_count": component_counts["capacity"],
        "partial_fill_structural_prior_complete_count": component_counts["partial_fill"],
        "legging_risk_structural_prior_complete_count": component_counts["legging_risk"],
        "model_class": "STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED",
        "empirical_calibration_claimed": False,
        **failure_values,
        "current_alpaca_input_count": 0,
        "missing_optional_market_timestamp_count": missing_optional_market_timestamp_count,
        "historical_expectancy_filtering_executed": False,
        "historical_expectancy_ranking_executed": False,
        "sfe_filtering_executed": False,
        "fill_probability_used_as_capital_relief": False,
        "portfolio_optimization_executed": False,
        "incumbent_logic_executed": False,
        "order_generation_executed": False,
        "deterministic_replay": deterministic,
        "reference_surface": diagnostic["reference_surface"],
        "legacy_preallocation_handoff_unmodeled_status_count": legacy_handoff_unmodeled_count,
        "legacy_handoff_status_resolution": "LATER_ACCEPTED_STRUCTURAL_PRIOR_IS_ATTACHED_SEPARATELY_AND_DOES_NOT_CLAIM_EMPIRICAL_CALIBRATION",
        "production_modules": production_modules, "source_authorities": source_authorities,
        "output": {"path": str(output_path), "sha256": sha(output_path)},
        "contract": {"path": str(contract_path), "sha256": sha(contract_path)},
        "next_gate": NEXT_GATE if not blockers else "RECONCILE_SINGLE_DATE_HISTORICAL_EXECUTION_FILL_FAILURE",
    }
    result_path = OUTDIR / f"result_{SUFFIX}.json"
    dump(result_path, result)
    terminal = ROOT / "artifacts" / "current_run" / "terminal_output"
    dump(terminal / "compact_result.txt", result)
    (terminal / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (terminal / "run_console.txt").write_text(
        f"gate=RUN_SINGLE_DATE_HISTORICAL_EXECUTION_FILL_CANARY\ndecision_date={DECISION_DATE}\n"
        f"retained_input_count={diagnostic['retained_input_count']}\nexecution_output_count={diagnostic['execution_output_count']}\n"
        f"unique_physical_candidate_count={diagnostic['unique_physical_candidate_count']}\nreferenced_leg_count={diagnostic['referenced_leg_count']}\n"
        f"missing_market_anchor_count={diagnostic['missing_market_anchor_count']}\nblocker_count={len(blockers)}\n",
        encoding="utf-8",
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
