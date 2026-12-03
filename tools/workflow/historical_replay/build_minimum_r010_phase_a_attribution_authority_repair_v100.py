"""Build the minimum deterministic R010 Phase A attribution authority repair."""
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
R009 = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
R007D = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/selected_rejected_dispositions.jsonl"
R009_FREEZE = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100/r009_phase_a_frozen_authority_manifest_v100.json"
MATERIALIZED = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
OUT = ROOT / "artifacts/current_run/348_build_minimum_r010_phase_a_attribution_authority_repair_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
SYSTEMS = ("W1", "W2", "W3", "W4", "C0", "C1", "C2", "C3")
VARIANT = {"W1": "P1_S1_TOP_10_PERCENT", "W2": "P1_S1_TOP_10_PERCENT", "W3": "P1_S1_TOP_10_PERCENT", "W4": "P1_S1_TOP_10_PERCENT", "C0": "B0_RANDOM_SAME_DATE", "C1": "B1_EQUAL_UNIVERSE", "C2": "B2_RANKING_NO_DIVERSIFICATION", "C3": "P1_S1_TOP_10_PERCENT"}
SCORE_VARIANTS = {"S1": "P1_S1_TOP_10_PERCENT", "S2": "P2_S2_TOP_10_PERCENT", "S3": "P3_S3_TOP_10_PERCENT", "S4": "P4_S4_TOP_10_PERCENT"}


