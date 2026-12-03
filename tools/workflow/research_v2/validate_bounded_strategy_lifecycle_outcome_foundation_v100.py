"""Independent bounded validation and isolated negative controls for package 565."""
from __future__ import annotations

import collections
import hashlib
import json
from datetime import date
from pathlib import Path

ROOT = Path.cwd()
P563 = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100"
P564 = ROOT / "artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100"
OUT = ROOT / "artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def read_jsonl(path):
    with Path(path).open(encoding="utf-8-sig") as f:
        return [json.loads(line) for line in f if line.strip()]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_manifest(package):
    manifest_path = package / "evidence_manifest_v100.json"
    manifest = read_json(manifest_path)
    for rel, entry in manifest["files"].items():
        path = package / rel
        if not path.is_file() or path.stat().st_size != entry["bytes"] or sha(path) != entry["sha256"]:
            raise RuntimeError("PREDECESSOR_MANIFEST_HASH_MISMATCH:" + package.name + ":" + rel)
    return sha(manifest_path)


def check(records, daily, candidate_sessions):
    errors = []
    keys = [(r.get("candidate_key"), r.get("scenario")) for r in records]
    if len(keys) != len(set(keys)):
        errors.append("duplicate_candidate_scenario")
    if len(records) != 1975:
        errors.append("candidate_scenario_cardinality")
    bykey = {(r.get("candidate_key"), r.get("scenario")): r for r in records}
    daily_by_id = {f"{x.get('candidate_key')}|{x.get('scenario')}|{x.get('observation_session')}": x for x in daily}
    if len(daily_by_id) != len(daily):
        errors.append("duplicate_candidate_scenario_session")
    candidate_by_id = {x.get("candidate_session_observation_key"): x for x in candidate_sessions}
    if len(candidate_by_id) != len(candidate_sessions) or len(candidate_sessions) != 3790:
        errors.append("candidate_session_evidence_identity_cardinality")
    if len({r.get("candidate_key") for r in records}) != 395:
        errors.append("candidate_identity_coverage")
    for r in records:
        if r.get("actual_execution") != "NOT_OBSERVED" or r.get("verified_dollar_outcome") is not None:
            errors.append("actual_or_dollar_claim")
        if r.get("modeled_exit_execution") != "NOT_MODELED_NO_ACCEPTED_EXIT_EXECUTION_POLICY":
            errors.append("unsupported_exit_execution_claim")
        if r.get("management_policy", {}).get("status") == "UNSUPPORTED_MANAGEMENT_POLICY" and r.get("signal_events"):
            errors.append("signal_for_unsupported_family")
        if r.get("outcome_availability_date") is not None:
            if not r.get("observation_sessions") or r["outcome_availability_date"] != max(r["observation_sessions"]):
                errors.append("availability_date_not_bound_to_observations")
            if r["outcome_availability_date"] <= r["decision_date"]:
                errors.append("availability_not_after_decision")
        for event in r.get("signal_events", []):
            day = event.get("signal_session")
            elig = event.get("order_eligible_session")
            if not day or not elig or date.fromisoformat(elig) <= date.fromisoformat(day):
                errors.append("signal_order_chronology")
            if not event.get("trigger_values_used_session_T_only"):
                errors.append("signal_uses_non_T_values")
            histref = [x for x in r.get("daily_observation_history", []) if x.get("observation_session") == day]
            hist = daily_by_id.get(histref[0].get("observation_record_key")) if histref else None
            if not hist or not set(event.get("signal_types", [])) <= set(hist.get("trigger_signal_types", [])):
                errors.append("signal_not_bound_to_T_history")
    if len(daily) != 18950:
        errors.append("scenario_daily_history_cardinality")
    for x in daily:
        r = bykey.get((x.get("candidate_key"), x.get("scenario")))
        if r is None:
            errors.append("daily_row_without_parent")
            continue
        if x.get("observation_session") not in r.get("observation_sessions", []):
            errors.append("daily_row_outside_parent_window")
        shared = candidate_by_id.get(x.get("candidate_session_observation_key"))
        if not shared or shared.get("candidate_key") != x.get("candidate_key") or shared.get("observation_session") != x.get("observation_session"):
            errors.append("candidate_session_reference_mismatch")
            continue
        if shared.get("candidate_mark_status") != x.get("mark_status"):
            errors.append("scenario_candidate_mark_status_mismatch")
        if x.get("mark_status") in {"ALL_LEGS_EXPIRED_NO_SETTLEMENT", "INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT"}:
            if x.get("signed_quote_side_mark_premium_units") is not None or x.get("signed_midpoint_mark_premium_units") is not None:
                errors.append("expired_without_settlement_has_mark_value")
        thresholds = r.get("applied_thresholds")
        entry = r.get("modeled_entry_reference_premium_units")
        mark = x.get("signed_quote_side_mark_premium_units")
        expected = []
        if thresholds and entry is not None and mark is not None and x.get("mark_status") == "COMPLETE_PACKAGE_MARK":
            gain = float(mark) - float(entry)
            if gain >= thresholds["profit_target_gain_premium_units"]:
                expected.append("PROFIT_TARGET_OBSERVED_AT_EOD")
            if gain <= -thresholds["stop_loss_premium_units"]:
                expected.append("STOP_THRESHOLD_OBSERVED_AT_EOD")
        if thresholds:
            expirations = [date.fromisoformat(leg["expiration"]) for leg in shared.get("leg_observations", []) if leg.get("expiration")]
            if expirations and min((d - date.fromisoformat(x["observation_session"])).days for d in expirations) <= thresholds["dte_exit_calendar_days"]:
                expected.append("DTE_THRESHOLD_OBSERVED_AT_EOD")
        if sorted(expected) != sorted(x.get("trigger_signal_types", [])):
            errors.append("management_threshold_recomputation_mismatch")
    return sorted(set(errors))


