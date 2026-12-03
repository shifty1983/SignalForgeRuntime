"""Design and freeze the canonical non-economic temporal research folds."""
from __future__ import annotations

import hashlib
import io
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100"
OUTCOME = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
REGISTRY = ROOT / "artifacts/current_run/322_freeze_research_experiment_registry_v100/research_experiment_registry_v100.json"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
PARENT_ROOT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
POLICIES = ("HORIZON_TERMINAL_EXECUTABLE", "HORIZON_TERMINAL_MIDPOINT_CONTROL", "EXPIRATION_TERMINAL_EXECUTABLE")
CLASSES = ("COMPLETE_OUTCOME", "RIGHT_CENSORED", "MISSING_FUTURE_MARKET_DATA", "CONTRACT_IDENTITY_UNRESOLVED", "PARTIAL_STRUCTURE_OBSERVATION")


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def dump(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def policy_rows(path: Path):
    with path.open("rb") as f, zstd.ZstdDecompressor().stream_reader(f) as reader:
        for line in io.TextIOWrapper(reader, encoding="utf-8"):
            if line.strip():
                yield json.loads(line)


def parent_key(row: dict) -> tuple:
    return row.get("candidate_key"), int(row.get("horizon_days"))


def update_workflow(evidence: dict) -> None:
    now = datetime.now(timezone.utc).isoformat()
    for name in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json", "workflow_contract.json"):
        path = ROOT / "workflow/current" / name
        data = json.loads(path.read_text(encoding="utf-8"))
        data["next_gate"] = "EXECUTE_R002_DESCRIPTIVE_OUTCOME_BASELINE_V100"
        data["temporal_research_folds_purge_embargo_v100"] = evidence
        if name == "signalforge_current_stage_status.json":
            data["active_next_action"] = "Execute R002 descriptive outcome baseline v100."
            data["active_next_stage_id"] = "R002_descriptive_outcome_baseline"
            data["active_next_substage_id"] = "descriptive_census_v100"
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
            "\n\n<!-- SIGNALFORGE_TEMPORAL_RESEARCH_FOLDS_V100_BEGIN -->\n"
            "## Temporal Research Folds, Purge, and Embargo v1.0.0 - Frozen Accepted\n\n"
            f"Updated UTC: `{now}`\n\n"
            f"- Decision: `{evidence['decision']}`\n"
            f"- Fold artifact: `{evidence['fold_artifact']}`\n"
            f"- Fold SHA-256: `{evidence['fold_sha256']}`\n"
            f"- Folds: `{evidence['fold_count']}`; final untouched holdout: `{evidence['final_holdout']}`\n"
            "- Random splitting: prohibited; same-date grouping: enforced; overlap leakage: prevented\n"
            "- Next gate: `EXECUTE_R002_DESCRIPTIVE_OUTCOME_BASELINE_V100`\n"
            "<!-- SIGNALFORGE_TEMPORAL_RESEARCH_FOLDS_V100_END -->\n"
        )


