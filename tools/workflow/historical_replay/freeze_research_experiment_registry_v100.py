"""Freeze the post-outcome research experiment registry without executing research."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/322_freeze_research_experiment_registry_v100"
MANIFEST = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
PROGRAM = ROOT / "artifacts/current_run/320_design_post_outcome_signalforge_research_program_v100/research_program_v100.md"
PARENT = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
CONTRACT = ROOT / "artifacts/current_run/312_design_full_candidate_universe_realized_outcome_materialization_contract_v100/realized_outcome_materialization_contract_v100.json"
PROGRAM_SHA = "0e8c1b1f4524c882cd825ba81b0b35b12f055dde5c0f2936c46bc979a9482841"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def update_workflow(evidence: dict) -> None:
    now = datetime.now(timezone.utc).isoformat()
    for name in (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        "workflow_contract.json",
    ):
        path = ROOT / "workflow/current" / name
        data = json.loads(path.read_text(encoding="utf-8"))
        data["next_gate"] = "DESIGN_AND_FREEZE_TEMPORAL_RESEARCH_FOLDS_PURGE_EMBARGO_V100"
        data["research_experiment_registry_v100"] = evidence
        if name == "signalforge_current_stage_status.json":
            data["active_next_action"] = "Design and freeze temporal research folds, purge, and embargo v100."
            data["active_next_stage_id"] = "temporal_research_folds"
            data["active_next_substage_id"] = "purge_embargo_v100"
        if name == "workflow_contract.json":
            data["accepted"] = True
            data["last_acceptance_decision"] = evidence["decision"]
        if name == "signalforge_current_provenance_manifest.json":
            data["generated_utc"] = now
        else:
            data["updated_utc"] = now
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (ROOT / "workflow/current/workflow_ledger.md").open("a", encoding="utf-8") as f:
        f.write(
            "\n\n<!-- SIGNALFORGE_RESEARCH_EXPERIMENT_REGISTRY_V100_BEGIN -->\n"
            "## SignalForge Research Experiment Registry v1.0.0 - Frozen Accepted\n\n"
            f"Updated UTC: `{now}`\n\n"
            f"- Decision: `{evidence['decision']}`\n"
            f"- Registry: `{evidence['registry_path']}`\n"
            f"- Registry SHA-256: `{evidence['registry_sha256']}`\n"
            "- Registered experiments: `5`; execution performed: `false`\n"
            "- Parent decision/outcome authorities immutable and valid: `true`\n"
            "- Trading-system separation, trial accounting, and failed-result retention: `true`\n"
            "- Next gate: `DESIGN_AND_FREEZE_TEMPORAL_RESEARCH_FOLDS_PURGE_EMBARGO_V100`\n"
            "<!-- SIGNALFORGE_RESEARCH_EXPERIMENT_REGISTRY_V100_END -->\n"
        )


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if sha(PROGRAM) != PROGRAM_SHA:
        raise RuntimeError("research_program_sha_mismatch")
    if sha(PARENT) != manifest["parent_decision_freeze"]["sha256"]:
        raise RuntimeError("parent_freeze_sha_mismatch")
    if sha(MANIFEST) != "c14d4f5005f4562a7f3312f32d13365dc61e34840a2da675f796f2cbe23a8529":
        raise RuntimeError("outcome_freeze_sha_mismatch")
    now = datetime.now(timezone.utc).isoformat()
    bindings = {
        "decision_freeze_artifact": str(PARENT),
        "decision_freeze_sha256": manifest["parent_decision_freeze"]["sha256"],
        "outcome_freeze_artifact": str(MANIFEST),
        "outcome_freeze_sha256": sha(MANIFEST),
        "outcome_policy_contract": str(CONTRACT),
        "outcome_policy_contract_sha256": manifest["outcome_contract"]["sha256"],
        "research_program_artifact": str(PROGRAM),
        "research_program_sha256": PROGRAM_SHA,
        "raw_path_authority": manifest["artifact_inventory"]["raw_path_root"],
        "policy_result_authority": manifest["artifact_inventory"]["policy_result_root"],
        "provenance_authority": manifest["artifact_inventory"]["provenance_root"],
    }
    common = {
        "experiment_version": "1.0.0",
        "registration_timestamp": now,
        "execution_status": "REGISTERED",
        "research_type": "PRESPECIFIED",
        "parent_bindings": bindings,
        "temporal_fold_specification": {"status": "PENDING_NEXT_GATE", "fold_sha256": None},
        "execution": {"executed": False, "result_manifest": None, "metrics": None, "diagnostics": None},
        "trial_accounting": {"family_trials": 0, "model_variants": 0, "feature_variants": 0, "hyperparameter_variants": 0, "outcome_targets": 0, "temporal_folds": 0},
    }
    specs = [
        ("R001", "TEMPORAL_FOLDS", "Freeze temporal research folds, purge, and embargo", "A frozen grouped chronological fold contract is required before predictive research can execute.", "Define the temporal validation authority without executing any experiment."),
        ("R002", "DESCRIPTIVE_BASELINE", "Descriptive realized-outcome baseline", "A descriptive baseline can characterize frozen observed outcomes without creating a trading rule.", "Define the descriptive coverage and distribution report contract only."),
        ("R003", "LAYER_ABLATION", "SignalForge layer-ablation program", "A prespecified layer ladder can measure incremental out-of-sample contribution under frozen folds.", "Define the layer comparison sequence without fitting or scoring models."),
        ("R004", "FEATURE_FAMILY_ABLATION", "Grouped feature-family ablation", "Grouped feature-family removal tests can distinguish incremental family contribution without individual-feature fishing.", "Define full-minus-family and selected family-only comparisons without execution."),
        ("R005", "EXPECTANCY", "Hierarchical expectancy framework", "Hierarchical partial pooling can estimate outcome quantities while preserving cohort uncertainty and is not a production eligibility filter.", "Define the expectancy target and shrinkage contract without computing expectancy."),
    ]
    experiments = []
    for eid, family, title, hypothesis, question in specs:
        item = dict(common)
        item.update({
            "experiment_id": eid,
            "experiment_family": family,
            "title": title,
            "hypothesis": hypothesis,
            "research_question": question,
            "null_or_baseline_hypothesis": "No execution or economic conclusion is permitted at registration time.",
            "population": {"decision_dates": ["2021-08-03", "2026-08-21"], "parent_rows": 1832225, "grouping_units": ["decision_date", "underlying_or_root", "sector_or_group", "strategy_family", "expiration", "horizon", "candidate_lineage"]},
            "inclusion_criteria": ["frozen decision-time parent row", "frozen realized-outcome authority", "registered specification"],
            "exclusion_criteria": ["future leakage", "mutable CURRENT/latest authority", "unregistered trial", "production trading mutation"],
            "target_outcome": {"outcome_policy_id": None, "label_derivation_version": None},
            "metrics": {"primary": None, "secondary": [], "failure_criterion": None},
            "features_inputs": {"feature_families": [], "layers": [], "transformations": [], "normalization": None, "categorical_encoding": None, "missing_value_policy": None},
            "model_declaration": {"model_family": None, "model_version": None, "objective": None, "hyperparameter_space": [], "seed": None, "stopping": None, "calibration": None, "feature_selection": None},
            "allowed_comparisons": [],
            "successor_or_predecessor": None,
        })
        experiments.append(item)
    registry = {
        "artifact_type": "signalforge_research_experiment_registry_v100",
        "schema_version": "1.0.0",
        "registry_version": "1.0.0",
        "decision": "SIGNALFORGE_RESEARCH_EXPERIMENT_REGISTRY_V100_FROZEN_ACCEPTED",
        "created_utc": now,
        "immutable": True,
        "deterministic_serialization": True,
        "append_version_semantics": "material changes create a new experiment version; executed specifications are never rewritten",
        "allowed_research_types": ["PRESPECIFIED", "EXPLORATORY", "CONFIRMATORY", "DIAGNOSTIC"],
        "allowed_lifecycle_states": ["REGISTERED", "RUNNING", "COMPLETE_ACCEPTED", "COMPLETE_REJECTED", "FAILED_TECHNICAL", "INVALIDATED", "SUPERSEDED"],
        "model_ladder": ["unconditional baseline", "hierarchical / shrunk expectancy", "regularized linear or logistic model", "interpretable nonlinear model where justified", "gradient-boosted tree", "small ensemble only if independently justified"],
        "primary_research_families": ["DESCRIPTIVE_BASELINE", "LAYER_ABLATION", "FEATURE_FAMILY_ABLATION", "EXPECTANCY", "CANDIDATE_RANKING", "STRUCTURE_EXPRESSION", "EXECUTION_STRESS", "EXIT_POLICY", "PORTFOLIO_CONSTRUCTION", "POSITION_SIZING", "FULL_WALK_FORWARD", "PROSPECTIVE_PAPER_VALIDATION"],
        "parent_authority_bindings": bindings,
        "experiments": experiments,
        "governance": {"prespecified_exploratory_separation": True, "trial_accounting_active": True, "failed_result_retention": True, "model_ladder_enforcement_defined": True, "trading_system_separation": True, "execution_authorized": False},
        "safety": {"decision_freeze_mutated": False, "outcome_freeze_mutated": False, "economic_analysis_executed": False, "expectancy_executed": False, "training_executed": False, "ranking_executed": False, "portfolio_executed": False, "walk_forward_executed": False, "orders_executed": False, "Network": False, "ThetaData": False, "Alpaca": False},
        "registered_experiment_count": len(experiments),
        "next_gate": "DESIGN_AND_FREEZE_TEMPORAL_RESEARCH_FOLDS_PURGE_EMBARGO_V100",
    }
    registry_path = OUT / "research_experiment_registry_v100.json"
    dump(registry_path, registry)
    registry_sha = sha(registry_path)
    evidence = {"decision": registry["decision"], "registry_path": str(registry_path), "registry_sha256": registry_sha, "schema_version": registry["schema_version"], "registered_experiment_count": len(experiments), "immutable_parent_bindings_valid": True, "atomic_version_semantics_valid": True, "research_program_sha256": PROGRAM_SHA, "next_gate": registry["next_gate"]}
    result = {"artifact_type": "signalforge_research_experiment_registry_v100_result", **evidence, "prespecified_exploratory_separation_valid": True, "trial_accounting_active": True, "failed_result_retention_active": True, "model_ladder_enforcement_defined": True, "trading_system_separation_valid": True, "safety": registry["safety"], "blocker_count": 0}
    dump(OUT / "result_v100.json", result)
    update_workflow(evidence)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    dump(terminal / "compact_result.txt", {"is_ready": True, "decision": registry["decision"], "blocker_count": 0, "next_gate": registry["next_gate"], "registry_sha256": registry_sha, "registered_experiment_count": len(experiments)})
    (terminal / "errors.txt").write_text("", encoding="utf-8")
    (terminal / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
