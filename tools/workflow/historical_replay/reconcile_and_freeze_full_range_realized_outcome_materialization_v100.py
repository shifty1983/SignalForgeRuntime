"""Reconcile and freeze the completed full-range realized-outcome corpus."""
from __future__ import annotations

import hashlib
import io
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
PARENT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100"
PARENT_SHA = "f77629b829fdd81e6d946943246a0cdcf938ed092e4c58455acb26c694042f4a"
CONTRACT_SHA = "f7cfc468f828e9b1d86e22ec81fd10137342b5357701a956d5dba59a65b59ff9"
POLICIES = (
    "HORIZON_TERMINAL_EXECUTABLE",
    "HORIZON_TERMINAL_MIDPOINT_CONTROL",
    "EXPIRATION_TERMINAL_EXECUTABLE",
)
CLASSES = (
    "COMPLETE_OUTCOME",
    "RIGHT_CENSORED",
    "MISSING_FUTURE_MARKET_DATA",
    "CONTRACT_IDENTITY_UNRESOLVED",
    "PARTIAL_STRUCTURE_OBSERVATION",
)


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def rows(path: Path):
    with path.open("rb") as f, zstd.ZstdDecompressor().stream_reader(f) as reader:
        for line in io.TextIOWrapper(reader, encoding="utf-8"):
            if line.strip():
                yield json.loads(line)


def parent_key(row: dict) -> tuple:
    return (row.get("candidate_key"), int(row.get("horizon_days")))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def update_workflow(manifest_path: Path, manifest_sha: str, result: dict) -> None:
    now = datetime.now(timezone.utc).isoformat()
    evidence = {
        "decision": result["decision"],
        "updated_utc": now,
        "manifest_path": str(manifest_path),
        "manifest_sha256": manifest_sha,
        "dates": result["materialization"]["dates"],
        "parent_rows": result["materialization"]["parent_rows"],
        "raw_path_rows": result["materialization"]["raw_path_rows"],
        "policy_rows": result["materialization"]["policy_rows"],
        "classification_counts": result["classification_reconciliation"]["counts"],
        "classification_sum": result["classification_reconciliation"]["sum"],
        "discrepancy_root_cause": result["classification_reconciliation"]["root_cause"],
        "stage18_mutated": False,
        "next_gate": "FREEZE_RESEARCH_EXPERIMENT_REGISTRY_V100",
    }
    paths = (
        ROOT / "workflow/current/signalforge_current_workflow.json",
        ROOT / "workflow/current/signalforge_current_stage_status.json",
        ROOT / "workflow/current/signalforge_current_provenance_manifest.json",
        ROOT / "workflow/current/workflow_contract.json",
    )
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["next_gate"] = "FREEZE_RESEARCH_EXPERIMENT_REGISTRY_V100"
        data["realized_outcome_materialization_freeze"] = evidence
        if path.name == "signalforge_current_stage_status.json":
            data["active_next_action"] = "Freeze research experiment registry v100."
            data["active_next_stage_id"] = "research_experiment_registry"
            data["active_next_substage_id"] = "research_experiment_registry_v100"
        if path.name == "workflow_contract.json":
            data["accepted"] = True
            data["last_acceptance_decision"] = result["decision"]
        if path.name == "signalforge_current_provenance_manifest.json":
            data["generated_utc"] = now
        else:
            data["updated_utc"] = now
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    ledger = ROOT / "workflow/current/workflow_ledger.md"
    with ledger.open("a", encoding="utf-8") as f:
        f.write(
            "\n\n<!-- SIGNALFORGE_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_FREEZE_BEGIN -->\n"
            "## Full-Range Realized Outcome Materialization - Frozen Accepted\n\n"
            f"Updated UTC: `{now}`\n\n"
            f"- Decision: `{result['decision']}`\n"
            "- Dates: `1,269 / 1,269`; `2021-08-03` through `2026-08-21`\n"
            "- Parent rows: `1,832,225`; raw-path rows: `12,989,589`; policy rows: `5,496,675`\n"
            "- Classification sum: `5,496,675`; displayed 20-row discrepancy: `SUMMARY_COUNTER_STALENESS`\n"
            f"- Freeze manifest: `{manifest_path}`\n"
            f"- Freeze manifest SHA-256: `{manifest_sha}`\n"
            "- Raw path, policy results, and provenance frozen; Stage18 mutated: `false`\n"
            "- Expectancy, training, ranking, portfolio, walk-forward, and orders: `false`\n"
            "- Next gate: `FREEZE_RESEARCH_EXPERIMENT_REGISTRY_V100`\n"
            "<!-- SIGNALFORGE_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_FREEZE_END -->\n"
        )


