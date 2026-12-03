"""Build a research-only lifecycle foundation from immutable packages 563/564."""
from __future__ import annotations

import collections
import hashlib
import json
import math
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as calendar_base

P521 = ROOT / "artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100"
P563 = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100"
P564 = ROOT / "artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100"
OUT = ROOT / "artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100"
SCENARIOS = ("MIDPOINT", "MARKETABLE", "INSIDE_25", "INSIDE_50", "INSIDE_75")
UNSUPPORTED = {"long_call_butterfly", "long_put_butterfly", "long_straddle", "long_strangle"}
ALIASES = {
    "bear_call_credit_spread": {"research_alias": "call_credit_spread", "basis": "package521_proven_semantic_equivalence", "accepted_execution_map_modified": False},
    "bull_put_credit_spread": {"research_alias": "put_credit_spread", "basis": "package521_proven_semantic_equivalence", "accepted_execution_map_modified": False},
}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_jsonl(path: Path):
    with path.open(encoding="utf-8-sig") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_json(path: Path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows):
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")


def verify_manifest(package: Path, manifest_name: str):
    manifest_path = package / manifest_name
    manifest = read_json(manifest_path)
    checked = 0
    for rel, entry in manifest["files"].items():
        path = package / rel
        if not path.is_file() or path.stat().st_size != entry["bytes"] or sha(path) != entry["sha256"]:
            raise RuntimeError(f"PREDECESSOR_PHYSICAL_HASH_MISMATCH:{package.name}:{rel}")
        checked += 1
    return {"manifest": str(manifest_path), "manifest_sha256": sha(manifest_path), "files_verified": checked}


def write_bound_jsonl(package: Path, relative: str, rows):
    out = OUT / relative
    write_jsonl(out, rows)
    return {"path": str(out), "rows": len(rows), "bytes": out.stat().st_size, "sha256": sha(out)}


def rule_for(family: str):
    if family in UNSUPPORTED:
        return {"status": "UNSUPPORTED_MANAGEMENT_POLICY", "threshold_family": None}
    if family in ALIASES:
        rule_name, label = ALIASES[family]["research_alias"], "credit_verticals"
    elif family in {"bull_call_debit_spread", "bear_put_debit_spread"}:
        rule_name, label = family, "debit_verticals"
    elif family in {"call_calendar", "put_calendar"}:
        rule_name, label = "calendar_spread", "calendar"
    elif family in {"call_diagonal", "put_diagonal"}:
        rule_name, label = "diagonal_spread", "diagonal"
    elif family == "iron_butterfly":
        rule_name, label = family, "iron_butterfly"
    elif family == "iron_condor":
        rule_name, label = family, "iron_condor"
    else:
        rule_name, label = family, "single_long_premium"
    return {"status": "RESEARCH_RULE_OBSERVATION_ONLY", "existing_rule_name": rule_name,
            "rule_source_artifact": "package521_sixteen_family_eod_outcome_policy_report_v100.json",
            "rule_source_sha256": sha(P521 / "sixteen_family_eod_outcome_policy_report_v100.json"),
            "threshold_family": label}


def thresholds(family, entry, legs):
    if entry is None or not math.isfinite(float(entry)) or abs(float(entry)) <= 0:
        return None
    debit = abs(float(entry))
    family_rules = {
        "long_call": ("debit", .50, .50, 7), "long_put": ("debit", .50, .50, 7),
        "bull_call_debit_spread": ("debit_vertical", .50, .50, 7), "bear_put_debit_spread": ("debit_vertical", .50, .50, 7),
        "bear_call_credit_spread": ("credit", .50, 1.00, 7), "bull_put_credit_spread": ("credit", .50, 1.00, 7),
        "iron_condor": ("iron_condor", .50, 1.00, 10), "iron_butterfly": ("iron_butterfly", .40, 1.00, 10),
        "call_calendar": ("calendar", .30, .50, 3), "put_calendar": ("calendar", .30, .50, 3),
        "call_diagonal": ("diagonal", .35, .50, 3), "put_diagonal": ("diagonal", .35, .50, 3),
    }
    kind, target_fraction, stop_fraction, dte = family_rules[family]
    target_gain = debit * target_fraction
    if kind == "debit_vertical":
        expirations = {leg.get("expiration") for leg in legs}
        strikes = [float(leg["strike"]) for leg in legs]
        quantities = [abs(float(leg.get("quantity", 1))) for leg in legs]
        if len(legs) != 2 or len(expirations) != 1 or len(set(quantities)) != 1:
            return None
        target_gain = max(max(strikes) - min(strikes) - debit, 0.0) * quantities[0] * target_fraction
    return {"profit_target_gain_premium_units": target_gain, "stop_loss_premium_units": debit * stop_fraction, "dte_exit_calendar_days": dte}


