"""Bounded one-attempt next-session modeled exits for the frozen 395-candidate cohort."""
from __future__ import annotations

import collections
import datetime as dt
import hashlib
import json
import math
import time
import tracemalloc
from pathlib import Path
from zoneinfo import ZoneInfo

from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as calendar_base
from tools.workflow.research_v2 import replay_sixteen_family_lifecycle_rules_v104 as v104
from tools.workflow.research_v2 import validate_bounded_strategy_lifecycle_outcome_foundation_v100 as validate_565
from tools.workflow.research_v2 import validate_sixteen_family_lifecycle_rules_v104 as validate_572
from tools.workflow.owner_authorization import sixteen_family_lifecycle_source_qualification_v104 as source_qualification
from signalforge.runtime.historical_replay.package_limit_modeled_fill_research_v100 import (
    SCENARIOS, classify, package_quote, scenario_limit,
)

ROOT = Path.cwd()
P563 = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100"
P564 = ROOT / "artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100"
P565 = ROOT / "artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100"
P568 = ROOT / "artifacts/current_run/568_sixteen_family_lifecycle_rule_replay_v100"
P572 = ROOT / "artifacts/current_run/572_repair_sixteen_family_lifecycle_determinism_v104"
OUT = ROOT / "artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101"
NY = ZoneInfo("America/New_York")
FOUR_FAMILIES = {"long_call_butterfly", "long_put_butterfly", "long_straddle", "long_strangle"}
SUPPORTED_ENTRY = {"MODELED_MARKETABLE_AT_D1_SNAPSHOT", "MODELED_INSIDE_SPREAD_FILL_ASSUMED"}
EXIT_SCENARIOS = ("MARKETABLE", "MIDPOINT", "INSIDE_25", "INSIDE_50", "INSIDE_75")