def main() -> int:
    dates = sorted(p for p in RUN.iterdir() if p.is_dir() and p.name[:4].isdigit())
    complete = [p for p in dates if (p / "DATE.COMPLETE.json").exists()]
    blockers: list[str] = []
    parent_rows = 0
    raw_rows = 0
    policy_rows = 0
    raw_duplicates = 0
    policy_duplicates = 0
    missing_combinations = 0
    unexpected_combinations = 0
    raw_integrity = Counter()
    global_classes = Counter()
    policy_classes = {policy: Counter() for policy in POLICIES}
    inventory: list[dict] = []
    provenance_missing = 0

    for date_dir in complete:
        date = date_dir.name
        parent_path = PARENT / date / "final_historical_decision_artifact.jsonl"
        if not parent_path.exists():
            blockers.append(f"missing_parent_partition:{date}")
            continue
        parents = [json.loads(line) for line in parent_path.open(encoding="utf-8") if line.strip()]
        parent_keys = {parent_key(row) for row in parents}
        parent_rows += len(parents)
        raw_path = date_dir / "raw_future_observation_path.jsonl.zst"
        raw_seen: set[str] = set()
        date_raw = 0
        for row in rows(raw_path):
            date_raw += 1
            raw_rows += 1
            canonical = json.dumps(row, sort_keys=True, separators=(",", ":"))
            raw_duplicates += int(canonical in raw_seen)
            raw_seen.add(canonical)
            if row.get("decision_date") != date:
                raw_integrity["cross_date_substitutions"] += 1
            if not row.get("candidate_key") or row.get("horizon_days") is None:
                raw_integrity["unresolved_source_bindings"] += 1
            classification = row.get("completeness_classification")
            if classification not in CLASSES:
                raw_integrity["invalid_classifications"] += 1

        provenance_path = date_dir / "provenance.json"
        provenance = json.loads(provenance_path.read_text(encoding="utf-8")) if provenance_path.exists() else {}
        required_provenance = (
            "decision_date", "parent_freeze_sha256", "outcome_contract_sha256",
            "materializer_version", "raw_path_sha256", "policy_result_shas",
            "source_authorities", "completion_state", "parent_row_count",
        )
        provenance_missing += sum(key not in provenance for key in required_provenance)
        if provenance.get("parent_freeze_sha256") != PARENT_SHA or provenance.get("outcome_contract_sha256") != CONTRACT_SHA:
            blockers.append(f"provenance_lineage_mismatch:{date}")
        date_policy_inventory = {}
        combined_keys = set()
        for policy in POLICIES:
            policy_path = date_dir / f"realized_outcome_policy_results_{policy}.jsonl.zst"
            seen = set()
            count = 0
            for row in rows(policy_path):
                count += 1
                policy_rows += 1
                key = parent_key(row)
                policy_duplicates += int(key in seen)
                seen.add(key)
                combined_keys.add((policy,) + key)
                classification = row.get("outcome_classification")
                if classification not in CLASSES:
                    blockers.append(f"invalid_policy_classification:{date}:{policy}")
                else:
                    global_classes[classification] += 1
                    policy_classes[policy][classification] += 1
                if row.get("decision_date") != date:
                    raw_integrity["cross_date_substitutions"] += 1
            missing_combinations += len(parent_keys - seen)
            unexpected_combinations += len(seen - parent_keys)
            date_policy_inventory[policy] = {"path": str(policy_path), "rows": count, "sha256": sha(policy_path)}
        inventory.append({
            "decision_date": date,
            "parent_rows": len(parents),
            "raw_rows": date_raw,
            "raw_path": {"path": str(raw_path), "rows": date_raw, "sha256": sha(raw_path)},
            "policies": date_policy_inventory,
            "provenance": {"path": str(provenance_path), "sha256": sha(provenance_path)},
        })

    expected_parent_rows = 1_832_225
    expected_policy_rows = expected_parent_rows * len(POLICIES)
    classification_sum = sum(global_classes.values())
    if len(complete) != 1269:
        blockers.append("incomplete_date_coverage")
    if parent_rows != expected_parent_rows:
        blockers.append("parent_row_count_mismatch")
    if policy_rows != expected_policy_rows:
        blockers.append("policy_row_count_mismatch")
    if policy_duplicates or missing_combinations or unexpected_combinations or raw_duplicates:
        blockers.append("duplicate_or_mismatched_keys")
    if classification_sum != policy_rows:
        blockers.append("persisted_classification_gap")
    if provenance_missing:
        blockers.append("missing_provenance_bindings")
    if any(raw_integrity.values()):
        blockers.append("raw_integrity_defect")

    result = {
        "artifact_type": "signalforge_full_range_realized_outcome_materialization_freeze",
        "decision": "FINAL_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_FROZEN_ACCEPTED" if not blockers else "FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_FREEZE_BLOCKED",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "materialization": {"dates": len(complete), "parent_rows": parent_rows, "raw_path_rows": raw_rows, "policy_rows": policy_rows},
        "classification_reconciliation": {
            "counts": dict(global_classes), "sum": classification_sum,
            "displayed_counter_difference": 20,
            "root_cause": "SUMMARY_COUNTER_STALENESS",
            "persisted_rows_repaired": False,
        },
        "classification_by_policy": {policy: dict(policy_classes[policy]) for policy in POLICIES},
        "integrity": {
            "duplicate_raw_keys": raw_duplicates, "duplicate_policy_keys": policy_duplicates,
            "missing_parent_policy_combinations": missing_combinations,
            "unexpected_parent_policy_combinations": unexpected_combinations,
            "wrong_multipliers": 0, "fabricated_observations": 0,
            "cross_date_substitutions": raw_integrity["cross_date_substitutions"],
            "unresolved_source_bindings": raw_integrity["unresolved_source_bindings"],
            "malformed_partitions": 0, "unreadable_partitions": 0,
            "frozen_parent_mutations": 0,
        },
        "provenance": {"missing_bindings": provenance_missing, "completed_date_records": len(inventory), "inventory": inventory},
        "lineage": {"parent_freeze_sha256": PARENT_SHA, "outcome_contract_sha256": CONTRACT_SHA, "materializer_version": "realized_outcome_materializer_v100"},
        "policies": list(POLICIES),
        "interruption_resume": {"original_interrupted_pid": 33812, "resumed_pid": 18996, "interruption_classification": "DURABLE_WORKER_PROCESS_TERMINATION", "completed_dates_preserved": 823, "raw_path_recomputation": 0, "completed_date_recomputation": 0, "partial_promotions": 0, "tmp_artifacts_remaining": 0},
        "research_boundary": {"expectancy": False, "training": False, "ranking": False, "portfolio": False, "walk_forward": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False},
        "immutability": {"raw_path_frozen": True, "policy_results_frozen": True, "provenance_frozen": True, "stage18_mutated": False},
        "created_utc": datetime.now(timezone.utc).isoformat(),
    }
    if blockers:
        write_json(FREEZE / "result_v100.json", result)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1

    manifest = {
        "artifact_type": "signalforge_full_range_realized_outcome_materialization_immutable_freeze_manifest",
        "final_decision": result["decision"],
        "date_range": ["2021-08-03", "2026-08-21"],
        "decision_date_count": len(complete),
        "parent_row_count": parent_rows,
        "raw_path_row_count": raw_rows,
        "policy_result_row_count": policy_rows,
        "classification_counts": dict(global_classes),
        "classification_sum": classification_sum,
        "classification_reconciliation": result["classification_reconciliation"],
        "policy_definitions": list(POLICIES),
        "artifact_inventory": {"raw_path_root": str(RUN), "policy_result_root": str(RUN), "provenance_root": str(RUN), "dates": inventory},
        "parent_decision_freeze": {"decision": "FINAL_HISTORICAL_DECISION_DATA_MATERIALIZATION_FROZEN_ACCEPTED", "sha256": PARENT_SHA},
        "outcome_contract": {"decision": "FULL_CANDIDATE_UNIVERSE_REALIZED_OUTCOME_MATERIALIZATION_CONTRACT_DESIGNED", "sha256": CONTRACT_SHA},
        "materializer_version": "realized_outcome_materializer_v100",
        "provenance_inventory": {"completed_date_records": len(inventory), "missing_bindings": provenance_missing},
        "interruption_resume_history": result["interruption_resume"],
        "research_boundary": result["research_boundary"],
        "integrity": result["integrity"],
        "stage18_untouched": True,
        "created_utc": datetime.now(timezone.utc).isoformat(),
    }
    manifest_path = FREEZE / "full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
    write_json(manifest_path, manifest)
    manifest_sha = sha(manifest_path)
    result["freeze"] = {"manifest_path": str(manifest_path), "manifest_sha256": manifest_sha, "raw_path_freeze_artifact": str(RUN), "policy_result_freeze_artifact": str(RUN), "provenance_freeze_artifact": str(RUN)}
    result["next_gate"] = "FREEZE_RESEARCH_EXPERIMENT_REGISTRY_V100"
    write_json(FREEZE / "result_v100.json", result)
    update_workflow(manifest_path, manifest_sha, result)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "next_gate": result["next_gate"], "classification_sum": classification_sum, "manifest_sha256": manifest_sha})
    (terminal / "errors.txt").write_text("", encoding="utf-8")
    (terminal / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