def main():
    started = time.perf_counter()
    OUT.mkdir(parents=True, exist_ok=True)
    bind563 = verify_manifest(P563, "evidence_manifest_v100.json")
    bind564 = verify_manifest(P564, "evidence_manifest_v100.json")
    source_report = read_json(P521 / "sixteen_family_eod_outcome_policy_report_v100.json")
    precommit = read_json(P564 / "window_precommit_v100.json")
    if source_report.get("decision") != "SIXTEEN_FAMILY_EOD_OUTCOME_POLICY_READY":
        raise RuntimeError("PACKAGE521_RULE_RECONCILIATION_NOT_READY")
    supported_calendar = calendar_base.supported_sessions()
    calendar_digest = hashlib.sha256((json.dumps(supported_calendar, separators=(",", ":")) + "\n").encode()).hexdigest()

    candidates, d1 = [], []
    for day_dir in sorted((P563 / "date_partitions_v100").iterdir()):
        candidates.extend(read_jsonl(day_dir / "candidate_evidence.jsonl"))
        d1.extend(read_jsonl(day_dir / "scenario_results.jsonl"))
    candidate_by_key = {x["candidate_identity"]["candidate_key"]: x for x in candidates}
    if len(candidates) != 395 or len(candidate_by_key) != 395 or len(d1) != 1975:
        raise RuntimeError("FIXED_SAMPLE_CARDINALITY_OR_IDENTITY_MISMATCH")
    if {x["scenario"] for x in d1} != set(SCENARIOS):
        raise RuntimeError("FIXED_ENTRY_SCENARIO_SET_MISMATCH")

    windows, marks, tracks = {}, {}, {}
    for row in read_jsonl(P564 / "candidate_window_cohort_v100.jsonl"):
        windows[row["candidate_key"]] = row
    for day_dir in sorted((P564 / "date_partitions_v100").iterdir()):
        for row in read_jsonl(day_dir / "daily_mark_observations.jsonl"):
            marks[(row["candidate_key"], row["observation_session"])] = row
        for row in read_jsonl(day_dir / "scenario_value_tracks.jsonl"):
            tracks[(row["candidate_key"], row["scenario"], row["observation_session"])] = row
    if len(windows) != 395 or len(marks) != 3790 or len(tracks) != 18950:
        raise RuntimeError("PACKAGE564_OBSERVATION_IDENTITY_CARDINALITY_MISMATCH")
    candidate_session_rows = []
    for (key, session), obs in sorted(marks.items()):
        candidate = candidate_by_key[key]
        candidate_session_rows.append({
            "candidate_session_observation_key": f"{key}|{session}",
            "candidate_key": key,
            "strategy_family": candidate["candidate_identity"]["strategy_family"],
            "decision_date": candidate["candidate_identity"]["decision_date"],
            "era": windows.get(key, {}).get("era"),
            "observation_session": session,
            "candidate_mark_status": obs.get("candidate_mark_status"),
            "signed_midpoint_mark_premium_units": obs.get("signed_package_midpoint_mark_premium_units"),
            "signed_quote_side_mark_premium_units": obs.get("signed_package_exit_side_mark_premium_units"),
            "exit_side_minus_midpoint_premium_units": obs.get("exit_side_minus_midpoint_premium_units"),
            "cross_leg_timestamp_skew_seconds": obs.get("cross_leg_timestamp_skew_seconds"),
            "availability_date": obs.get("observation_available_date", session),
            "availability_basis": "completed exact-session source checkpoint; no arrival timestamp asserted",
            "leg_observations": obs.get("leg_observations", []),
            "source_checkpoint_physical_sha256s": obs.get("source_checkpoint_physical_sha256s", []),
        })

    outcomes, family_counts, signal_counts, disposition_counts = [], collections.Counter(), collections.Counter(), collections.Counter()
    daily_rows = []
    for d1row in sorted(d1, key=lambda r: (r["candidate_key"], r["scenario"])):
        key, scenario = d1row["candidate_key"], d1row["scenario"]
        c = candidate_by_key[key]
        identity = c["candidate_identity"]
        family = identity["strategy_family"]
        rule = rule_for(family)
        # Reuse package-564's accepted scenario reference: package-563's D-package
        # cashflow limit plus its inside-assumption classification. This remains a
        # hypothetical reference, never an observed fill.
        entry = d1row.get("D_package_cashflow_limit_premium_units")
        track_rows = []
        for (k, s, session), tr in tracks.items():
            if k == key and s == scenario:
                obs = marks[(key, session)]
                track_rows.append((session, tr, obs))
        track_rows.sort(key=lambda x: x[0])
        entry_available = (entry is not None and d1row.get("classification_with_inside_spread_assumption") in
                           {"MODELED_MARKETABLE_AT_D1_SNAPSHOT", "MODELED_INSIDE_SPREAD_FILL_ASSUMED"})
        rule_values = thresholds(family, entry, c["parent_candidate"].get("legs", [])) if entry_available and rule["status"] != "UNSUPPORTED_MANAGEMENT_POLICY" else None
        events = []
        for session, tr, obs in track_rows:
            mark_status = tr["candidate_mark_status"]
            mark_value = tr.get("subsequent_signed_exit_side_mark_premium_units")
            midpoint = tr.get("subsequent_signed_midpoint_mark_premium_units")
            reasons = []
            if mark_status != "COMPLETE_PACKAGE_MARK":
                reasons.append(mark_status)
            if not entry_available:
                reasons.append("NO_HYPOTHETICAL_D1_ENTRY_CLASSIFICATION")
            if rule["status"] == "UNSUPPORTED_MANAGEMENT_POLICY":
                reasons.append("UNSUPPORTED_MANAGEMENT_POLICY")
            signal_types = []
            if rule_values and mark_status == "COMPLETE_PACKAGE_MARK" and mark_value is not None:
                gain = float(mark_value) - float(entry)
                if gain >= rule_values["profit_target_gain_premium_units"]:
                    signal_types.append("PROFIT_TARGET_OBSERVED_AT_EOD")
                if gain <= -rule_values["stop_loss_premium_units"]:
                    signal_types.append("STOP_THRESHOLD_OBSERVED_AT_EOD")
            dte = min((date.fromisoformat(leg["expiration"]) - date.fromisoformat(session)).days for leg in c["parent_candidate"]["legs"])
            if rule_values and dte <= rule_values["dte_exit_calendar_days"]:
                signal_types.append("DTE_THRESHOLD_OBSERVED_AT_EOD")
            eligible = None
            if signal_types:
                try:
                    eligible = calendar_base.next_session(session, supported_calendar)
                except calendar_base.ResearchBlocked:
                    eligible = None
                events.append({"signal_session": session, "signal_types": signal_types, "order_eligible_session": eligible,
                               "trigger_values_used_session_T_only": True, "hypothetical_exit_order_emitted": False,
                               "exit_execution_status": "NOT_MODELED_NO_ACCEPTED_EXIT_EXECUTION_POLICY" if eligible else "NO_NEXT_SUPPORTED_SESSION",
                               "eligible_session_quote_used_for_trigger": False})
            session_record = {
                "observation_session": session,
                "availability_date": obs.get("observation_available_date", session),
                "mark_status": mark_status,
                "signed_midpoint_mark_premium_units": midpoint,
                "signed_quote_side_mark_premium_units": mark_value,
                "midpoint_minus_entry_reference_premium_units": tr.get("conditional_midpoint_mark_minus_entry_reference_premium_units"),
                "quote_side_minus_entry_reference_premium_units": tr.get("conditional_exit_side_mark_minus_entry_reference_premium_units"),
                "entry_reference_available": entry_available,
                "entry_reference_is_actual_fill": False,
                "candidate_session_observation_key": f"{key}|{session}",
                "trigger_signal_types": signal_types,
                "nonavailability_reasons": reasons,
            }
            if track_rows:
                daily_rows.append({"candidate_key": key, "scenario": scenario, **session_record})
        if rule["status"] == "UNSUPPORTED_MANAGEMENT_POLICY":
            status = "UNSUPPORTED_MANAGEMENT_POLICY"
        elif not entry_available:
            status = "NO_HYPOTHETICAL_ENTRY_REFERENCE"
        elif events:
            status = "SIGNAL_OBSERVED_EXIT_NOT_EXECUTED"
        else:
            final = track_rows[-1][2] if track_rows else {}
            statuses = {x[2].get("candidate_mark_status") for x in track_rows}
            if "ALL_LEGS_EXPIRED_NO_SETTLEMENT" in statuses:
                status = "EXPIRATION_NO_SETTLEMENT_UNRESOLVED"
            elif "INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT" in statuses:
                status = "PARTIAL_EXPIRATION_UNRESOLVED"
            elif "NO_VALID_LEG_QUOTES" in statuses:
                status = "MISSING_OR_INVALID_OBSERVATION"
            elif windows.get(key, {}).get("window_status", "").startswith("RIGHT_CENSORED"):
                status = "RIGHT_CENSORED"
            elif final.get("candidate_mark_status") != "COMPLETE_PACKAGE_MARK":
                status = "INCOMPLETE_RESEARCH_TRAJECTORY"
            else:
                status = "RIGHT_CENSORED_AT_FIXED_OBSERVATION_CAP"
        disposition_counts[status] += 1
        family_counts[family] += 1
        signal_counts.update(signal for e in events for signal in e["signal_types"])
        outcomes.append({
            "lifecycle_record_id": hashlib.sha256(f"{key}|{scenario}|configured_management_v1".encode()).hexdigest(),
            "candidate_key": key, "strategy_family": family, "decision_date": identity["decision_date"],
            "era": windows.get(key, {}).get("era"), "scenario": scenario,
            "modeled_entry_reference_premium_units": entry if entry_available else None,
            "entry_reference_status": "HYPOTHETICAL_D1_SCENARIO_REFERENCE_NOT_FILL" if entry_available else "NO_HYPOTHETICAL_D1_ENTRY_CLASSIFICATION",
            "entry_scenario_classification": d1row.get("classification_with_inside_spread_assumption"),
            "management_policy": rule,
            "applied_thresholds": rule_values,
            "daily_observation_history": [{
                "observation_session": session,
                "observation_record_key": f"{key}|{scenario}|{session}",
                "candidate_session_observation_key": f"{key}|{session}",
                "availability_date": obs.get("observation_available_date", session),
            } for session, tr, obs in track_rows],
            "signal_events": events,
            "modeled_exit_eligibility": [{"signal_session": e["signal_session"], "eligible_session": e["order_eligible_session"]} for e in events],
            "modeled_exit_execution": "NOT_MODELED_NO_ACCEPTED_EXIT_EXECUTION_POLICY",
            "actual_execution": "NOT_OBSERVED",
            "terminal_disposition": status,
            "expiration_settlement_disposition": "UNRESOLVED_NO_BOUND_OFFICIAL_SETTLEMENT_OR_EXERCISE_ASSIGNMENT_EVIDENCE",
            "contract_authority_status": "CONTRACT_SPECIFICATION_UNRESOLVED",
            "verified_dollar_outcome": None,
            "valuation_unit": "PREMIUM_POINTS_X_CONTRACTS",
            "outcome_availability_date": max((x[0] for x in track_rows), default=None),
            "outcome_availability_basis": "completed exact-session checkpoint date; no arrival timestamp asserted" if track_rows else "NO_FOLLOWUP_OBSERVATION",
            "observation_sessions": [x[0] for x in track_rows],
            "candidate_window_status": windows.get(key, {}).get("window_status"),
            "daily_observation_row_count": len(track_rows),
        })
    # Include the exact daily marks in a separate keyed table; this avoids repeating five copies in the lifecycle records.
    source_bindings = {
        "package521_report_sha256": sha(P521 / "sixteen_family_eod_outcome_policy_report_v100.json"),
        "package563_manifest": bind563, "package564_manifest": bind564,
        "translation_rulebook_sha256": sha(ROOT / "src/signalforge/engines/execution/translation_rulebook.py"),
        "lifecycle_policy_sha256": sha(ROOT / "src/signalforge/engines/execution/lifecycle_policy.py"),
        "package563_candidate_sha256": sha(P563 / "evidence_manifest_v100.json"),
        "package564_observation_sha256": sha(P564 / "evidence_manifest_v100.json"),
        "package564_precommit_sha256": sha(P564 / "window_precommit_v100.json"),
        "accepted_owner_releases_reverified": precommit.get("accepted_owner_releases_reverified"),
        "supported_calendar_session_count": len(supported_calendar),
        "supported_calendar_digest_sha256": calendar_digest,
    }
    write_json(OUT / "research_aliases_v100.json", {"artifact_type": "research_only_management_aliases_v100", "aliases": ALIASES, "accepted_execution_map_modified": False})
    write_json(OUT / "lifecycle_contract_v100.json", {"artifact_type": "bounded_lifecycle_outcome_contract_v100", "record_grain": "candidate_key x accepted_D1_scenario", "expected_records": 1975, "observation_window": "package564 fixed supported sessions D+2 through at most D+11", "trigger_rule": "evaluate date-T quote-side marks only; next-session eligibility is recorded separately", "quote_tracks": ["midpoint", "quote_side"], "modeled_exit_execution": "not modeled without accepted exit execution policy", "actual_execution": "not observed", "settlement": "unresolved unless bound exact authoritative contract evidence exists", "dollar_values": "none; contract specifications unresolved", "policy_status": "RESEARCH_FOUNDATION_PENDING_OWNER_OUTCOME_POLICY_CHOICE"})
    output_meta = write_bound_jsonl(OUT, "lifecycle_outcomes_v100.jsonl", outcomes)
    daily_meta = write_bound_jsonl(OUT, "daily_scenario_observations_v100.jsonl", daily_rows)
    candidate_session_meta = write_bound_jsonl(OUT, "candidate_session_observations_v100.jsonl", candidate_session_rows)
    write_json(OUT / "source_bindings_v100.json", source_bindings)
    result = {"artifact_type": "bounded_strategy_lifecycle_outcome_foundation_result_v100", "decision": "BOUNDED_STRATEGY_LIFECYCLE_OUTCOME_FOUNDATION_READY", "is_ready": True, "blocker_count": 0,
              "candidate_count": len(candidates), "candidate_scenario_records": len(outcomes), "candidate_session_marks": len(marks), "scenario_daily_observations": len(daily_rows),
              "family_record_counts": dict(sorted(family_counts.items())), "terminal_dispositions": dict(sorted(disposition_counts.items())),
              "signal_event_type_counts": dict(sorted(signal_counts.items())), "unsupported_family_count": sum(n for f,n in family_counts.items() if f in UNSUPPORTED),
              "research_alias_families": sorted(ALIASES), "completed_modeled_lifecycle_outcomes": 0,
              "exit_execution_records": 0, "actual_execution_records": 0, "verified_dollar_outcomes": 0,
              "source_bindings": source_bindings, "outputs": {"lifecycle_records": output_meta, "daily_scenario_observations": daily_meta, "candidate_session_observations": candidate_session_meta},
              "runtime_seconds": round(time.perf_counter()-started, 3), "full_universe_materialized": False,
              "remaining_policy_choices": ["whether configured-rule signals may become an approved research outcome policy", "exit quote-side or separate execution-cost policy for signal-to-next-session exits", "settlement/exercise/assignment authority and contract-specific multipliers/deliverables", "calendar/diagonal front-expiry residual-leg handling", "whether and how to use Greeks only with eligible same-date source timestamps"],
              "next_gate": "INDEPENDENTLY_VALIDATE_BOUNDED_STRATEGY_LIFECYCLE_FOUNDATION_V100"}
    write_json(OUT / "result_v100.json", result)
    print(json.dumps({k: result[k] for k in ("decision", "candidate_count", "candidate_scenario_records", "candidate_session_marks", "scenario_daily_observations", "terminal_dispositions", "runtime_seconds", "next_gate")}, indent=2))


if __name__ == "__main__":
    main()