def sha(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("SOURCE_MISSING_OR_LINK:" + str(path))
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()


def _index(rows, key, label):
    out = {}
    for row in rows:
        k = key(row)
        if k in out:
            raise RuntimeError("DUPLICATE_" + label + ":" + repr(k))
        out[k] = row
    return out


def _files_by_date(folder: Path, filename: str):
    rows = []
    for part in sorted((folder / "date_partitions_v100").iterdir()):
        if part.is_dir():
            rows.extend(read_jsonl(part / filename))
    return rows


def _source_bindings():
    source_decision = source_qualification.verify()
    if source_decision.get("decision") != "APPROVE":
        raise RuntimeError("V104_SOURCE_APPROVAL_REQUIRED")
    v104_validation = validate_572.validate()
    if v104_validation.get("errors") != 0 or v104_validation.get("candidate_count") != 99:
        raise RuntimeError("V104_RESULT_INDEPENDENT_VALIDATION_FAILED")
    validate_565.verify_manifest(P563)
    validate_565.verify_manifest(P564)
    foundation_result = read_json(P565 / "result_v100.json")
    foundation_records = read_jsonl(P565 / "lifecycle_outcomes_v100.jsonl")
    foundation_daily = read_jsonl(P565 / "daily_scenario_observations_v100.jsonl")
    foundation_sessions = read_jsonl(P565 / "candidate_session_observations_v100.jsonl")
    foundation_errors = validate_565.check(foundation_records, foundation_daily, foundation_sessions)
    foundation_validation = read_json(P565 / "validation_v100.json")
    if (foundation_errors or not foundation_result.get("independent_validation_passed") or
            not foundation_validation.get("validation_passed") or len(foundation_records) != 1975):
        raise RuntimeError("PACKAGE565_INDEPENDENT_VALIDATION_FAILED")
    paths = [
        P563 / "evidence_manifest_v100.json",
        P564 / "evidence_manifest_v100.json",
        P565 / "evidence_manifest_v100.json",
        P565 / "result_v100.json",
        P565 / "validation_v100.json",
        P565 / "source_bindings_v100.json",
        P565 / "lifecycle_outcomes_v100.jsonl",
        P565 / "daily_scenario_observations_v100.jsonl",
        P565 / "candidate_session_observations_v100.jsonl",
        P564 / "candidate_window_cohort_v100.jsonl",
        P568 / "frozen_candidate_scenarios_v100.jsonl",
        P572 / "source_qualification_evidence_manifest_v104.json",
        P572 / "owner_decisions_v104/source_qualification_v104.json",
        P572 / "result_v104.json",
        P572 / "independent_validation_v104.json",
        P572 / "lifecycle_outcomes_v104.jsonl",
        P572 / "daily_observations_v104.jsonl",
        ROOT / "src/signalforge/runtime/historical_replay/package_limit_modeled_fill_research_v100.py",
    ]
    for part in sorted((P563 / "date_partitions_v100").iterdir()):
        if part.is_dir():
            paths.extend([part / "candidate_evidence.jsonl", part / "scenario_results.jsonl"])
    bindings = {str(p.relative_to(ROOT)).replace("\\", "/"): sha(p) for p in sorted(set(paths))}
    return bindings, source_decision, v104_validation, foundation_validation


def _session_rows(session):
    return session.get("leg_observations", [])


def _verify_leg_quotes(parent, observation, session):
    legs = parent.get("legs", [])
    quotes = _session_rows(observation)
    expected = {leg.get("contract_id"): leg for leg in legs}
    if len(quotes) != len(expected) or len({q.get("contract_identifier") for q in quotes}) != len(quotes):
        raise RuntimeError("EXIT_QUOTE_LEG_IDENTITY_MISMATCH")
    cutoff = dt.datetime.combine(dt.date.fromisoformat(session), dt.time(15, 45), NY)
    for quote in quotes:
        cid = quote.get("contract_identifier")
        leg = expected.get(cid)
        if leg is None:
            raise RuntimeError("EXIT_QUOTE_WRONG_CONTRACT:" + str(cid))
        status = quote.get("status")
        if status != "AVAILABLE":
            continue
        if (quote.get("source_row_sha256") is None or quote.get("source_checkpoint_physical_sha256") is None or
                quote.get("expiration") not in (None, leg.get("expiration"))):
            raise RuntimeError("EXIT_QUOTE_PROVENANCE_OR_EXPIRATION_INVALID:" + str(cid))
        if quote.get("action") != ("BUY" if leg.get("side") == "long" else "SELL"):
            raise RuntimeError("EXIT_QUOTE_ORIGINAL_SIDE_MISMATCH:" + str(cid))
        if float(quote.get("quantity_contracts")) != float(leg.get("quantity")):
            raise RuntimeError("EXIT_QUOTE_QUANTITY_MISMATCH:" + str(cid))
        bid, ask, mid = float(quote["bid"]), float(quote["ask"]), float(quote["midpoint"])
        if not all(math.isfinite(x) for x in (bid, ask, mid)) or bid < 0 or ask < bid or not math.isclose(mid, (bid + ask) / 2, abs_tol=1e-8):
            raise RuntimeError("EXIT_QUOTE_PRICE_INVALID:" + str(cid))
        stamp = dt.datetime.fromisoformat(str(quote.get("quote_timestamp", "")).replace("Z", "+00:00"))
        if stamp.tzinfo is None or stamp.astimezone(NY).date().isoformat() != session or stamp.astimezone(NY) > cutoff:
            raise RuntimeError("EXIT_QUOTE_CHRONOLOGY_INVALID:" + str(cid))
    if observation.get("candidate_mark_status") != "COMPLETE_PACKAGE_MARK" or any(q.get("status") != "AVAILABLE" for q in quotes):
        raise RuntimeError("EXIT_SIGNAL_SESSION_MARK_NOT_COMPLETE")
    return quotes


def _closing_quotes(parent, observation, session):
    """Reverse the signed opening legs, then use accepted package quote arithmetic."""
    quotes = _verify_leg_quotes(parent, observation, session)
    close_legs = []
    for quote in quotes:
        close_legs.append({
            "action": "SELL" if quote["action"] == "BUY" else "BUY",
            "quantity_contracts": quote["quantity_contracts"],
            "bid": quote["bid"], "ask": quote["ask"],
        })
    return package_quote(close_legs), quotes


def _signal_rows(record):
    events = record.get("signal_events", record.get("signals", [])) or []
    cleaned = []
    for event in events:
        if not event.get("signal_types"):
            continue
        cleaned.append({
            "signal_session": event.get("signal_session"),
            "eligible_session": event.get("order_eligible_session"),
            "signal_types": sorted(set(event.get("signal_types", []))),
            "trigger_values_used_session_T_only": event.get("trigger_values_used_session_T_only") is True,
        })
    return sorted(cleaned, key=lambda x: (x["signal_session"] or "", x["eligible_session"] or "", x["signal_types"]))


def _make_inputs():
    bindings, source_decision, validation_572, validation_565 = _source_bindings()
    candidates = _files_by_date(P563, "candidate_evidence.jsonl")
    scenarios = _files_by_date(P563, "scenario_results.jsonl")
    candidate_index = _index(candidates, lambda r: r["candidate_identity"]["candidate_key"], "CANDIDATE")
    scenario_index = _index(scenarios, lambda r: (r["candidate_key"], r["scenario"]), "ENTRY_SCENARIO")
    foundation = read_jsonl(P565 / "lifecycle_outcomes_v100.jsonl")
    foundation_index = _index(foundation, lambda r: (r["candidate_key"], r["scenario"]), "FOUNDATION")
    new_rows = read_jsonl(P572 / "lifecycle_outcomes_v104.jsonl")
    new_index = _index(new_rows, lambda r: (r["candidate_key"], r["scenario"]), "V104_OUTCOME")
    frozen = read_jsonl(P568 / "frozen_candidate_scenarios_v100.jsonl")
    frozen_index = _index(frozen, lambda r: (r["candidate_key"], r["scenario"]), "FROZEN")
    if len(candidate_index) != 395 or len(scenario_index) != 1975 or len(frozen_index) != 495:
        raise RuntimeError("FROZEN_PARENT_CARDINALITY_INVALID")
    if set(scenario_index) != set(foundation_index):
        raise RuntimeError("FOUNDATION_SCENARIO_IDENTITY_MISMATCH")
    four_keys = {key for key in scenario_index if candidate_index[key[0]]["candidate_identity"]["strategy_family"] in FOUR_FAMILIES}
    twelve_keys = set(scenario_index) - four_keys
    if four_keys != set(new_index) or len(twelve_keys) != 1480 or len(four_keys) != 495:
        raise RuntimeError("TWELVE_PLUS_FOUR_FAMILY_COHORT_RECONCILIATION_FAILED")
    if not set(frozen_index).issubset(four_keys) or len(set(frozen_index) & twelve_keys):
        raise RuntimeError("V104_FROZEN_IDENTITY_OVERLAP_INVALID")
    old_session = _index(read_jsonl(P565 / "candidate_session_observations_v100.jsonl"), lambda r: (r["candidate_key"], r["observation_session"]), "CANDIDATE_SESSION")
    old_daily = _index(read_jsonl(P565 / "daily_scenario_observations_v100.jsonl"), lambda r: (r["candidate_key"], r["scenario"], r["observation_session"]), "LEGACY_DAILY")
    new_daily_rows = read_jsonl(P572 / "daily_observations_v104.jsonl")
    new_session = {}
    for row in new_daily_rows:
        k = (row["candidate_key"], row["observation_session"])
        normalized = dict(row)
        normalized["candidate_mark_status"] = row.get("mark_status")
        prev = new_session.get(k)
        if prev is not None and (prev.get("leg_observations") != normalized.get("leg_observations") or
                                 prev.get("candidate_mark_status") != normalized.get("candidate_mark_status") or
                                 prev.get("midpoint_package_mark_premium_units") != row.get("midpoint_package_mark_premium_units") or
                                 prev.get("quote_side_package_mark_premium_units") != row.get("quote_side_package_mark_premium_units")):
            raise RuntimeError("V104_SHARED_SESSION_OBSERVATION_CONFLICT:" + repr(k))
        new_session[k] = normalized
    windows = _index(read_jsonl(P564 / "candidate_window_cohort_v100.jsonl"), lambda r: r["candidate_key"], "WINDOW")
    if len(old_session) != 3790 or len(old_daily) != 18950 or len(new_session) != 950 or len(new_daily_rows) != 4750:
        raise RuntimeError("SOURCE_OBSERVATION_CARDINALITY_INVALID")
    source_calendar = calendar_base.supported_sessions()
    accepted_calendar = read_json(P565 / "source_bindings_v100.json")
    calendar_digest = hashlib.sha256((json.dumps(source_calendar, separators=(",", ":")) + "\n").encode()).hexdigest()
    if len(source_calendar) != accepted_calendar.get("supported_calendar_session_count") or calendar_digest != accepted_calendar.get("supported_calendar_digest_sha256"):
        raise RuntimeError("SUPPORTED_SOURCE_CALENDAR_MISMATCH")
    return {
        "bindings": bindings, "source_decision": source_decision, "validation_572": validation_572,
        "validation_565": validation_565, "candidates": candidate_index, "scenarios": scenario_index,
        "foundation": foundation_index, "new_outcomes": new_index, "frozen": frozen_index,
        "legacy_sessions": old_session, "legacy_daily": old_daily, "new_sessions": new_session,
        "windows": windows, "calendar": source_calendar, "four_keys": four_keys, "twelve_keys": twelve_keys,
    }


def _classify_attempt(entry_outcome, scenario, T, T1, parent, eligible_session, limit_name):
    entry_value = entry_outcome.get("modeled_entry_reference_premium_units")
    if entry_value is None or entry_outcome.get("entry_reference_status") != "HYPOTHETICAL_D1_SCENARIO_REFERENCE_NOT_FILL":
        return {"status": "NO_HYPOTHETICAL_ENTRY_REFERENCE"}
    expirations = [dt.date.fromisoformat(leg["expiration"]) for leg in parent.get("legs", [])]
    if any(exp <= dt.date.fromisoformat(eligible_session) for exp in expirations):
        return {"status": "EXPIRATION_BOUNDARY_UNRESOLVED", "expired_or_due_contracts": [
            leg["contract_id"] for leg in parent["legs"] if dt.date.fromisoformat(leg["expiration"]) <= dt.date.fromisoformat(eligible_session)]}
    if not T or not T1:
        return {"status": "RIGHT_CENSORED_NO_NEXT_SESSION_OBSERVATION"}
    if T.get("candidate_mark_status") != "COMPLETE_PACKAGE_MARK":
        return {"status": "SIGNAL_SESSION_MARK_UNAVAILABLE"}
    if T1.get("candidate_mark_status") == "ALL_LEGS_EXPIRED_NO_SETTLEMENT" or T1.get("candidate_mark_status") == "INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT":
        return {"status": "EXPIRATION_BOUNDARY_UNRESOLVED"}
    if T1.get("candidate_mark_status") != "COMPLETE_PACKAGE_MARK":
        return {"status": "OPEN_UNRESOLVED_EXIT_QUOTE_UNAVAILABLE", "source_mark_disposition": T1.get("candidate_mark_status")}
    close_T, qT = _closing_quotes(parent, T, scenario["signal_session"])
    close_T1, qT1 = _closing_quotes(parent, T1, eligible_session)
    improvement = SCENARIOS[limit_name]
    limit = scenario_limit(close_T, improvement)
    classification = classify(close_T1, limit, False, True)
    if classification == "MODELED_MARKETABLE_AT_D1_SNAPSHOT":
        status = "MODELED_MARKETABLE_AT_T_PLUS_1_ASOF"
    elif classification == "MODELED_INSIDE_SPREAD_FILL_ASSUMED":
        status = "MODELED_INSIDE_SPREAD_FILL_ASSUMED"
    else:
        status = "OPEN_UNRESOLVED_ONE_SESSION_NO_FILL_NO_REATTEMPT"
    filled = classification in {"MODELED_MARKETABLE_AT_D1_SNAPSHOT", "MODELED_INSIDE_SPREAD_FILL_ASSUMED"}
    pnl = -(float(entry_value) + float(limit)) if filled else None
    return {
        "status": status, "model_classification": classification, "scenario_limit_cash_outflow_premium_units": limit,
        "signal_session_close_package_quote_premium_units": close_T,
        "eligible_session_close_package_quote_premium_units": close_T1,
        "modeled_entry_cash_outflow_premium_units": float(entry_value),
        "modeled_net_pnl_premium_units": pnl,
        "contract_authority_status": entry_outcome.get("contract_authority_status", "CONTRACT_SPECIFICATION_UNRESOLVED"),
        "verified_dollar_pnl": None,
        "fill_assumption_is_calibrated": False, "actual_execution_observed": False,
        "signal_quote_source_row_hashes": sorted(q["source_row_sha256"] for q in qT),
        "signal_quote_checkpoint_hashes": sorted({q["source_checkpoint_physical_sha256"] for q in qT}),
        "eligible_quote_source_row_hashes": sorted(q["source_row_sha256"] for q in qT1),
        "eligible_quote_checkpoint_hashes": sorted({q["source_checkpoint_physical_sha256"] for q in qT1}),
        "signal_quote_evidence_digest": digest(qT), "eligible_quote_evidence_digest": digest(qT1),
        "signal_quote_age_seconds": [q.get("quote_age_seconds") for q in qT],
        "eligible_quote_age_seconds": [q.get("quote_age_seconds") for q in qT1],
        "signal_cross_leg_timestamp_skew_seconds": T.get("cross_leg_timestamp_skew_seconds"),
        "eligible_cross_leg_timestamp_skew_seconds": T1.get("cross_leg_timestamp_skew_seconds"),
        "scenario_limit_name": limit_name,
    }


def build_rows(data=None):
    data = data or _make_inputs()
    # Session-level source rows are shared by all five entry scenarios.
    session_obs = {}
    for (key, sess), row in data["legacy_sessions"].items():
        family = data["candidates"][key]["candidate_identity"]["strategy_family"]
        if family not in FOUR_FAMILIES:
            session_obs[(key, sess)] = row
    session_obs.update(data["new_sessions"])
    if len(session_obs) != 3790:
        raise RuntimeError("MERGED_SESSION_OBSERVATION_IDENTITY_MISMATCH")

    out = []
    summaries = collections.Counter()
    family_summary = collections.defaultdict(collections.Counter)
    signal_scenario_count = 0
    repeated_signals_suppressed = 0
    for pair in sorted(data["scenarios"]):
        key, entry_scenario = pair
        candidate = data["candidates"][key]
        family = candidate["candidate_identity"]["strategy_family"]
        foundation = data["foundation"][pair]
        if family in FOUR_FAMILIES:
            lifecycle = data["new_outcomes"][pair]
            raw_events = lifecycle.get("signals", [])
            entry_status = lifecycle.get("entry_reference_status")
            entry_value = lifecycle.get("modeled_entry_reference_premium_units")
        else:
            lifecycle = foundation
            raw_events = lifecycle.get("signal_events", [])
            entry_status = lifecycle.get("entry_reference_status")
            entry_value = lifecycle.get("modeled_entry_reference_premium_units")
        entry = {
            "candidate_key": key, "entry_scenario": entry_scenario, "entry_reference_status": entry_status,
            "modeled_entry_reference_premium_units": entry_value,
            "entry_scenario_classification": lifecycle.get("entry_scenario_classification"),
        }
        events = _signal_rows(lifecycle)
        if events:
            if entry_value is None or entry_status != "HYPOTHETICAL_D1_SCENARIO_REFERENCE_NOT_FILL":
                raise RuntimeError("MANAGEMENT_SIGNAL_WITHOUT_SUPPORTED_ENTRY:" + repr(pair))
            signal_scenario_count += 1
            repeated_signals_suppressed += max(0, len(events) - 1)
            first = events[0]
            if not first["trigger_values_used_session_T_only"]:
                raise RuntimeError("SIGNAL_NOT_SESSION_T_ONLY:" + repr(pair))
            expected_next = calendar_base.next_session(first["signal_session"], data["calendar"])
            if first["eligible_session"] != expected_next:
                raise RuntimeError("SIGNAL_NEXT_SESSION_MAPPING_MISMATCH:" + repr(pair))
            T = session_obs.get((key, first["signal_session"]))
            T1 = session_obs.get((key, expected_next))
            win = data["windows"][key].get("precommitted_observation_sessions", [])
            if first["signal_session"] not in win:
                raise RuntimeError("SIGNAL_SESSION_OUTSIDE_FROZEN_WINDOW:" + repr(pair))
            if expected_next in win and T1 is None:
                raise RuntimeError("WINDOW_HAS_NO_NEXT_SESSION_OBSERVATION:" + repr((key, expected_next)))
            if T is None:
                raise RuntimeError("SIGNAL_SESSION_OBSERVATION_MISSING:" + repr((key, first["signal_session"])))
            _verify_leg_quotes(candidate["parent_candidate"], T, first["signal_session"])
        else:
            first = None; T = T1 = None; expected_next = None
            repeated_signals_suppressed += 0
        source_daily = data["legacy_daily"] if family not in FOUR_FAMILIES else None
        if family not in FOUR_FAMILIES:
            for event in events:
                dr = source_daily.get((key, entry_scenario, event["signal_session"]))
                if dr is None or not set(event["signal_types"]).issubset(set(dr.get("trigger_signal_types", []))):
                    raise RuntimeError("LEGACY_SIGNAL_DAILY_OBSERVATION_BINDING_MISMATCH:" + repr(pair))
        for exit_scenario in EXIT_SCENARIOS:
            if not events:
                status = "NO_MANAGEMENT_SIGNAL" if entry_value is not None else "NO_HYPOTHETICAL_ENTRY_REFERENCE"
                attempt = {"status": status}
                signal_session = eligible_session = None
                signal_types = []
                T_digest = T1_digest = None
            else:
                signal_session = first["signal_session"]
                eligible_session = expected_next
                signal_types = first["signal_types"]
                attempt = _classify_attempt(lifecycle, first, T, T1, candidate["parent_candidate"], expected_next, exit_scenario)
                T_digest = digest(T) if T is not None else None
                T1_digest = digest(T1) if T1 is not None else None
            completed = attempt.get("modeled_net_pnl_premium_units") is not None
            status = attempt["status"]
            summaries[(family, exit_scenario, status)] += 1
            family_summary[family][status] += 1
            availability = eligible_session if status in {"MODELED_MARKETABLE_AT_T_PLUS_1_ASOF", "MODELED_INSIDE_SPREAD_FILL_ASSUMED", "OPEN_UNRESOLVED_ONE_SESSION_NO_FILL_NO_REATTEMPT", "OPEN_UNRESOLVED_EXIT_QUOTE_UNAVAILABLE", "EXPIRATION_BOUNDARY_UNRESOLVED"} else None
            out.append({
                "candidate_key": key, "candidate_evidence_digest": digest(candidate),
                "candidate_decision_date": candidate["candidate_identity"]["decision_date"],
                "strategy_family": family, "era": candidate["candidate_identity"].get("era"),
                "entry_scenario": entry_scenario, **entry,
                "entry_reference_is_actual_fill": False,
                "source_lifecycle_record_id": lifecycle.get("lifecycle_record_id"),
                "source_lifecycle_input": "PACKAGE572_V104" if family in FOUR_FAMILIES else "PACKAGE565_12_FAMILY_FOUNDATION",
                "predecessor_foundation_terminal_disposition": foundation.get("terminal_disposition"),
                "management_source_terminal_disposition": lifecycle.get("terminal_disposition"),
                "source_expiration_settlement_disposition": lifecycle.get("expiration_settlement_disposition"),
                "source_contract_authority_status": lifecycle.get("contract_authority_status"),
                "candidate_window_status": lifecycle.get("candidate_window_status"),
                "management_signal_session": signal_session, "management_signal_types": signal_types,
                "subsequent_signal_count_suppressed": max(0, len(events) - 1),
                "exit_scenario": exit_scenario, "exit_limit_basis": "SESSION_T_REVERSED_SIGNED_PACKAGE_QUOTE",
                "exit_order_eligible_session": eligible_session,
                "session_T_observation_digest": T_digest, "session_T_plus_1_observation_digest": T1_digest,
                "exit_order_attempt_count": 1 if events else 0,
                "exit_reattempt_policy": "NONE; unfilled remains open/unresolved",
                **attempt,
                "lifecycle_outcome_status": "COMPLETED_HYPOTHETICAL_MODELED_EXIT" if completed else status,
                "outcome_availability_date": availability,
                "outcome_availability_basis": "next-session exact source checkpoint; no historical arrival timestamp asserted" if availability else "NO_COMPLETED_MODELED_EXIT_OUTCOME",
                "actual_execution": "NOT_OBSERVED", "actual_realized_pnl": None,
                "settlement_exercise_assignment": "NOT_MODELED_SEPARATE_LIFECYCLE_POLICY_REQUIRED",
            })
    out.sort(key=lambda r: (r["candidate_decision_date"], r["candidate_key"], r["entry_scenario"], r["exit_scenario"]))
    if len(out) != 9875 or len({(r["candidate_key"], r["entry_scenario"], r["exit_scenario"]) for r in out}) != 9875:
        raise RuntimeError("EXIT_OUTPUT_CARDINALITY_OR_IDENTITY_INVALID")
    result = {
        "artifact_type": "sixteen_family_modeled_lifecycle_exit_result_v101",
        "decision": "SIXTEEN_FAMILY_MODELED_LIFECYCLE_EXIT_REPLAY_COMPLETE",
        "candidate_count": 395, "entry_scenario_count": 1975, "exit_scenario_count": len(EXIT_SCENARIOS),
        "modeled_exit_scenario_count": len(out), "signaled_entry_scenario_count": signal_scenario_count,
        "signal_counts_by_family": {family: sum(1 for pair, row in data["foundation"].items()
            if data["candidates"][pair[0]]["candidate_identity"]["strategy_family"] == family and
            (row.get("signal_events") or data["new_outcomes"].get(pair, {}).get("signals")))
            for family in sorted({c["candidate_identity"]["strategy_family"] for c in data["candidates"].values()})},
        "family_status_counts": {family: dict(sorted(counter.items())) for family, counter in sorted(family_summary.items())},
        "management_source_terminal_disposition_counts": dict(sorted(collections.Counter(
            data["new_outcomes"][pair].get("terminal_disposition") if data["candidates"][pair[0]]["candidate_identity"]["strategy_family"] in FOUR_FAMILIES
            else data["foundation"][pair].get("terminal_disposition") for pair in data["scenarios"]).items())),
        "predecessor_foundation_disposition_counts": dict(sorted(collections.Counter(x.get("terminal_disposition") for x in data["foundation"].values()).items())),
        "scenario_status_counts": [{"strategy_family": f, "exit_scenario": s, "status": st, "count": n}
                                   for (f, s, st), n in sorted(summaries.items())],
        "signal_events_suppressed_after_first_order": repeated_signals_suppressed,
        "verified_dollar_outcomes": 0, "actual_executions": 0,
        "full_universe_materialized": False, "parent_universe_structures": 119832184,
        "source_bindings": data["bindings"],
        "v104_source_decision_id": data["source_decision"]["decision_id"],
        "v104_source_decision_record_sha256": data["source_decision"]["record_sha256"],
        "v104_predecessor_validation": data["validation_572"],
        "package565_predecessor_validation": data["validation_565"],
        "deterministic_byte_identical_double_replay": False,
    }
    return out, result


def _write_json(path: Path, value):
    payload = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")
    if path.exists() and path.read_bytes() != payload:
        raise RuntimeError("OUTPUT_CONFLICT_NO_REPLACE:" + str(path))
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)


