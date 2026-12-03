from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_ROOT = ROOT / "artifacts" / "current_run" / "382_design_r016_opportunity_to_construction_intent_fidelity_attribution_v100"
TERMINAL_ROOT = ROOT / "artifacts" / "current_run" / "terminal_output"
WORKFLOW_ROOT = ROOT / "workflow" / "current"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, value: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return sha256(path)


def main() -> int:
    ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    sources = {
        "r015_frozen_result": {
            "path": str(ROOT / "artifacts/current_run/381_reconcile_and_freeze_r015_correct_forecast_option_loss_results_v100/r015_correct_forecast_option_loss_results_frozen_v100.json"),
            "sha256": "ff2991b4fc7c1a0a4f1d5345a4512e0019770d00a117c836ad13f22191810f8d",
        },
        "r014_frozen_result": {
            "path": str(ROOT / "artifacts/current_run/376_reconcile_and_freeze_r014_forecast_to_option_monetization_results_v100/r014_forecast_to_option_monetization_results_frozen_v100.json"),
            "sha256": "66c671aa869db7c1572c82a37e84b0b7628ed66d043c746ccd9d306ee35eac95",
        },
        "r013_frozen_result": {
            "path": str(ROOT / "artifacts/current_run/371_reconcile_and_freeze_r013_structure_conditional_absolute_edge_results_v100/r013_structure_conditional_absolute_edge_results_frozen_v100.json"),
            "sha256": "41ae20f2810d6ffdccada37f2a9399a600d038b877376af2e7c77d2ee9aaa068",
        },
        "r013_authority_inventory": {
            "path": str(ROOT / "artifacts/current_run/368_design_r013_structure_conditional_absolute_edge_attribution_v100/r013_structural_authority_inventory_v100.json"),
            "sha256": "406cdd2f668033af6234be0ae43ba387ee294cccc409bc363da1c5ce8b10aa5e",
        },
        "historical_decision_data_freeze": {
            "path": str(ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"),
            "sha256": "f77629b829fdd81e6d946943246a0cdcf938ed092e4c58455acb26c694042f4a",
        },
        "historical_checkpoint_root": {
            "path": str(ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"),
            "sha256": None,
        },
    }

    result = {
        "artifact_type": "r016_opportunity_to_construction_intent_fidelity_attribution_design",
        "decision": "R016_OPPORTUNITY_TO_CONSTRUCTION_INTENT_FIDELITY_ATTRIBUTION_V100_DESIGNED",
        "experiment_id": "R016",
        "version": "v100",
        "created_utc": now,
        "purpose": "Attribute Opportunity economic intent to exact Construction intent without new economics, labels, or production changes.",
        "prior_findings": {
            "r011": "RELATIVE_IMPROVEMENT_BUT_NEGATIVE_ABSOLUTE_ECONOMICS",
            "r012": "NO_POSITIVE_ABSOLUTE_BUCKETS",
            "r013": "NO_SUPPORTED_POSITIVE_STRUCTURAL_COHORTS",
            "r014": "MIXED_SIGNAL_AND_MONETIZATION_FAILURE",
            "r015": "MIXED_Q2_FAILURE_MECHANISMS",
        },
        "authoritative_sources": sources,
        "lineage_contract": {
            "required_key_chain": [
                "decision_date",
                "underlying",
                "opportunity_identity",
                "construction_candidate_identity",
                "operator_id",
                "stage18_candidate_key",
            ],
            "opportunity_identity": "decision_date|underlying|horizon_days",
            "construction_identity": "decision_date|candidate_key",
            "stage18_identity": "decision_date|candidate_key|horizon_days|underlying",
            "accepted_physical_bindings": [
                "Stage18 construction_reference.candidate_key",
                "Stage18 construction_reference.source_path and source_sha256",
                "Construction opportunity_source and opportunity_source_sha256",
                "Construction request_id/search_context where persisted",
                "Opportunity provenance.forecast_chain_key",
            ],
            "join_policy": "Require physical provenance and exact key equality; symbol/date coincidence alone is insufficient.",
            "acceptance_invariants": {
                "wrong_date_binding": 0,
                "wrong_underlying_binding": 0,
                "cross_opportunity_contamination": 0,
                "ambiguous_lineage": 0,
                "duplicate_lineage_keys": 0,
            },
            "expected_match_coverage": "100% of the eligible frozen R015 rows; unsupported rows remain explicit and are not force-bound.",
        },
        "opportunity_authority_inventory": {
            "producer": "signalforge.engines.opportunity.forecast_native.ForecastNativeOpportunityEngine.characterize",
            "engine_version": "1.5.19",
            "exactly_recoverable": [
                "directionality",
                "magnitude",
                "volatility_edge",
                "horizon_days",
                "regime",
                "decision_date",
                "symbol",
                "provenance.engine_id",
                "provenance.engine_version",
                "provenance.forecast_chain_key",
                "provenance.forecast_source",
                "provenance.forecast_source_sha256",
            ],
            "deterministically_recoverable": [],
            "unsupported": [
                "categorical bullish/bearish/neutral label not natively persisted",
                "convexity_preference",
                "score",
                "tail_asymmetry",
                "timing_urgency",
                "income_or_carry_preference",
                "term_structure_opportunity label",
                "skew_opportunity label",
                "risk_disposition",
            ],
            "forecast_separation": "Persist Forecast direction and native Opportunity fields as separate records; do not substitute Forecast direction for Opportunity intent.",
        },
        "construction_authority_inventory": {
            "exactly_recoverable": [
                "candidate_key",
                "decision_date",
                "underlying/symbol",
                "operator_id",
                "legs[].leg_index by ordered position",
                "legs[].side",
                "legs[].right",
                "legs[].strike",
                "legs[].expiration",
                "legs[].dte",
                "legs[].quantity",
                "legs[].contract_id",
                "exact_max_loss_dollars",
            ],
            "deterministically_recoverable": [
                "leg_count from ordered legs",
                "call_put_composition from ordered rights",
                "minimum_dte, maximum_dte, expiration_span from exact leg expirations",
                "single-expiration versus multi-expiration",
                "debit/credit from accepted signed construction entry value where present",
                "directional_neutral_geometry using the accepted R013 prespecified signed-leg/right/strike geometry rule",
                "volatility geometry only as long-vol/short-vol/mixed where the accepted geometry rule supports it",
                "defined-risk identity from exact_max_loss_dollars",
            ],
            "partial": [
                "entry debit/credit where the frozen Stage18 row lacks accepted signed entry value",
                "exact executed leg action when only construction side is persisted",
            ],
            "unsupported": [
                "canonical strategy family label beyond operator_id",
                "new strategy-family labels",
                "Greeks",
                "causal exit attribution",
                "primary DTE convention not already present",
            ],
            "no_synthesis_rule": "Never synthesize legs, strikes, expirations, DTE, or intent from friendly operator names or realized outcomes.",
        },
        "intent_contract": {
            "opportunity_native_fields": [
                "directionality",
                "magnitude",
                "volatility_edge",
                "horizon_days",
            ],
            "opportunity_comparison_domain": "Use the persisted numeric directionality and volatility_edge values; sign comparisons are comparison mechanics, not new Opportunity labels.",
            "construction_intent_states": [
                "BULLISH",
                "BEARISH",
                "NEUTRAL",
                "COMPLEX",
                "LONG_VOL",
                "SHORT_VOL",
                "MIXED_VOL",
                "DEBIT",
                "CREDIT",
                "UNSUPPORTED",
            ],
            "classification_basis": "Only exact native Opportunity values and the accepted R013 deterministic leg-geometry rules. No realized-outcome information.",
        },
        "fidelity_contract": {
            "states": [
                "INTENT_MATCH",
                "DIRECTIONAL_INTENT_MISMATCH",
                "VOLATILITY_INTENT_MISMATCH",
                "MULTIDIMENSIONAL_INTENT_MISMATCH",
                "OPPORTUNITY_INTENT_UNSUPPORTED",
                "CONSTRUCTION_INTENT_UNSUPPORTED",
                "COMPLEX_NOT_CLASSIFIABLE",
            ],
            "precedence": [
                "OPPORTUNITY_INTENT_UNSUPPORTED",
                "CONSTRUCTION_INTENT_UNSUPPORTED",
                "COMPLEX_NOT_CLASSIFIABLE",
                "MULTIDIMENSIONAL_INTENT_MISMATCH",
                "DIRECTIONAL_INTENT_MISMATCH",
                "VOLATILITY_INTENT_MISMATCH",
                "INTENT_MATCH",
            ],
            "direction_rule": "Compare native Opportunity directionality sign with supported Construction directional geometry only; zero/complex/noncomparable values remain non-matchable rather than forced.",
            "volatility_rule": "Compare volatility edge sign with supported Construction volatility exposure only; absent native mapping remains unsupported.",
        },
        "populations": {
            "q1": {"rows": 16656, "definition": "correct Forecast and profitable option", "source": "R015 frozen result"},
            "q2": {"rows": 60392, "definition": "correct Forecast and negative option outcome", "source": "R015 frozen result"},
            "q3": {"rows": 12396, "definition": "incorrect Forecast and profitable option", "source": "R015 frozen result"},
            "q4": {"status": "optional descriptive context only", "source": "R014 frozen result if exactly bindable"},
            "eligible_rows": 89444,
            "horizons": [5, 10, 20, 40],
            "horizon_60": "UNSUPPORTED",
        },
        "diagnostics": {
            "fidelity_by_quadrant": True,
            "fidelity_by_frozen_favorable_move_bands": True,
            "fidelity_by_existing_mfe_mae_states": True,
            "operator_id": "descriptive only; preserve supported operators, do not choose operators",
            "horizon_days": [5, 10, 20, 40],
            "temporal": ["fold", "year", "quarter"],
            "minimum_support": "Use existing Phase-A support rules; report sparse cohorts without promotion.",
            "no_new_thresholds": True,
        },
        "interpretation_contract": {
            "states": [
                "OPPORTUNITY_INTENT_IS_PRIMARILY_NONDIRECTIONAL",
                "OPPORTUNITY_TO_CONSTRUCTION_FIDELITY_FAILURE_MATERIAL",
                "OPPORTUNITY_AND_CONSTRUCTION_ARE_GENERALLY_CONSISTENT_BUT_MONETIZATION_STILL_FAILS",
                "MIXED_OPPORTUNITY_AND_CONSTRUCTION_FAILURE",
                "INSUFFICIENT_VALID_INTENT_AUTHORITY",
            ],
            "predeclared_before_execution": True,
            "causal_claims": False,
        },
        "execution_plan": {
            "phase": "PHASE_A_ONLY",
            "economic_recomputation_expected": 0,
            "reuse_only": ["R014 frozen populations/outcomes", "R015 frozen populations/outcomes", "R013 frozen construction authority", "accepted Opportunity artifacts"],
            "unit_grain": "system x Phase-A decision date",
            "estimated_units": 3144,
            "estimated_rows": 89444,
            "checkpoint_grain": "unit_key + lineage/input hashes + implementation hash",
            "materialization_grain": "candidate row keyed by decision_date|underlying|horizon_days|candidate_key|system",
            "atomic_checkpoint_required": True,
            "resume_required": True,
            "no_phase_b": True,
        },
        "safety": {
            "phase_b_decision_rows_accessed": 0,
            "phase_b_outcomes_accessed": 0,
            "phase_b_future_paths_accessed": 0,
            "phase_b_quote_partitions_accessed": 0,
            "holdout_exposed": False,
            "r011_r015_mutated": False,
            "opportunity_mutated": False,
            "construction_mutated": False,
            "forecast_mutated": False,
            "ranking_mutated": False,
            "exits_mutated": False,
            "economics_executed": False,
            "external_data_access": False,
            "blocker_count": 0,
        },
        "next_gate": "EXECUTE_R016_OPPORTUNITY_TO_CONSTRUCTION_INTENT_FIDELITY_CANARY_V100",
    }

    result_path = ARTIFACT_ROOT / "r016_opportunity_to_construction_intent_fidelity_attribution_design_result_v100.json"
    result_sha = write_json(result_path, result)
    manifest = {
        "artifact_type": "r016_opportunity_to_construction_intent_fidelity_attribution_immutable_design_manifest",
        "decision": result["decision"],
        "result_artifact": str(result_path),
        "result_sha256": result_sha,
        "source_sha256s": {k: v["sha256"] for k, v in sources.items()},
        "economic_recomputation": 0,
        "phase_b_accessed": 0,
        "holdout_exposed": False,
        "blocker_count": 0,
        "created_utc": now,
    }
    manifest_path = ARTIFACT_ROOT / "r016_design_manifest_v100.json"
    manifest_sha = write_json(manifest_path, manifest)

    for name in ("compact_result.txt", "errors.txt", "run_console.txt"):
        (TERMINAL_ROOT / name).write_text("", encoding="utf-8")
    (TERMINAL_ROOT / "compact_result.txt").write_text(
        json.dumps({
            "is_ready": True,
            "decision": result["decision"],
            "blocker_count": 0,
            "estimated_units": 3144,
            "estimated_rows": 89444,
            "economic_recomputation": 0,
            "phase_b_accessed": 0,
            "holdout_exposed": False,
            "result_sha256": result_sha,
            "manifest_sha256": manifest_sha,
            "next_gate": result["next_gate"],
        }, indent=2) + "\n", encoding="utf-8")
    (TERMINAL_ROOT / "run_console.txt").write_text(
        f"R016 design complete. estimated_units=3144 estimated_rows=89444 economics=0 phase_b=0 holdout=false blocker_count=0 next_gate={result['next_gate']}\n",
        encoding="utf-8",
    )
    (TERMINAL_ROOT / "errors.txt").write_text("No errors. R016 design only; no economics executed and no workflow authority mutated.\n", encoding="utf-8")

    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW_ROOT / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        entry = {
            "decision": result["decision"],
            "result_artifact": str(result_path),
            "result_sha256": result_sha,
            "design_manifest": str(manifest_path),
            "design_manifest_sha256": manifest_sha,
            "estimated_units": 3144,
            "estimated_rows": 89444,
            "q1_population": 16656,
            "q2_population": 60392,
            "q3_population": 12396,
            "phase_b_accessed": 0,
            "holdout_exposed": False,
            "economic_recomputation": 0,
            "blocker_count": 0,
            "next_gate": result["next_gate"],
        }
        data["r016_opportunity_to_construction_intent_fidelity_attribution_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["updated_utc"] = now
        if filename == "signalforge_current_stage_status.json":
            data["active_next_action"] = result["next_gate"]
            data["active_next_stage_id"] = "R016"
            data["active_next_substage_id"] = "OPPORTUNITY_TO_CONSTRUCTION_INTENT_FIDELITY"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

    ledger = WORKFLOW_ROOT / "workflow_ledger.md"
    with ledger.open("a", encoding="utf-8") as f:
        f.write(
            f"\n## R016 Opportunity to Construction Intent Fidelity Attribution - Designed\n\n"
            f"Updated UTC: `{now}`\n\n"
            f"- Decision: `{result['decision']}`\n"
            f"- Result: `{result_path}`\n"
            f"- Result SHA-256: `{result_sha}`\n"
            f"- Immutable design manifest: `{manifest_path}`\n"
            f"- Immutable design manifest SHA-256: `{manifest_sha}`\n"
            f"- Eligible Q1/Q2/Q3 rows: `16,656 / 60,392 / 12,396`\n"
            f"- Estimated units / rows: `3,144 / 89,444`\n"
            f"- Economic recomputation / Phase-B access / holdout exposure: `0 / 0 / false`\n"
            f"- Next gate: `{result['next_gate']}`\n"
        )

    lock_path = WORKFLOW_ROOT / "CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        p = WORKFLOW_ROOT / filename
        lock.setdefault("files", {})[filename] = {"sha256": sha256(p), "size_bytes": p.stat().st_size}
    lock["generated_utc"] = now
    lock_path.write_text(json.dumps(lock, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

    print(json.dumps({
        "is_ready": True,
        "decision": result["decision"],
        "blocker_count": 0,
        "result_artifact": str(result_path),
        "result_sha256": result_sha,
        "manifest": str(manifest_path),
        "manifest_sha256": manifest_sha,
        "next_gate": result["next_gate"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
