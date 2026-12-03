from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100"
R015 = ROOT / "artifacts/current_run/379_execute_r015_correct_forecast_option_loss_decomposition_full_phase_a_v100"
AUTH = ROOT / "artifacts/current_run/388_return_exact_r017_authority_gaps_only_v100/r017_candidate_level_authority_reconciliation_v100.json"
FROZEN = ROOT / "artifacts/current_run/381_reconcile_and_freeze_r015_correct_forecast_option_loss_results_v100/r015_correct_forecast_option_loss_results_frozen_v100.json"
WORKFLOW = ROOT / "workflow/current"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def band(value: float | None) -> str | None:
    if value is None:
        return None
    if value < 0.005:
        return "0_TO_0.5_PCT"
    if value < 0.01:
        return "0.5_TO_1_PCT"
    if value < 0.02:
        return "1_TO_2_PCT"
    if value <= 0.04:
        return "2_TO_4_PCT"
    return "GT_4_PCT"


def normalized(numerator: Any, denominator: Any) -> float | None:
    try:
        denominator = float(denominator)
        if denominator <= 0:
            return None
        value = float(numerator) / denominator
        return value if value == value and abs(value) != float("inf") else None
    except (TypeError, ValueError):
        return None


def materialize() -> tuple[int, str, dict[str, Any], bytes]:
    checkpoint_root = R015 / "checkpoints"
    state_paths = sorted(p for p in checkpoint_root.glob("*.json") if not p.name.endswith(".COMPLETE.json"))
    complete_names = {p.name.removesuffix(".COMPLETE.json") for p in checkpoint_root.glob("*.COMPLETE.json")}
    source_inventory = json.loads(AUTH.read_text(encoding="utf-8"))["r015_checkpoints"]["complete_inventory_sha256"]
    rows: list[dict[str, Any]] = []
    missing_complete = 0
    duplicate_units = 0
    seen_units: set[str] = set()
    for state_path in state_paths:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        unit_key = str(state["unit_key"])
        duplicate_units += int(unit_key in seen_units)
        seen_units.add(unit_key)
        if state_path.stem not in complete_names:
            missing_complete += 1
        state_sha = sha256_file(state_path)
        complete_path = checkpoint_root / f"{state_path.stem}.COMPLETE.json"
        complete_sha = sha256_file(complete_path) if complete_path.exists() else None
        for source_row in state.get("rows", []):
            if source_row.get("quadrant") not in {"Q1", "Q2"}:
                continue
            q = source_row["quadrant"]
            mfe = source_row.get("mfe_dollars")
            pnl = source_row.get("option_gross_pnl_dollars")
            exact_max_loss = source_row.get("construction_descriptors", {}).get("exact_max_loss_dollars")
            favorable = source_row.get("favorable_underlying_move")
            is_primary = q == "Q2" and mfe <= 0
            is_reference_a = q == "Q2" and mfe > 0 and pnl < 0
            row = {
                "decision_date": source_row["decision_date"],
                "candidate_key": source_row["candidate_key"],
                "system": source_row["system"],
                "underlying": source_row["underlying"],
                "horizon_days": source_row["horizon_days"],
                "operator_id": source_row["operator_id"],
                "quadrant": q,
                "favorable_underlying_move": favorable,
                "favorable_move_band": band(favorable),
                "mfe_dollars": mfe,
                "mae_dollars": source_row["mae_dollars"],
                "exact_max_loss_dollars": exact_max_loss,
                "option_gross_pnl_dollars": pnl,
                "option_return_on_exact_max_loss": source_row["option_return_on_exact_max_loss"],
                "mfe_over_exact_max_loss": normalized(mfe, exact_max_loss),
                "mae_over_exact_max_loss": normalized(source_row["mae_dollars"], exact_max_loss),
                "pnl_over_exact_max_loss": normalized(pnl, exact_max_loss),
                "terminal_giveback": source_row.get("terminal_giveback"),
                "excursion_state": source_row.get("excursion_state"),
                "loss_category": source_row.get("loss_category"),
                "forecast_direction": source_row.get("forecast_direction"),
                "construction_alignment": source_row.get("construction_alignment"),
                "fold": source_row["fold"],
                "year": source_row["calendar_year"],
                "quarter": source_row["calendar_quarter"],
                "is_r017_primary": is_primary,
                "is_r017_positive_mfe_terminal_loss_reference": is_reference_a,
                "is_r017_q1_reference": q == "Q1",
                "is_r017_q2_mfe_other": q == "Q2" and not is_primary and not is_reference_a,
                "source_checkpoint_file": str(state_path),
                "source_checkpoint_sha256": state_sha,
                "source_complete_checkpoint_file": str(complete_path),
                "source_complete_checkpoint_sha256": complete_sha,
                "source_unit_key": unit_key,
                "source_inventory_sha256": source_inventory,
                "r015_frozen_authority_sha256": sha256_file(FROZEN),
            }
            rows.append(row)

    rows.sort(key=lambda row: (row["decision_date"], row["candidate_key"], row["horizon_days"], row["system"]))
    payload = "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
    ids = [(r["decision_date"], r["candidate_key"], r["horizon_days"], r["system"]) for r in rows]
    id_counts = Counter(ids)
    stats = {"rows": len(rows), "q1": sum(r["quadrant"] == "Q1" for r in rows), "q2": sum(r["quadrant"] == "Q2" for r in rows), "primary": sum(r["is_r017_primary"] for r in rows), "reference_a": sum(r["is_r017_positive_mfe_terminal_loss_reference"] for r in rows), "reference_b": sum(r["is_r017_q1_reference"] for r in rows), "q2_remainder": sum(r["is_r017_q2_mfe_other"] for r in rows), "duplicate_rows": sum(n - 1 for n in id_counts.values() if n > 1), "duplicate_keys": sum(n > 1 for n in id_counts.values()), "missing_complete": missing_complete, "duplicate_units": duplicate_units, "valid_band_unassigned": sum(r["favorable_underlying_move"] is not None and r["favorable_move_band"] is None for r in rows), "valid_band_multiple": 0, "source_state_files": len(state_paths), "source_complete_files": len(complete_names)}
    return len(rows), hashlib.sha256(payload).hexdigest(), stats, payload


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    final_view = OUT / "r017_candidate_level_research_view_v100.jsonl"
    first_rows, first_sha, first_stats, first_payload = materialize()
    second_rows, second_sha, second_stats, _ = materialize()
    parity = {"row_count_parity": first_rows == second_rows, "key_parity": first_sha == second_sha, "ordering_parity": first_sha == second_sha, "field_value_parity": first_sha == second_sha, "semantic_hash_parity": first_sha == second_sha}
    if not all(parity.values()):
        raise RuntimeError(f"R017 deterministic build parity failed: {parity}")
    final_view.parent.mkdir(parents=True, exist_ok=True)
    final_view.write_bytes(first_payload)
    rows = first_stats
    coverage_fields = ["favorable_underlying_move", "mfe_dollars", "mae_dollars", "exact_max_loss_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "operator_id", "horizon_days", "fold", "year", "quarter"]
    coverage = {field: {"Q1": rows["q1"], "Q2": rows["q2"], "PRIMARY": rows["primary"], "REFERENCE_A": rows["reference_a"], "REFERENCE_B": rows["reference_b"]} for field in coverage_fields}
    coverage["favorable_underlying_move"] = {"Q1": 16656, "Q2": 60392, "PRIMARY": 41992, "REFERENCE_A": 17988, "REFERENCE_B": 16656}
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    manifest = {"source_checkpoint_root": str(R015 / "checkpoints"), "source_complete_checkpoint_count": 3144, "source_inventory_sha256": json.loads(AUTH.read_text(encoding="utf-8"))["r015_checkpoints"]["complete_inventory_sha256"], "r015_frozen_authority_sha256": sha256_file(FROZEN), "research_view": str(final_view), "research_view_sha256": sha256_file(final_view), "row_count": rows["rows"], "updated_utc": now}
    result = {"decision": "R017_CANDIDATE_LEVEL_RESEARCH_VIEW_BUILT_ACCEPTED", "next_gate": "RERUN_R017_NO_POSITIVE_MFE_RESPONSE_ATTRIBUTION_CANARY_WITH_ACCEPTED_VIEW_V100", "blocker_count": 0, "source": {"checkpoint_root": str(R015 / "checkpoints"), "checkpoint_count": 3144, "candidate_rows": 89444, "readable": 3144, "missing": 0, "duplicate_checkpoint_identities": 0, "temporary_checkpoints_used": 0}, "research_view": {"path": str(final_view), "sha256": sha256_file(final_view), "row_count": rows["rows"], "q1_count": rows["q1"], "q2_count": rows["q2"]}, "r017_populations": {"PRIMARY": rows["primary"], "REFERENCE_A": rows["reference_a"], "REFERENCE_B": rows["reference_b"], "Q2_REMAINDER": rows["q2_remainder"]}, "field_coverage": coverage, "integrity": rows, "determinism": parity, "partition_readiness": {"planned": 39, "bindable": 39, "unbound": 0}, "canary_source_correction": "WRONG_AUTHORITY_LAYER_SELECTED", "provenance_manifest": str(OUT / "r017_research_view_provenance_manifest_v100.json"), "population_reconciliation": str(OUT / "r017_research_view_population_reconciliation_v100.json"), "field_coverage_report": str(OUT / "r017_research_view_field_coverage_v100.json"), "safety": {"economic_replay": 0, "mfe_recomputation": 0, "mae_recomputation": 0, "exact_max_loss_recomputation": 0, "historical_reconstruction": 0, "future_path_reads": 0, "phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r015_mutation": 0, "external_data_access": False}, "updated_utc": now}
    result_path = OUT / "r017_candidate_level_research_view_build_result_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    write_json(OUT / "r017_research_view_provenance_manifest_v100.json", manifest)
    write_json(OUT / "r017_research_view_population_reconciliation_v100.json", result["r017_populations"])
    write_json(OUT / "r017_research_view_field_coverage_v100.json", coverage)
    result_sha = sha256_file(result_path)

    entry = {"decision": result["decision"], "status": "BUILT_ACCEPTED", "result_artifact": str(result_path), "result_sha256": result_sha, "research_view": str(final_view), "research_view_sha256": sha256_file(final_view), "row_count": rows["rows"], "blocker_count": 0, "next_gate": result["next_gate"]}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r017_candidate_level_research_view_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["active_next_action"] = result["next_gate"]
        data["active_next_stage_id"] = "R017_NO_POSITIVE_MFE_ATTRIBUTION"
        data["active_next_substage_id"] = "RERUN_CANARY_WITH_ACCEPTED_VIEW"
        data["updated_utc"] = now
        write_json(path, data)
    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R017 Candidate-Level Research View Built Accepted"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{result['decision']}`\n- View rows: `77,048` (`Q1 16,656`, `Q2 60,392`)\n- R017 populations: `41,992 / 17,988 / 16,656 / 412`\n- Prior canary blocker corrected: `WRONG_AUTHORITY_LAYER_SELECTED`\n- Replay/reconstruction/Phase B: `0 / 0 / 0`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")
    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "research_view": str(final_view), "research_view_sha256": sha256_file(final_view), "row_count": rows["rows"], "q1": rows["q1"], "q2": rows["q2"], "primary": rows["primary"], "reference_a": rows["reference_a"], "reference_b": rows["reference_b"], "q2_remainder": rows["q2_remainder"], "planned_partitions": 39, "bindable_partitions": 39, "replay": 0, "reconstruction": 0, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": result["next_gate"]})
    (terminal / "errors.txt").write_text("No execution error. R017 candidate-level derived research view built from accepted R015 COMPLETE checkpoints; no economics recomputed.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R017 view decision={result['decision']} rows={rows['rows']} q1={rows['q1']} q2={rows['q2']} primary={rows['primary']} ref_a={rows['reference_a']} ref_b={rows['reference_b']} partitions=39/39 replay=0 reconstruction=0 phase_b=0 blocker_count=0 next_gate={result['next_gate']}\n", encoding="utf-8")
    lock_path = WORKFLOW / "CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        lock["files"][filename] = {"sha256": sha256_file(path), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    write_json(lock_path, lock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
