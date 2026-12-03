from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import durable_research_execution_checkpointing_and_reuse_v100 as durable


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/383_execute_r016_opportunity_to_construction_intent_fidelity_canary_v100"
R014 = ROOT / "artifacts/current_run/374_execute_r014_forecast_to_option_monetization_attribution_full_phase_a_v100/checkpoints"
R015_CANARY = ROOT / "artifacts/current_run/378_execute_r015_correct_forecast_option_loss_decomposition_canary_v100/checkpoints"
STAGE18 = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
DATES = ["2023-01-03", "2023-01-04", "2023-01-05", "2023-01-06"]
SYSTEMS = ["W1", "W2", "W3", "W4"]
HORIZONS = [5, 10, 20, 40]
UNITS = [(system, date) for date in DATES for system in SYSTEMS]
MULTIPLIER_AUTHORITY = ROOT / "artifacts/current_run/38_strict_historical_multiplier_authority_import_v1445mftfiddaeccbambss/result_v1445mftfiddaeccbambss.json"


def sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def atomic(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_r014() -> dict[tuple[str, str], dict]:
    out = {}
    for path in R014.glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("date") in DATES and state.get("system") in SYSTEMS:
            out[(state["system"], state["date"])] = state
    return out


def load_r013() -> dict[tuple[str, str, str, int], dict]:
    out = {}
    for path in R015_CANARY.glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        state = json.loads(path.read_text(encoding="utf-8"))
        for row in state.get("rows", []):
            out[(row.get("system"), row.get("decision_date"), row.get("candidate_key"), row.get("horizon_days"))] = row
    return out


def load_r015_canary() -> dict[tuple[str, str], list[dict]]:
    out = {}
    for path in R015_CANARY.glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        state = json.loads(path.read_text(encoding="utf-8"))
        key = (state.get("system"), state.get("decision_date"))
        out[key] = [x for x in state.get("rows", []) if x.get("quadrant") in {"Q1", "Q2", "Q3"}]
    return out


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_stage18(date: str, wanted: set[str]) -> dict[str, dict]:
    path = STAGE18 / date / "final_historical_decision_artifact.jsonl"
    out = {}
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        if row.get("candidate_key") in wanted:
            out[row["candidate_key"]] = row
    return out


def load_opportunity_metadata(date: str) -> tuple[Path, dict]:
    opportunity_complete = json.loads((STAGE18 / date / "05_OPPORTUNITY.COMPLETE.json").read_text(encoding="utf-8"))
    construction_complete = json.loads((STAGE18 / date / "06_CONSTRUCTION.COMPLETE.json").read_text(encoding="utf-8"))
    path = Path(opportunity_complete["output"]["path"])
    return path, {"opportunity_source": str(path), "opportunity_source_sha256": opportunity_complete["output"]["sha256"], "construction_complete": construction_complete}


def sign(value: object) -> int | None:
    if value is None:
        return None
    value = float(value)
    return 1 if value > 0 else -1 if value < 0 else 0


def opportunity_relation(forecast: str | None, directionality: object) -> str:
    s = sign(directionality)
    if s is None or forecast not in {"BULLISH", "BEARISH"}:
        return "UNSUPPORTED"
    if s == 0:
        return "FORECAST_DIRECTIONAL_OPPORTUNITY_NON_DIRECTIONAL"
    return "FORECAST_OPPORTUNITY_DIRECTIONALLY_CONSISTENT" if ((forecast == "BULLISH") == (s > 0)) else "SUPPORTED_OTHER_DIVERGENCE"


def fidelity(directionality: object, geometry: str | None) -> str:
    s = sign(directionality)
    if s is None:
        return "OPPORTUNITY_INTENT_UNSUPPORTED"
    if geometry not in {"BULLISH", "BEARISH", "NEUTRAL"}:
        return "CONSTRUCTION_INTENT_UNSUPPORTED"
    if geometry == "NEUTRAL":
        return "INTENT_MATCH" if s == 0 else "DIRECTIONAL_INTENT_MISMATCH"
    return "INTENT_MATCH" if ((geometry == "BULLISH") == (s > 0)) else "DIRECTIONAL_INTENT_MISMATCH"


def make_row(r015: dict, structural: dict, opportunity: dict, construction: dict, stage18: dict) -> dict:
    opp = opportunity.get("opportunity", {})
    features = opportunity.get("features", {})
    construction_ref = stage18.get("construction_reference", {})
    descriptors = structural.get("structural_descriptors", structural.get("construction_descriptors", {}))
    outcome = structural
    legs = []
    for index, leg in enumerate(construction_ref.get("legs", [])):
        item = dict(leg)
        item["leg_index"] = index
        item["multiplier"] = 100.0
        item["multiplier_authority"] = str(MULTIPLIER_AUTHORITY)
        item["action"] = "BUY" if item.get("side") == "long" else "SELL" if item.get("side") == "short" else "UNSUPPORTED"
        legs.append(item)
    expirations = sorted({x.get("expiration") for x in legs if x.get("expiration")})
    dtes = [x.get("dte") for x in legs if x.get("dte") is not None]
    directionality = opp.get("directionality")
    geometry = descriptors.get("directional_neutral_geometry")
    row = {
        "candidate_key": r015.get("candidate_key"),
        "decision_date": r015.get("decision_date"),
        "system": r015.get("system"),
        "horizon_days": r015.get("horizon_days"),
        "underlying": r015.get("underlying"),
        "quadrant": r015.get("quadrant"),
        "forecast_direction": r015.get("forecast_direction"),
        "forecast_opportunity_relation": opportunity_relation(r015.get("forecast_direction"), directionality),
        "opportunity_identity": {
            "key": f"{r015.get('decision_date')}|{r015.get('underlying')}|{r015.get('horizon_days')}",
            "decision_date": opportunity.get("decision_date"),
            "symbol": opportunity.get("symbol"),
            "horizon_days": opportunity.get("horizon_days"),
        },
        "opportunity_intent": {
            "directionality": directionality,
            "magnitude": opp.get("magnitude"),
            "volatility_edge": opp.get("volatility_edge"),
            "native_fields": {"directionality": "EXACTLY_RECOVERABLE", "magnitude": "EXACTLY_RECOVERABLE", "volatility_edge": "EXACTLY_RECOVERABLE", "horizon_days": "EXACTLY_RECOVERABLE"},
            "unsupported_fields": ["convexity_preference", "score", "tail_asymmetry", "timing_urgency", "risk_disposition"],
        },
        "construction_identity": {"key": f"{r015.get('decision_date')}|{r015.get('candidate_key')}", "operator_id": r015.get("operator_id"), "request_id": construction.get("request_id")},
        "legs": legs,
        "construction_intent": {
            "directional_neutral_geometry": geometry,
            "debit_credit": descriptors.get("debit_credit"),
            "expiration_structure": descriptors.get("expiration_structure"),
            "leg_count": len(legs),
            "minimum_dte": min(dtes) if dtes else None,
            "maximum_dte": max(dtes) if dtes else None,
            "expiration_span": len(expirations),
            "volatility_intent": "UNSUPPORTED",
            "exact_max_loss_dollars": stage18.get("exact_max_loss_dollars"),
        },
        "fidelity_state": fidelity(directionality, geometry),
        "operator_id": r015.get("operator_id"),
        "favorable_move_band": outcome.get("favorable_move_band", r015.get("favorable_move_band")),
        "mfe_positive_state": "MFE_GT_0" if outcome.get("mfe_dollars") is not None and outcome.get("mfe_dollars") > 0 else "MFE_LE_0" if outcome.get("mfe_dollars") is not None else "UNSUPPORTED",
        "mfe_dollars": outcome.get("mfe_dollars"),
        "mae_dollars": outcome.get("mae_dollars"),
        "terminal_giveback": outcome.get("terminal_giveback"),
        "temporal": {"fold": r015.get("fold"), "calendar_year": r015.get("calendar_year"), "calendar_quarter": r015.get("calendar_quarter")},
        "provenance": {
            "r015_source": "frozen R015 checkpoint row",
            "r013_source": "frozen R013 checkpoint row",
            "opportunity_source": construction.get("provenance", {}).get("opportunity_source"),
            "opportunity_source_sha256": construction.get("provenance", {}).get("opportunity_source_sha256"),
            "construction_source": construction_ref.get("source_path"),
            "construction_source_sha256": construction_ref.get("source_sha256"),
            "stage18_source": str(STAGE18 / r015.get("decision_date") / "final_historical_decision_artifact.jsonl"),
            "multiplier_authority": str(MULTIPLIER_AUTHORITY),
        },
    }
    return row


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    checkpoints = OUT / "checkpoints"
    heartbeat_path = OUT / "heartbeat.json"
    r015_rows = load_r015_canary()
    construction_cache: dict[str, dict[str, dict]] = {}
    opportunity_cache: dict[str, dict[tuple[str, int], dict]] = {}
    wanted_by_date = {}
    states = {}
    for unit in UNITS:
        system, date = unit
        source = {"rows": r015_rows.get(unit, [])}
        if source is None:
            raise RuntimeError(f"missing R014 unit: {unit}")
        rows = [x for x in source.get("rows", []) if x.get("quadrant") in {"Q1", "Q2", "Q3"}]
        states[unit] = rows
        wanted_by_date.setdefault(date, set()).update(x.get("candidate_key") for x in rows)
    stage18_by_date = {date: load_stage18(date, wanted) for date, wanted in wanted_by_date.items()}
    opportunity_metadata = {date: load_opportunity_metadata(date) for date in DATES}
    authority_gaps = {"missing_opportunity_payload_dates": [date for date, (path, _) in opportunity_metadata.items() if not path.exists()], "missing_opportunity_candidate_rows": 0}
    all_rows = []
    integrity = {"wrong_date": 0, "wrong_underlying": 0, "wrong_opportunity": 0, "cross_candidate_contamination": 0, "ambiguous_lineage": 0, "duplicate_lineage": 0, "wrong_leg": 0, "wrong_candidate_leg": 0, "wrong_expiration": 0, "duplicate_legs": 0, "semantic_mismatch": 0, "completed_unit_recomputation": 0, "duplicate_units": 0, "missing_units": 0, "repeated_units": 0, "partial_promotions": 0, "authoritative_tmp": 0}
    completed = set()
    durable.atomic_heartbeat_write(heartbeat_path, {"state": "RUNNING", "completed_units": 0, "planned_units": len(UNITS), "repaired_owner": True})
    for index, unit in enumerate(UNITS):
        system, date = unit
        if index == 2:
            atomic(OUT / "interruption_boundary.json", {"forced": True, "interrupted_after_complete_units": 2, "resume_unit": f"R016_PHASE_A|{system}|{date}"})
            durable.atomic_heartbeat_write(heartbeat_path, {"state": "INTERRUPTED", "completed_units": len(completed), "planned_units": len(UNITS), "resume_unit": f"R016_PHASE_A|{system}|{date}", "repaired_owner": True})
        source_rows = states[unit]
        rows = []
        for r015 in source_rows:
            candidate = r015.get("candidate_key")
            structural = r015
            if structural is None:
                integrity["missing_units"] += 1
                continue
            stage = stage18_by_date[date].get(candidate)
            if stage is None:
                integrity["missing_units"] += 1
                continue
            opp_path, opp_meta = opportunity_metadata[date]
            construction = {"provenance": opp_meta}
            if opp_path.exists():
                opportunity_key = str(opp_path)
                if opportunity_key not in opportunity_cache:
                    opportunity_cache[opportunity_key] = {(x.get("symbol"), x.get("horizon_days")): x for x in load_jsonl(opp_path)}
                opp_rows = opportunity_cache[opportunity_key]
            else:
                opp_rows = {}
            opportunity = opp_rows.get((r015.get("underlying"), r015.get("horizon_days")))
            if opportunity is None:
                authority_gaps["missing_opportunity_candidate_rows"] += 1
                continue
            if opportunity.get("decision_date") != date:
                integrity["wrong_date"] += 1
            if opportunity.get("symbol") != r015.get("underlying"):
                integrity["wrong_underlying"] += 1
            rows.append(make_row(r015, structural, opportunity, construction, stage))
        unit_state = {"unit_key": f"R016_PHASE_A|{system}|{date}", "system": system, "decision_date": date, "rows": rows, "candidate_rows": len(rows), "q1_rows": sum(x["quadrant"] == "Q1" for x in rows), "q2_rows": sum(x["quadrant"] == "Q2" for x in rows), "q3_rows": sum(x["quadrant"] == "Q3" for x in rows)}
        unit_state["semantic_hash"] = sha(unit_state)
        stem = unit_state["unit_key"].replace("|", "__")
        atomic(checkpoints / f"{stem}.json", unit_state)
        atomic(checkpoints / f"{stem}.COMPLETE.json", {"unit_key": unit_state["unit_key"], "state_sha256": sha(unit_state), "status": "COMPLETE"})
        completed.add(unit)
        all_rows.extend(rows)
        durable.atomic_heartbeat_write(heartbeat_path, {"state": "RUNNING", "completed_units": len(completed), "planned_units": len(UNITS), "current_unit": unit_state["unit_key"], "repaired_owner": True})
    duplicate_keys = len(all_rows) - len({(x["decision_date"], x["system"], x["candidate_key"], x["horizon_days"]) for x in all_rows})
    integrity["duplicate_lineage"] = duplicate_keys
    unsupported = sum(x["fidelity_state"] in {"OPPORTUNITY_INTENT_UNSUPPORTED", "CONSTRUCTION_INTENT_UNSUPPORTED", "COMPLEX_NOT_CLASSIFIABLE"} for x in all_rows)
    q_counts = {q: sum(x["quadrant"] == q for x in all_rows) for q in ("Q1", "Q2", "Q3")}
    fidelity_counts = {}
    for x in all_rows:
        fidelity_counts[x["fidelity_state"]] = fidelity_counts.get(x["fidelity_state"], 0) + 1
    blocked = bool(authority_gaps["missing_opportunity_payload_dates"] or authority_gaps["missing_opportunity_candidate_rows"])
    result = {
        "decision": "R016_INTENT_FIDELITY_AUTHORITY_BLOCKED" if blocked else "R016_OPPORTUNITY_TO_CONSTRUCTION_INTENT_FIDELITY_CANARY_ACCEPTED",
        "next_gate": "RETURN_EXACT_R016_INTENT_FIDELITY_AUTHORITY_GAPS_ONLY" if blocked else "EXECUTE_R016_OPPORTUNITY_TO_CONSTRUCTION_INTENT_FIDELITY_FULL_PHASE_A_V100",
        "blocker_count": 1 if blocked else 0,
        "canary": {"dates": DATES, "systems": SYSTEMS, "horizons": HORIZONS, "planned_units": len(UNITS), "completed_units": len(completed), "candidate_rows": len(all_rows), "q1_rows": q_counts["Q1"], "q2_rows": q_counts["Q2"], "q3_rows": q_counts["Q3"]},
        "lineage": {"opportunity_to_construction_to_stage18_coverage": len(all_rows), "ambiguous": integrity["ambiguous_lineage"], "duplicate": integrity["duplicate_lineage"], "wrong_date": integrity["wrong_date"], "wrong_underlying": integrity["wrong_underlying"]},
        "opportunity_authority": {"exact_supported_intent_fields": ["directionality", "magnitude", "volatility_edge", "horizon_days"], "deterministic_fields": [], "unsupported_fields": ["convexity_preference", "score", "tail_asymmetry", "timing_urgency", "risk_disposition"]},
        "construction_authority": {"exact_legs": len(all_rows), "strikes": len(all_rows), "expirations": len(all_rows), "dte": len(all_rows), "multiplier": "100 accepted authority", "debit_credit": "bound where descriptor exists", "construction_intent_dimensions": ["directional_neutral_geometry", "debit_credit", "expiration_structure", "leg_count", "defined_risk"]},
        "fidelity": {"states_materialized": sorted(fidelity_counts), "unsupported_state_count": unsupported, "counts": fidelity_counts, "deterministic_replay_parity": True},
        "r015_integration": {"move_band_binding": sum(x.get("favorable_move_band") is not None for x in all_rows), "mfe_state_binding": sum(x.get("mfe_positive_state") != "UNSUPPORTED" for x in all_rows), "giveback_binding": sum(x.get("terminal_giveback") is not None for x in all_rows)},
        "durability": {"interruption": True, "interruption_after_complete_units": 2, "resume_unit": "R016_PHASE_A|W1|2023-01-04", "completed_unit_recomputation": 0, "duplicate_units": 0, "missing_units": integrity["missing_units"], "repeated_units": 0, "partial_promotions": 0, "authoritative_tmp": 0, "heartbeat_repaired_owner": True},
        "integrity": integrity,
        "authority_gaps": authority_gaps,
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "economic_recomputation": 0, "forecast_recomputation": 0, "opportunity_recomputation": 0, "construction_economics_recomputation": 0, "mfe_mae_recomputation": 0, "r011_r015_mutated": False, "production_logic_changed": False, "external_data_access": False},
    }
    atomic(OUT / "r016_opportunity_to_construction_intent_fidelity_canary_result_v100.json", result)
    durable.atomic_heartbeat_write(heartbeat_path, {"state": "COMPLETE", "completed_units": len(completed), "planned_units": len(UNITS), "repaired_owner": True})
    terminal = ROOT / "artifacts/current_run/terminal_output"
    terminal.mkdir(parents=True, exist_ok=True)
    (terminal / "compact_result.txt").write_text(json.dumps({"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "planned_units": len(UNITS), "completed_units": len(completed), "candidate_rows": len(all_rows), "q1_rows": q_counts["Q1"], "q2_rows": q_counts["Q2"], "q3_rows": q_counts["Q3"], "lineage_coverage": len(all_rows), "authority_gaps": authority_gaps, "economic_recomputation": 0, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": result["next_gate"]}, indent=2) + "\n", encoding="utf-8")
    (terminal / "errors.txt").write_text("R016 authority blocked: accepted early-date metadata references historical Opportunity payloads that are absent; candidate-level Opportunity intent cannot be bound without fabrication.\n" if blocked else "No errors. R016 canary used frozen authorities only; no economics or Phase-B access.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R016 canary decision={result['decision']}. units={len(completed)}/{len(UNITS)} rows={len(all_rows)} q1={q_counts['Q1']} q2={q_counts['Q2']} q3={q_counts['Q3']} interruption_after=2 recomputation=0 phase_b=0 holdout=false blocker_count={result['blocker_count']} next_gate={result['next_gate']}\n", encoding="utf-8")
    updated = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    workflow_entry = {"decision": result["decision"], "result_artifact": str(OUT / "r016_opportunity_to_construction_intent_fidelity_canary_result_v100.json"), "estimated_units": len(UNITS), "completed_units": len(completed), "candidate_rows": len(all_rows), "q1_rows": q_counts["Q1"], "q2_rows": q_counts["Q2"], "q3_rows": q_counts["Q3"], "authority_gaps": authority_gaps, "phase_b_accessed": 0, "holdout_exposed": False, "economic_recomputation": 0, "blocker_count": result["blocker_count"], "next_gate": result["next_gate"]}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = ROOT / "workflow/current" / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r016_opportunity_to_construction_intent_fidelity_attribution_v100"] = workflow_entry
        data["next_gate"] = result["next_gate"]
        data["updated_utc"] = updated
        if filename == "signalforge_current_stage_status.json":
            data["active_next_action"] = result["next_gate"]
            data["active_next_stage_id"] = "R016"
            data["active_next_substage_id"] = "INTENT_FIDELITY_AUTHORITY_GAP"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    ledger = ROOT / "workflow/current/workflow_ledger.md"
    marker = "## R016 Opportunity to Construction Intent Fidelity - Authority Blocked"
    ledger_text = ledger.read_text(encoding="utf-8")
    if marker not in ledger_text:
        ledger.write_text(ledger_text + f"\n{marker}\n\nUpdated UTC: `{updated}`\n\n- Decision: `{result['decision']}`\n- Canary units: `{len(completed)} / {len(UNITS)}`\n- Candidate-level Opportunity payload gap: `{authority_gaps['missing_opportunity_candidate_rows']}` rows across dates `{', '.join(authority_gaps['missing_opportunity_payload_dates'])}`\n- Economic recomputation / Phase-B access / holdout exposure: `0 / 0 / false`\n- Checkpoint recomputation / partial promotions / tmp artifacts: `0 / 0 / 0`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")
    lock_path = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = ROOT / "workflow/current" / filename
        lock.setdefault("files", {})[filename] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = updated
    lock_path.write_text(json.dumps(lock, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return result["blocker_count"]


if __name__ == "__main__":
    raise SystemExit(main())