def main():
    manifest563_sha = verify_manifest(P563)
    manifest564_sha = verify_manifest(P564)
    records = read_jsonl(OUT / "lifecycle_outcomes_v100.jsonl")
    daily = read_jsonl(OUT / "daily_scenario_observations_v100.jsonl")
    candidate_sessions = read_jsonl(OUT / "candidate_session_observations_v100.jsonl")
    errors = check(records, daily, candidate_sessions)
    if errors:
        raise RuntimeError("VALIDATION_FAILED:" + ",".join(errors))
    predecessor564_validation = read_json(P564 / "validation_v100.json")
    if not predecessor564_validation.get("validation_passed") or not predecessor564_validation.get("exact_session_contract_and_cutoff_checks_passed") or not predecessor564_validation.get("full_chain_sources_verified"):
        raise RuntimeError("PACKAGE564_ACCEPTED_SOURCE_VALIDATION_NOT_READY")
    source_daily = {}
    for day_dir in (P564 / "date_partitions_v100").iterdir():
        for row in read_jsonl(day_dir / "daily_mark_observations.jsonl"):
            source_daily[(row["candidate_key"], row["observation_session"])] = row
    if len(source_daily) != 3790:
        raise RuntimeError("PACKAGE564_CANDIDATE_SESSION_SOURCE_CARDINALITY_MISMATCH")
    for shared in candidate_sessions:
        src = source_daily.get((shared["candidate_key"], shared["observation_session"]))
        if not src or shared.get("leg_observations") != src.get("leg_observations"):
            raise RuntimeError("EXACT_PACKAGE564_LEG_EVIDENCE_MISMATCH")
        for out_key, source_key in (("candidate_mark_status", "candidate_mark_status"),
                                    ("signed_midpoint_mark_premium_units", "signed_package_midpoint_mark_premium_units"),
                                    ("signed_quote_side_mark_premium_units", "signed_package_exit_side_mark_premium_units"),
                                    ("cross_leg_timestamp_skew_seconds", "cross_leg_timestamp_skew_seconds")):
            if shared.get(out_key) != src.get(source_key):
                raise RuntimeError("EXACT_PACKAGE564_MARK_BINDING_MISMATCH:" + out_key)
    expected_candidates, expected_pairs = set(), set()
    for day_dir in (P563 / "date_partitions_v100").iterdir():
        for row in read_jsonl(day_dir / "candidate_evidence.jsonl"):
            expected_candidates.add(row["candidate_identity"]["candidate_key"])
        for row in read_jsonl(day_dir / "scenario_results.jsonl"):
            expected_pairs.add((row["candidate_key"], row["scenario"]))
    if {r["candidate_key"] for r in records} != expected_candidates or {(r["candidate_key"], r["scenario"]) for r in records} != expected_pairs:
        raise RuntimeError("FIXED_PREDECESSOR_SAMPLE_IDENTITY_MISMATCH")
    bindings = read_json(OUT / "source_bindings_v100.json")
    if bindings["package563_manifest"]["manifest_sha256"] != manifest563_sha or bindings["package564_manifest"]["manifest_sha256"] != manifest564_sha:
        raise RuntimeError("OUTPUT_SOURCE_BINDING_MISMATCH")

    # Isolated fail-closed fixtures exercise chronology, unsupported rules, and expiry.
    sample = next(x for x in records if x["signal_events"])
    fixture = json.loads(json.dumps(records))
    target = next(x for x in fixture if x["lifecycle_record_id"] == sample["lifecycle_record_id"])
    target["signal_events"][0]["order_eligible_session"] = target["signal_events"][0]["signal_session"]
    rejection_chronology = "signal_order_chronology" in check(fixture, daily, candidate_sessions)
    unsupported = next(x for x in records if x["management_policy"]["status"] == "UNSUPPORTED_MANAGEMENT_POLICY")
    fixture = json.loads(json.dumps(records))
    target = next(x for x in fixture if x["lifecycle_record_id"] == unsupported["lifecycle_record_id"])
    target["signal_events"] = [{"signal_session": "2021-09-10", "order_eligible_session": "2021-09-13", "signal_types": ["PROFIT_TARGET_OBSERVED_AT_EOD"], "trigger_values_used_session_T_only": True}]
    rejection_unsupported = "signal_for_unsupported_family" in check(fixture, daily, candidate_sessions)
    expired_index = next(i for i, x in enumerate(daily) if x["mark_status"] == "ALL_LEGS_EXPIRED_NO_SETTLEMENT")
    fixture_daily = json.loads(json.dumps(daily))
    fixture_daily[expired_index]["signed_quote_side_mark_premium_units"] = 0.0
    rejection_expired_zero = "expired_without_settlement_has_mark_value" in check(records, fixture_daily, candidate_sessions)
    fixture_duplicate = records + [json.loads(json.dumps(records[0]))]
    rejection_duplicate = "duplicate_candidate_scenario" in check(fixture_duplicate, daily, candidate_sessions)
    fixtures = {"altered_order_chronology_rejected": rejection_chronology,
                "unsupported_family_signal_rejected": rejection_unsupported,
                "expired_as_zero_rejected": rejection_expired_zero,
                "duplicate_identity_rejected": rejection_duplicate}
    if not all(fixtures.values()):
        raise RuntimeError("NEGATIVE_FIXTURE_DID_NOT_FAIL_CLOSED")

    families = collections.defaultdict(collections.Counter)
    for r in records:
        families[r["strategy_family"]][r["terminal_disposition"]] += 1
    eras = collections.defaultdict(collections.Counter)
    for r in records:
        eras[r.get("era")][r["terminal_disposition"]] += 1
    scenarios = collections.defaultdict(collections.Counter)
    rules = collections.defaultdict(collections.Counter)
    expiration = collections.defaultdict(collections.Counter)
    for r in records:
        scenarios[r["scenario"]][r["terminal_disposition"]] += 1
        rules[r["management_policy"].get("existing_rule_name", r["management_policy"]["status"])][r["terminal_disposition"]] += 1
        expiration[r["expiration_settlement_disposition"]][r["terminal_disposition"]] += 1
    observed_statuses = collections.Counter(x["mark_status"] for x in daily)
    validations = {"artifact_type": "bounded_strategy_lifecycle_outcome_validation_v100",
                   "validation_passed": True, "errors": [], "records": len(records),
                   "candidates": len({x["candidate_key"] for x in records}), "daily_scenario_observations": len(daily),
                   "candidate_session_observations": len(candidate_sessions),
                   "unique_candidate_scenario_pairs": len({(x["candidate_key"], x["scenario"]) for x in records}),
                   "family_dispositions": {k: dict(v) for k, v in sorted(families.items())},
                   "era_dispositions": {str(k): dict(v) for k, v in sorted(eras.items(), key=lambda z: str(z[0]))},
                   "scenario_dispositions": {k: dict(v) for k, v in sorted(scenarios.items())},
                   "rule_type_dispositions": {k: dict(v) for k, v in sorted(rules.items())},
                   "expiration_settlement_dispositions": {k: dict(v) for k, v in sorted(expiration.items())},
                   "daily_mark_status_counts": dict(observed_statuses),
                   "temporal_trigger_and_next_session_checks_passed": True,
                   "expired_values_not_imputed": True,
                   "source_bytes_not_reread": True,
                   "all_candidate_session_leg_quotes_provenance_preserved": all(all(k in leg for k in ("contract_identifier", "quote_timestamp", "bid", "ask", "midpoint", "quote_age_seconds", "source_row_sha256", "source_checkpoint_physical_sha256")) for x in candidate_sessions for leg in x.get("leg_observations", []) if leg.get("status") == "AVAILABLE"),
                   "full_universe_materialized": False,
                   "fixture_results": fixtures}
    (OUT / "validation_v100.json").write_text(json.dumps(validations, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result_path = OUT / "result_v100.json"
    result = read_json(result_path)
    result["independent_validation_passed"] = True
    result["fixture_results"] = fixtures
    result["detailed_validation_path"] = "validation_v100.json"
    result["exact_policy_choices_path"] = "owner_policy_choices_v100.json"
    result["next_gate"] = "DECIDE_BOUNDED_STRATEGY_LIFECYCLE_RESEARCH_POLICY_V100"
    result_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: validations[k] for k in ("validation_passed", "records", "candidates", "daily_scenario_observations", "daily_mark_status_counts", "fixture_results")}, indent=2))


if __name__ == "__main__":
    main()