def main():
    started = time.perf_counter(); tracemalloc.start()
    frozen_inputs = _make_inputs()
    rows1, result1 = build_rows(frozen_inputs)
    rows2, result2 = build_rows(frozen_inputs)
    encoded1 = b"".join((json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii") for r in rows1)
    encoded2 = b"".join((json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii") for r in rows2)
    if encoded1 != encoded2:
        raise SystemExit("NONDETERMINISTIC_EXIT_REPLAY")
    if hashlib.sha256(encoded1).hexdigest() != hashlib.sha256(encoded2).hexdigest():
        raise SystemExit("NONDETERMINISTIC_EXIT_DIGEST")
    result1["deterministic_byte_identical_double_replay"] = True
    result1["exit_rows_canonical_sha256"] = hashlib.sha256(encoded1).hexdigest()
    result1["runtime_seconds_two_passes"] = round(time.perf_counter() - started, 3)
    _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    result1["peak_python_tracemalloc_bytes"] = peak
    from tools.workflow.research_v2 import validate_sixteen_family_modeled_lifecycle_exit_v101 as independent
    validation = independent.validate(rows1, result1)
    if validation.get("errors") != 0:
        raise SystemExit("INDEPENDENT_EXIT_VALIDATION_FAILED:" + json.dumps(validation.get("error_counts"), sort_keys=True))
    result1["independent_validation"] = validation
    result1["decision"] = "SIXTEEN_FAMILY_MODELED_LIFECYCLE_EXIT_REPLAY_COMPLETE"
    # Partition the compact output by decision date; shared source rows remain in their immutable predecessors.
    partitions = collections.defaultdict(list)
    for row in rows1:
        partitions[row["candidate_decision_date"]].append(row)
    output_files = {}
    for day, values in sorted(partitions.items()):
        path = OUT / "date_partitions_v101" / day / "modeled_exit_scenarios.jsonl"
        payload = b"".join((json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii") for r in values)
        if path.exists() and path.read_bytes() != payload:
            raise SystemExit("OUTPUT_PARTITION_CONFLICT_NO_REPLACE:" + str(path))
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(payload)
        output_files[str(path.relative_to(ROOT)).replace("\\", "/")] = {"rows": len(values), "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
    result1["output_partitions"] = output_files
    result1["output_file_count"] = len(output_files)
    result1["output_bytes"] = sum(x["bytes"] for x in output_files.values())
    _write_json(OUT / "independent_validation_v101.json", validation)
    _write_json(OUT / "result_v101.json", result1)
    print(json.dumps({k: result1[k] for k in ("decision", "candidate_count", "entry_scenario_count", "exit_scenario_count", "modeled_exit_scenario_count", "signaled_entry_scenario_count", "signal_events_suppressed_after_first_order", "exit_rows_canonical_sha256", "runtime_seconds_two_passes", "peak_python_tracemalloc_bytes", "output_bytes", "output_file_count", "family_status_counts")}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