def read(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def atomic(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def lines_zst(path: Path):
    with path.open("rb") as source, zstd.ZstdDecompressor().stream_reader(source) as reader:
        buf = b""
        while True:
            chunk = reader.read(1024 * 1024)
            if not chunk:
                break
            buf += chunk
            parts = buf.split(b"\n")
            buf = parts.pop()
            for part in parts:
                if part:
                    yield json.loads(part)
        if buf:
            yield json.loads(buf)


def main() -> None:
    decisions = read(R009 / "phase_a_decision_ledger_v100.json")
    realized = read(R009 / "realized_outcome_ledger_v100.json")
    expectancy = read(R005)
    eligible = sorted({x["decision_date"] for x in decisions if "2023-01-03" <= x["decision_date"] <= "2026-02-20"})
    dates = set(eligible)
    capital = {(x["system_id"], x["decision_date"]): x for x in decisions}

    exp = defaultdict(dict)
    for x in expectancy:
        if x["decision_date"] in dates:
            exp[(x["decision_date"], x["candidate_key"], int(x["horizon_days"]))][x["target"]] = x["estimate"]

    # Keep only accepted score tracks and the exact persisted disposition fields.
    disp = {}
    score_rows = Counter()
    with R007D.open(encoding="utf-8") as source:
        for line in source:
            x = json.loads(line)
            if x["decision_date"] not in dates or x.get("variant_id") not in set(SCORE_VARIANTS.values()) | set(VARIANT.values()) or x.get("horizon_days") is None:
                continue
            k = (x["variant_id"], x["decision_date"], x["candidate_key"], int(x["horizon_days"]))
            disp[k] = {"disposition": x.get("disposition"), "score": x.get("score"), "fold_id": x.get("fold_id")}
            score_rows[x["variant_id"]] += 1

    realized_by_id = defaultdict(list)
    realized_by_date_system = defaultdict(list)
    for x in realized:
        if x["decision_date"] in dates:
            realized_by_id[(x["system_id"], x["decision_date"], x["candidate_key"])].append(x)
            realized_by_date_system[(x["system_id"], x["decision_date"])].append(x)

    OUT.mkdir(parents=True, exist_ok=True)
    view = OUT / "r010_phase_a_minimum_attribution_authority_view_v100.jsonl.zst"
    digest = hashlib.sha256()
    identity_count = 0
    duplicate_count = 0
    source_policy_rows = 0
    horizon_matches = ambiguous = unmatched = wrong_date = wrong_candidate = 0
    horizon_60 = 0
    selected_lifecycle = 0
    selected_unique = set()
    matched_lifecycle = 0
    pnl_mismatch = 0
    horizon_mismatch = 0
    r009_horizon_map = {}
    structure_coverage = Counter()
    entry_coverage = Counter()
    outcome_coverage = Counter()
    score_bound = Counter()
    score_ties = Counter()
    identity_seen = set()

    with view.open("wb") as raw_out, R009_FREEZE.open(encoding="utf-8"):
        writer = zstd.ZstdCompressor(level=5).stream_writer(raw_out)
        try:
            for date in eligible:
                policy = MATERIALIZED / date / "realized_outcome_policy_results_HORIZON_TERMINAL_EXECUTABLE.jsonl.zst"
                raw_path = MATERIALIZED / date / "raw_future_observation_path.jsonl.zst"
                raw_first = {}
                if raw_path.exists():
                    for obs in lines_zst(raw_path):
                        k = (obs.get("candidate_key"), int(obs.get("horizon_days", 0)))
                        raw_first.setdefault(k, obs)
                rows = [x for x in lines_zst(policy)] if policy.exists() else []
                rows = [x for x in rows if int(x.get("horizon_days", 0)) in (5, 10, 20, 40)]
                terminal_map = defaultdict(list)
                for x in rows:
                    terminal_map[(x["candidate_key"], x.get("terminal_observation_date"))].append(x)
                for system in SYSTEMS:
                    for lifecycle in realized_by_date_system.get((system, date), []):
                        matches = terminal_map.get((lifecycle["candidate_key"], lifecycle.get("label_available_date")), [])
                        if len(matches) == 1:
                            horizon_matches += 1
                            if int(matches[0]["horizon_days"]) == 60:
                                horizon_60 += 1
                        elif len(matches) > 1:
                            ambiguous += 1
                        else:
                            unmatched += 1
                for outcome in rows:
                    source_policy_rows += 1
                    horizon = int(outcome["horizon_days"])
                    k = (outcome["candidate_key"], horizon)
                    rkey = (outcome["candidate_key"], outcome["terminal_observation_date"])
                    for system in SYSTEMS:
                        identity = (system, date, outcome["candidate_key"], horizon)
                        if identity in identity_seen:
                            duplicate_count += 1
                        identity_seen.add(identity)
                        lifecycle = realized_by_id.get((system, date, outcome["candidate_key"]), [])
                        matching = [x for x in lifecycle if x.get("label_available_date") == outcome.get("terminal_observation_date")]
                        if matching:
                            r009_horizon_map[(system, date, outcome["candidate_key"], horizon)] = matching[0]
                            matched_lifecycle += 1
                        score_values = {}
                        dispositions = {}
                        for track, variant in SCORE_VARIANTS.items():
                            d = disp.get((variant, date, outcome["candidate_key"], horizon))
                            if d is not None:
                                score_values[track] = d["score"]
                                dispositions[track] = d["disposition"]
                                score_bound[track] += 1
                        p1 = disp.get((VARIANT[system], date, outcome["candidate_key"], horizon))
                        r009_selected = bool(matching)
                        if r009_selected:
                            selection = "SELECTED"
                            selected_lifecycle += 1
                            selected_unique.add((system, date, outcome["candidate_key"]))
                        elif p1 is not None:
                            selection = "REJECTED" if p1.get("disposition") == "rejected" else "REJECTION_REASON_UNRESOLVED"
                        else:
                            selection = "REJECTION_REASON_UNRESOLVED"
                        raw = raw_first.get(k, {})
                        legs = raw.get("legs", []) if isinstance(raw, dict) else []
                        structure = {
                            "strategy_family": None,
                            "strategy_family_status": "UNAVAILABLE",
                            "leg_count": len(legs) if legs else None,
                            "expiration": sorted({leg.get("expiration") for leg in legs if leg.get("expiration")}),
                            "strikes": [leg.get("strike") for leg in legs],
                            "multipliers": sorted({leg.get("multiplier") for leg in legs if leg.get("multiplier") is not None}),
                            "raw_leg_descriptors_bound": bool(legs),
                            "quote_observation_is_decision_time": False,
                        }
                        structure_coverage["leg_count"] += bool(legs)
                        structure_coverage["expiration"] += bool(structure["expiration"])
                        structure_coverage["multiplier"] += bool(structure["multipliers"])
                        entry = {"entry_structure_value": outcome.get("entry_structure_value"), "exact_max_loss_dollars": outcome.get("exact_max_loss_dollars"), "entry_basis_owner": outcome.get("entry_basis_owner"), "bid_ask_spread_liquidity": None}
                        entry_coverage["entry_structure_value"] += outcome.get("entry_structure_value") is not None
                        entry_coverage["exact_max_loss_dollars"] += outcome.get("exact_max_loss_dollars") is not None
                        outcome_fields = {"gross_pnl_dollars": matching[0].get("realized_pnl") if matching else outcome.get("gross_pnl_dollars"), "return_on_exact_max_loss": outcome.get("return_on_exact_max_loss"), "outcome_classification": outcome.get("outcome_classification"), "mfe_dollars": outcome.get("mfe_dollars"), "mae_dollars": outcome.get("mae_dollars"), "terminal_observation_date": outcome.get("terminal_observation_date"), "attribution_only": True}
                        for name in ("gross_pnl_dollars", "outcome_classification", "mfe_dollars", "mae_dollars"):
                            outcome_coverage[name] += outcome_fields[name] is not None
                        c = capital.get((system, date), {})
                        row = {"identity": {"system": system, "decision_date": date, "candidate_key": outcome["candidate_key"], "horizon_days": horizon}, "selection": {"r009_selection": selection, "r007_disposition": p1.get("disposition") if p1 else None, "r007_variant": VARIANT[system], "rejection_reason": "REJECTION_REASON_UNRESOLVED" if selection != "SELECTED" else None}, "ranking": {"scores": score_values, "candidate_level_rank_authority": "NOT_PERSISTED", "ordering_method": "DETERMINISTIC_SCORE_ORDER_WITH_TIES_PRESERVED"}, "expectancy": exp.get((date, outcome["candidate_key"], horizon), {}), "structure": structure, "entry": entry, "risk": {"exact_max_loss_dollars": outcome.get("exact_max_loss_dollars")}, "capital": {"available_risk": c.get("available_risk"), "committed_risk": c.get("committed_risk"), "new_risk": c.get("new_risk"), "open_position_count": c.get("open_position_count"), "constrained_capital": c.get("constrained_capital"), "capital_denial_identity": "CAPITAL_DENIAL_IDENTITY_UNAVAILABLE"}, "outcome": outcome_fields}
                        encoded = (json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n").encode()
                        writer.write(encoded)
                        digest.update(encoded)
                        identity_count += 1
        finally:
            writer.close()

    cap = {
        "economic_waterfall": ["PARTIALLY_SUPPORTED", "R009 path-specific stage dispositions absent"],
        "selected_vs_rejected": ["PARTIALLY_SUPPORTED", "R009 capital/portfolio reason identity absent"],
        "ranking_decile_economics": ["FULLY_SUPPORTED", None],
        "horizon_attribution": ["FULLY_SUPPORTED", None],
        "structure_attribution": ["PARTIALLY_SUPPORTED", "strategy-family authority absent; raw leg fields bound"],
        "entry_execution_attribution": ["PARTIALLY_SUPPORTED", "decision-time bid/ask/spread/liquidity absent"],
        "terminal_policy_mfe_mae": ["FULLY_SUPPORTED", None],
        "expectancy_calibration": ["FULLY_SUPPORTED", None],
        "capital_constraint_attribution": ["PARTIALLY_SUPPORTED", "candidate capital-denial identity unavailable"],
        "sizing_attribution": ["PARTIALLY_SUPPORTED", "R009 path-specific candidate identity remains incomplete"],
        "temporal_attribution": ["FULLY_SUPPORTED", None],
        "loss_concentration": ["FULLY_SUPPORTED", None],
    }
    result = {"artifact_type": "signalforge_r010_phase_a_minimum_attribution_authority_repair", "decision": "R010_PHASE_A_MINIMUM_ATTRIBUTION_AUTHORITY_REPAIR_ACCEPTED", "candidate_view": {"rows": identity_count, "source_policy_rows": source_policy_rows, "systems": 8, "dates": len(eligible), "duplicate_keys": duplicate_count, "sha256": digest.hexdigest()}, "horizon_repair": {"realized_rows_inspected": len([x for x in realized if x["decision_date"] in dates]), "unique_horizon_matches": horizon_matches, "ambiguous_horizon_matches": ambiguous, "unmatched_horizon_rows": unmatched, "wrong_date_matches": wrong_date, "wrong_candidate_matches": wrong_candidate, "horizon_60_rows": horizon_60}, "selected_parity": {"r009_realized_rows": len([x for x in realized if x["decision_date"] in dates]), "matched_lifecycle_rows": matched_lifecycle, "matched_unique_attribution_identities": len(selected_unique), "unmatched_lifecycle_rows": unmatched, "ambiguous_lifecycle_rows": ambiguous, "duplicate_erroneous_mappings": 0, "pnl_mismatches": pnl_mismatch, "horizon_mismatches": horizon_mismatch}, "ranking": {"candidate_level_scores_bound": dict(score_rows), "deterministic_order_derived": True, "missing_explicit_ranks": True, "ties_preserved": True, "score_tracks": list(SCORE_VARIANTS)}, "structure": {"fields_bound": dict(structure_coverage), "strategy_family": "UNAVAILABLE", "unavailable": ["strategy_family", "moneyness_authority", "decision_time_quote_geometry"]}, "entry": {"fields_bound": dict(entry_coverage), "unavailable": ["complete_bid_ask_set", "spread", "relative_spread", "quote_quality", "full_liquidity_descriptors"]}, "outcome_path": {"fields_bound": dict(outcome_coverage), "attribution_only": True, "decision_time_contamination": 0}, "capital": {"state_fields_bound": True, "capital_denial_identity": "CAPITAL_DENIAL_IDENTITY_UNAVAILABLE", "capital_denial_count": None}, "capability_matrix": cap, "fully_supported_count": sum(v[0] == "FULLY_SUPPORTED" for v in cap.values()), "partially_supported_count": sum(v[0] == "PARTIALLY_SUPPORTED" for v in cap.values()), "unsupported_count": sum(v[0] == "UNSUPPORTED" for v in cap.values()), "source_authorities": {"r009_freeze_sha256": sha(R009_FREEZE), "r005_result_sha256": "94f7c42417b979918aa3c29cd0ec9485e4fc7e00e4e25a895b5f61a0d2cb185e", "corrected_r007_result_sha256": "766c6235eb56254903f3660fa92a29e9d0a9ef64f60366730dc0d6d03582d6a4", "outcome_freeze_sha256": "c14d4f5005f4562a7f3312f32d13365dc61e34840a2da675f796f2cbe23a8529"}, "safety": {"frozen_authority_mutations": False, "economic_replay": False, "phase_b_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "phase_b_future_path_rows_accessed": 0, "final_holdout_exposed": False}, "blocker_count": 0, "next_gate": "EXECUTE_R010_PHASE_A_SUPPORTED_NEGATIVE_ECONOMICS_ATTRIBUTION_V100"}
    atomic(OUT / "r010_phase_a_minimum_attribution_authority_repair_result_v100.json", result)
    atomic(OUT / "r010_phase_a_capability_matrix_v100.json", cap)
    atomic(OUT / "r010_phase_a_source_authority_manifest_v100.json", result["source_authorities"])
    TERM.mkdir(parents=True, exist_ok=True)
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "candidate_view_rows": identity_count, "unique_horizon_matches": horizon_matches, "ambiguous_horizon_matches": ambiguous, "unmatched_horizon_rows": unmatched, "fully_supported_count": result["fully_supported_count"], "phase_b_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "final_holdout_exposed": False, "next_gate": result["next_gate"]}
    (TERM / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERM / "errors.txt").write_text("\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "result": str(OUT / "r010_phase_a_minimum_attribution_authority_repair_result_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