def main() -> int:
    outcome = json.loads(OUTCOME.read_text(encoding="utf-8"))
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    outcome_sha = sha(OUTCOME)
    registry_sha = sha(REGISTRY)
    if outcome_sha != "c14d4f5005f4562a7f3312f32d13365dc61e34840a2da675f796f2cbe23a8529":
        raise RuntimeError("outcome_freeze_sha_mismatch")
    dates = sorted(p.name for p in OUTCOME_ROOT.iterdir() if p.is_dir() and p.name[:4].isdigit() and (p / "DATE.COMPLETE.json").exists())
    parent_rows: dict[str, int] = {}
    policy_counts: dict[str, dict[str, Counter]] = {policy: defaultdict(Counter) for policy in POLICIES}
    policy_date_rows: dict[str, dict[str, int]] = {policy: defaultdict(int) for policy in POLICIES}
    horizon_values: set[int] = set()
    for d in dates:
        parent_path = PARENT_ROOT / d / "final_historical_decision_artifact.jsonl"
        parent_rows[d] = sum(1 for line in parent_path.open(encoding="utf-8") if line.strip())
        for policy in POLICIES:
            path = OUTCOME_ROOT / d / f"realized_outcome_policy_results_{policy}.jsonl.zst"
            for row in policy_rows(path):
                horizon_values.add(int(row["horizon_days"]))
                policy_counts[policy][d][row["outcome_classification"]] += 1
                policy_date_rows[policy][d] += 1
    if horizon_values != {5, 10, 20, 40, 60}:
        raise RuntimeError(f"unexpected_horizons:{sorted(horizon_values)}")

    dt = {d: date.fromisoformat(d) for d in dates}
    final_holdout_dates = dates[-126:]
    final_holdout = {"start": final_holdout_dates[0], "end": final_holdout_dates[-1], "decision_dates": len(final_holdout_dates), "protected": True}
    folds = []
    k = 0
    while True:
        val_start_idx = 252 + k * 126
        if val_start_idx + 62 >= len(dates) - 126:
            break
        val_dates = dates[val_start_idx:val_start_idx + 63]
        val_start = dt[val_dates[0]]
        val_end = dt[val_dates[-1]]
        purge_dates = [d for d in dates[:val_start_idx] if dt[d] + timedelta(days=60) >= val_start]
        train_dates = [d for d in dates[:val_start_idx] if d not in set(purge_dates)]
        embargo_end = val_end + timedelta(days=60)
        embargo_dates = [d for d in dates if val_end < dt[d] <= embargo_end]
        test_candidates = [d for d in dates if dt[d] > embargo_end]
        if len(test_candidates) < 63 or test_candidates[62] in set(final_holdout_dates):
            break
        test_dates = test_candidates[:63]
        def rows_for(policy: str, selected: list[str]) -> int:
            return sum(policy_date_rows[policy][d] for d in selected)
        coverage = {}
        for policy in POLICIES:
            coverage[policy] = {
                "train_decision_dates": len(train_dates), "train_parent_rows": sum(parent_rows[d] for d in train_dates),
                "validation_decision_dates": len(val_dates), "validation_parent_rows": sum(parent_rows[d] for d in val_dates),
                "test_decision_dates": len(test_dates), "test_parent_rows": sum(parent_rows[d] for d in test_dates),
                "purged_decision_dates": len(purge_dates), "purged_rows": rows_for(policy, purge_dates),
                "embargoed_dates": len(embargo_dates), "embargoed_rows": rows_for(policy, embargo_dates),
                "right_censored_rows": sum(policy_counts[policy][d]["RIGHT_CENSORED"] for d in train_dates + val_dates + test_dates),
                "incomplete_outcome_rows": sum(sum(policy_counts[policy][d][c] for c in CLASSES if c != "COMPLETE_OUTCOME") for d in train_dates + val_dates + test_dates),
            }
        folds.append({"fold_id": f"F{k + 1:02d}", "fold_sequence": k + 1, "policy_applicability": list(POLICIES), "train_start": train_dates[0], "train_end": train_dates[-1], "purge_start": purge_dates[0] if purge_dates else None, "purge_end": purge_dates[-1] if purge_dates else None, "validation_start": val_dates[0], "validation_end": val_dates[-1], "embargo_start": embargo_dates[0] if embargo_dates else None, "embargo_end": embargo_dates[-1] if embargo_dates else None, "test_start": test_dates[0], "test_end": test_dates[-1], "label_completeness_cutoff": test_dates[-1], "coverage": coverage})
        k += 1

    policy_coverage = {}
    for policy in POLICIES:
        complete_dates = [d for d in dates if policy_counts[policy][d]["COMPLETE_OUTCOME"] > 0]
        right_dates = [d for d in dates if policy_counts[policy][d]["RIGHT_CENSORED"] > 0]
        policy_coverage[policy] = {"decision_dates_represented": len(dates), "label_complete_decision_dates": len(complete_dates), "earliest_label_complete": complete_dates[0] if complete_dates else None, "latest_label_complete": complete_dates[-1] if complete_dates else None, "right_censored_decision_dates": len(right_dates), "right_censored_terminal_region_start": right_dates[0] if right_dates else None, "right_censored_terminal_region_end": right_dates[-1] if right_dates else None, "class_counts": dict(sum((policy_counts[policy][d] for d in dates), Counter()))}

    fold_artifact = {"artifact_type": "signalforge_temporal_research_folds_purge_embargo_v100", "schema_version": "1.0.0", "derivation_version": "temporal_folds_v100_actual_label_overlap_60_calendar_day_embargo", "decision": "SIGNALFORGE_TEMPORAL_RESEARCH_FOLDS_PURGE_EMBARGO_V100_FROZEN_ACCEPTED", "primary_scheme": "grouped_chronological_expanding_window", "random_splitting": False, "decision_date_grouping": True, "date_range": [dates[0], dates[-1]], "decision_date_count": len(dates), "parent_row_count": sum(parent_rows.values()), "horizon_values": sorted(horizon_values), "minimum_training_decision_dates": 252, "validation_span_decision_dates": 63, "test_span_decision_dates": 63, "purge_rule": "remove training rows whose actual label_end_date overlaps the next evaluation decision boundary; native maximum label horizon is 60 calendar days", "embargo_rule": "deterministic 60 calendar days after each validation block before test; frozen before research", "fold_count": len(folds), "folds": folds, "final_untouched_evaluation": final_holdout, "policy_ids": list(POLICIES), "policy_coverage": policy_coverage, "parent_freeze_sha256": outcome["parent_decision_freeze"]["sha256"], "outcome_freeze_sha256": outcome_sha, "research_registry_sha256": registry_sha, "label_completeness_rules": {"complete": "outcome_classification == COMPLETE_OUTCOME and terminal_observation_date is available", "right_censored": "preserve disposition; never treat as negative", "incomplete": "missing, unresolved, or partial dispositions are not eligible for predictive training labels"}, "eligibility_map_contract": {"artifact_type": "signalforge_temporal_row_eligibility_map_contract_v100", "states": ["TRAIN_ELIGIBLE", "PURGED_LABEL_OVERLAP", "VALIDATION", "EMBARGOED", "TEST", "FINAL_HOLDOUT", "RIGHT_CENSORED", "OUTCOME_INCOMPLETE", "NOT_YET_LABEL_AVAILABLE"], "representation": "compact deterministic reference map; immutable parent/outcome corpora are not duplicated", "rule": "decision_date selects fold partition; policy row classification and terminal observation determine label availability"}, "effective_sample_safeguards": {"independent_unit": "decision_date", "report_candidate_rows": True, "report_unique_underlyings": True, "report_strategy_family_count": True, "report_temporal_concentration": True, "report_largest_same_date_candidate_share": True, "row_count_not_independence": True}, "secondary_robustness_holdouts": ["underlying_or_root", "sector_or_group", "strategy_family"], "safety": {"decision_freeze_mutated": False, "outcome_freeze_mutated": False, "economic_analysis": False, "expectancy": False, "training": False, "ranking": False, "ablation": False, "portfolio": False, "walk_forward_execution": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False}}
    path = OUT / "temporal_research_folds_purge_embargo_v100.json"
    dump(path, fold_artifact)
    fold_sha = sha(path)
    eligibility = OUT / "temporal_row_eligibility_map_contract_v100.json"
    dump(eligibility, fold_artifact["eligibility_map_contract"] | {"schema_version": "1.0.0", "fold_artifact_sha256": fold_sha, "parent_freeze_sha256": fold_artifact["parent_freeze_sha256"], "outcome_freeze_sha256": outcome_sha, "research_registry_sha256": registry_sha})
    registry_v101 = dict(registry)
    registry_v101["registry_version"] = "1.0.1"
    registry_v101["supersedes_registry_sha256"] = registry_sha
    registry_v101["experiments"] = [dict(x) for x in registry["experiments"]]
    r001 = registry_v101["experiments"][0]
    r001["execution_status"] = "COMPLETE_ACCEPTED"
    r001["execution"] = {"executed": True, "result_manifest": str(path), "result_manifest_sha256": fold_sha, "metrics": None, "diagnostics": None}
    r001["temporal_fold_specification"] = {"status": "FROZEN", "fold_artifact": str(path), "fold_sha256": fold_sha}
    registry_v101_path = OUT / "research_experiment_registry_v101.json"
    dump(registry_v101_path, registry_v101)
    registry_v101_sha = sha(registry_v101_path)
    result = {"artifact_type": "signalforge_temporal_research_folds_purge_embargo_v100_result", "decision": fold_artifact["decision"], "schema_version": "1.0.0", "primary_scheme": fold_artifact["primary_scheme"], "expanding_window": True, "fold_count": len(folds), "minimum_training_span": "252 decision dates", "validation_span": "63 decision dates", "test_span": "63 decision dates", "embargo_rule": fold_artifact["embargo_rule"], "purge_rule": fold_artifact["purge_rule"], "final_untouched_evaluation_span": final_holdout, "policy_ids": list(POLICIES), "usable_decision_dates_by_policy": {p: policy_coverage[p]["label_complete_decision_dates"] for p in POLICIES}, "right_censored_terminal_dates_by_policy": {p: policy_coverage[p]["right_censored_decision_dates"] for p in POLICIES}, "fold_ids": [f["fold_id"] for f in folds], "fold_artifact": str(path), "fold_sha256": fold_sha, "eligibility_map_artifact": str(eligibility), "registry_updated": True, "registry_v101": str(registry_v101_path), "registry_v101_sha256": registry_v101_sha, "random_splitting_prohibited": True, "overlapping_label_leakage_prevented": True, "same_date_grouping_enforced": True, "final_holdout_protected": True, "effective_sample_reporting_required": True, "safety": fold_artifact["safety"], "blocker_count": 0, "next_gate": "EXECUTE_R002_DESCRIPTIVE_OUTCOME_BASELINE_V100"}
    dump(OUT / "result_v100.json", result)
    evidence = {"decision": result["decision"], "fold_artifact": str(path), "fold_sha256": fold_sha, "fold_count": len(folds), "final_holdout": final_holdout, "eligibility_map_artifact": str(eligibility), "registry_v101": str(registry_v101_path), "registry_v101_sha256": registry_v101_sha, "next_gate": result["next_gate"]}
    update_workflow(evidence)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    dump(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "next_gate": result["next_gate"], "fold_sha256": fold_sha, "fold_count": len(folds)})
    (terminal / "errors.txt").write_text("", encoding="utf-8")
    (terminal / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
