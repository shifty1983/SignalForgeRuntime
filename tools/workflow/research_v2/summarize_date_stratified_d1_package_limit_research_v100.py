"""Build reproducible date/family/market-condition summaries from package 561 rows."""
from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path
import statistics

ROOT = Path.cwd()
PACKAGE = ROOT / "artifacts/current_run/561_date_stratified_d1_package_limit_research_v100"


def counter_map(counter):
    return {"|".join(map(str, k if isinstance(k, tuple) else (k,))): v for k, v in sorted(counter.items(), key=lambda x: str(x[0]))}


def age_bin(age):
    if age is None:
        return "AGE_UNAVAILABLE"
    if age <= 60:
        return "AGE_LE_60S"
    if age <= 900:
        return "AGE_61_TO_900S"
    return "AGE_GT_900S"


def spread_bin(spread):
    if spread is None:
        return "SPREAD_UNAVAILABLE"
    if spread == 0:
        return "ZERO_SPREAD"
    if spread <= .25:
        return "LE_0_25_PREMIUM_POINTS"
    if spread <= 1:
        return "GT_0_25_TO_1_PREMIUM_POINTS"
    return "GT_1_PREMIUM_POINT"


def qstats(values):
    if not values:
        return {"count": 0, "min": None, "median": None, "p90": None, "p95": None, "max": None}
    values = sorted(values)
    quantile = lambda q: values[min(len(values) - 1, int(q * (len(values) - 1)))]
    return {"count": len(values), "min": min(values), "median": statistics.median(values),
            "p90": quantile(.90), "p95": quantile(.95), "max": max(values)}


def retain_each_missing_d_leg(row):
    mismatches = [x for x in row["D_quote_legs"] if x.get("status") == "SOURCE_IDENTITY_MISMATCH"]
    if not mismatches or len(row["D_quote_legs"]) != 1:
        return row
    previous = mismatches[0]
    row["D_quote_legs"] = [{"status": "SOURCE_IDENTITY_MISMATCH", "contract_identifier": leg.get("contract_id"),
        "action": "BUY" if leg.get("side") == "long" else "SELL" if leg.get("side") == "short" else "INVALID_SIDE",
        "quantity_contracts": leg.get("quantity"),
        "expected_identity": {k: leg.get(k) for k in ("symbol", "expiration", "right", "strike", "contract_id")},
        "parent_option_chain_source": previous.get("parent_option_chain_source") or (row["parent_candidate"].get("provenance") or {}).get("option_chain_source"),
        "parent_option_chain_source_sha256": previous.get("parent_option_chain_source_sha256") or (row["parent_candidate"].get("provenance") or {}).get("option_chain_source_sha256"),
        "observed_D_chain_archive_sha256": previous.get("observed_D_chain_archive_sha256")}
        for leg in row["parent_candidate"].get("legs", [])]
    return row


def main():
    candidates_path = PACKAGE / "stratified_candidates_v100.jsonl"
    pre_normalization_sha = hashlib.sha256(candidates_path.read_bytes()).hexdigest()
    candidates = [retain_each_missing_d_leg(json.loads(line)) for line in candidates_path.read_text(encoding="utf-8").splitlines()]
    normalized = "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in candidates).encode("utf-8")
    candidates_path.write_bytes(normalized)
    normalized_sha = hashlib.sha256(normalized).hexdigest()
    scenarios = [json.loads(line) for line in (PACKAGE / "modeled_scenarios_v100.jsonl").read_text(encoding="utf-8").splitlines()]
    candidate_counts = collections.Counter()
    leg_statuses = collections.Counter()
    age_counts = collections.Counter()
    age_values = collections.defaultdict(list)
    spreads = collections.defaultdict(list)
    skews = collections.defaultdict(list)
    candidate_context = {}
    for row in candidates:
        i = row["candidate_identity"]
        year = i["decision_date"][:4]
        direction = (row.get("D_package_quote") or {}).get("direction", "D_LIMIT_UNAVAILABLE")
        tier = row["selection"]["D_liquidity_tier"]
        d1class = row["SPY_environment"]["SPY_move_class"]
        candidate_context[i["candidate_key"]] = (i, year, direction, tier, d1class)
        candidate_counts[("candidate", "era", i["era"])] += 1
        for key, value in (("year", year), ("date", i["decision_date"]), ("family", i["strategy_family"]),
                           ("direction", direction), ("D_liquidity", tier), ("D1_availability", row["D1_quote_availability"]),
                           ("SPY_move", d1class), ("contract_authority", row["contract_authority_status"])):
            candidate_counts[("candidate", key, value)] += 1
        candidate_counts[("candidate", "era_year_family", i["era"], year, i["strategy_family"])] += 1
        candidate_counts[("candidate", "date_family", i["decision_date"], i["strategy_family"])] += 1
        candidate_counts[("candidate", "date_family_direction", i["decision_date"], i["strategy_family"], direction)] += 1
        for session, key in (("D", "D_quote_legs"), ("D1", "D1_quote_legs")):
            for leg in row[key]:
                status = leg["status"]
                leg_statuses[(session, "era", i["era"], status)] += 1
                leg_statuses[(session, "year", year, status)] += 1
                leg_statuses[(session, "family", i["strategy_family"], status)] += 1
                leg_statuses[(session, "status", status)] += 1
                age = leg.get("quote_age_seconds")
                age_counts[(session, "age_bin", age_bin(age))] += 1
                age_counts[(session, "era_age_bin", i["era"], age_bin(age))] += 1
                age_counts[(session, "family_age_bin", i["strategy_family"], age_bin(age))] += 1
                if age is not None:
                    age_values[(session, "all")].append(age)
                    age_values[(session, "era", i["era"])].append(age)
                    age_values[(session, "family", i["strategy_family"])].append(age)
                    age_values[(session, "era_family", i["era"], i["strategy_family"])].append(age)
        for session, key in (("D", "D_package_quote"), ("D1", "D1_package_quote")):
            quote = row.get(key)
            spread = quote.get("spread") if quote else None
            spreads[(session, "spread_bin", spread_bin(spread))].append(spread) if spread is not None else None
            if spread is not None:
                spreads[(session, "era", i["era"])].append(spread)
                spreads[(session, "family", i["strategy_family"])].append(spread)
                spreads[(session, "era_family_direction", i["era"], i["strategy_family"], direction)].append(spread)
        for session, key in (("D", "D_cross_leg_timestamp_skew_seconds"), ("D1", "D1_cross_leg_timestamp_skew_seconds")):
            skew = row.get(key)
            if skew is not None:
                skews[(session, "all")].append(skew)
                skews[(session, "era", i["era"])].append(skew)
                skews[(session, "family", i["strategy_family"])].append(skew)
                skews[(session, "era_family", i["era"], i["strategy_family"])].append(skew)
    scenario_counts = collections.Counter()
    scenario_fill_counts = collections.Counter()
    limits_by_candidate = collections.defaultdict(dict)
    scenario_context = {}
    for row in scenarios:
        ident = row["candidate_identity"]
        _, year, direction, tier, spy_move = candidate_context[ident["candidate_key"]]
        cls = row["classification_with_inside_spread_assumption"]
        limits_by_candidate[ident["candidate_key"]][row["scenario"]] = row["D_package_cashflow_limit_premium_units"]
        scenario_context[ident["candidate_key"]] = (ident, year, direction, tier, spy_move)
        scenario_fill_counts[(row["scenario"], "inside_assumption", cls)] += 1
        cls_no_inside = row["classification_without_inside_spread_assumption"]
        scenario_fill_counts[(row["scenario"], "no_inside_assumption", cls_no_inside)] += 1
        for key in (("scenario_class", row["scenario"], cls),
                    ("era_scenario_class", ident["era"], row["scenario"], cls),
                    ("year_scenario_class", year, row["scenario"], cls),
                    ("date_scenario_class", ident["decision_date"], row["scenario"], cls),
                    ("family_scenario_class", ident["strategy_family"], row["scenario"], cls),
                    ("direction_scenario_class", direction, row["scenario"], cls),
                    ("D_liquidity_scenario_class", tier, row["scenario"], cls),
                    ("SPY_move_scenario_class", spy_move, row["scenario"], cls)):
            scenario_counts[key] += 1
    limit_deltas = collections.defaultdict(list)
    for candidate_key, scenario_limits in limits_by_candidate.items():
        marketable = scenario_limits.get("MARKETABLE")
        if marketable is None:
            continue
        ident, year, direction, tier, spy_move = scenario_context[candidate_key]
        for scenario, limit in scenario_limits.items():
            if limit is None:
                continue
            delta = limit - marketable
            limit_deltas[(scenario, "all")].append(delta)
            limit_deltas[(scenario, "direction", direction)].append(delta)
            limit_deltas[(scenario, "era", ident["era"])].append(delta)
    limit_sensitivity = {"|".join(map(str, key)): qstats(value) for key, value in sorted(limit_deltas.items(), key=lambda x: str(x[0]))}
    fill_incidence = {}
    for scenario in sorted({x["scenario"] for x in scenarios}):
        for assumption in ("inside_assumption", "no_inside_assumption"):
            counts = {cls: scenario_fill_counts[(scenario, assumption, cls)] for cls in
                      ("MODELED_MARKETABLE_AT_D1_SNAPSHOT", "MODELED_INSIDE_SPREAD_FILL_ASSUMED", "MODELED_NO_FILL",
                       "UNOBSERVABLE_OR_INVALID", "EXPIRED_OR_LIFECYCLE_BLOCKED")}
            observable = sum(counts[x] for x in ("MODELED_MARKETABLE_AT_D1_SNAPSHOT", "MODELED_INSIDE_SPREAD_FILL_ASSUMED", "MODELED_NO_FILL"))
            fill_incidence[f"{scenario}|{assumption}"] = {"scenario_cases": sum(counts.values()), "classifications": counts,
                "observable_nonexpired_cases": observable,
                "no_fill_fraction_of_observable_nonexpired": counts["MODELED_NO_FILL"] / observable if observable else None}
    age_summary = {"|".join(map(str, key)): qstats(value) for key, value in sorted(age_values.items(), key=lambda x: str(x[0]))}
    spread_summary = {"|".join(map(str, key)): qstats(value) for key, value in sorted(spreads.items(), key=lambda x: str(x[0]))}
    skew_summary = {"|".join(map(str, key)): qstats(value) for key, value in sorted(skews.items(), key=lambda x: str(x[0]))}
    report = {"artifact_type": "date_stratified_d1_package_limit_dimensional_sensitivity_v100",
              "sample_rows_sha256": normalized_sha,
              "pre_normalization_sample_rows_sha256": pre_normalization_sha,
              "scenario_rows_sha256": hashlib.sha256((PACKAGE / "modeled_scenarios_v100.jsonl").read_bytes()).hexdigest(),
              "scope": "descriptive counts for the prespecified date-stratified sample; purposive dates and conditional hash sampling do not yield population estimates",
              "candidate_coverage": counter_map(candidate_counts), "leg_quote_statuses": counter_map(leg_statuses),
              "quote_age_buckets": counter_map(age_counts), "quote_age_seconds": age_summary,
              "package_spread_premium_points": spread_summary, "cross_leg_timestamp_skew_seconds": skew_summary,
              "scenario_classifications_with_inside_spread_assumption": counter_map(scenario_counts),
              "scenario_fill_no_fill_incidence": fill_incidence,
              "package_limit_price_sensitivity_from_marketable_premium_points": limit_sensitivity,
              "edge_budget_feasibility": "NOT_ESTIMABLE: no prior date-D expected-edge fields are populated in sampled Stage06 parents",
              "dollar_outcomes": "none; all selected candidates remain premium points x contracts because exact contract multipliers/deliverables are unresolved",
              "fill_status": "hypothetical D1 snapshot classification only; not intraday range, observed fill, or calibrated probability"}
    mismatch_legs = [leg for row in candidates for leg in row["D_quote_legs"] if leg.get("status") == "SOURCE_IDENTITY_MISMATCH"]
    missing_source_by_date = {}
    for row in candidates:
        mismatch = [x for x in row["D_quote_legs"] if x.get("status") == "SOURCE_IDENTITY_MISMATCH"]
        if not mismatch:
            continue
        day = row["candidate_identity"]["decision_date"]
        entry = missing_source_by_date.setdefault(day, {"candidate_count": 0, "leg_disposition_count": 0, "source_paths": set(), "expected_sha256s": set()})
        entry["candidate_count"] += 1
        entry["leg_disposition_count"] += len(mismatch)
        entry["source_paths"].update(x.get("parent_option_chain_source") for x in mismatch if x.get("parent_option_chain_source"))
        entry["expected_sha256s"].update(x.get("parent_option_chain_source_sha256") for x in mismatch if x.get("parent_option_chain_source_sha256"))
    missing_source_by_date = {day: {**item, "source_paths": sorted(item["source_paths"]), "expected_sha256s": sorted(item["expected_sha256s"])} for day, item in sorted(missing_source_by_date.items())}
    report["D_source_unavailable"] = {"candidate_count": sum(any(x.get("status") == "SOURCE_IDENTITY_MISMATCH" for x in row["D_quote_legs"]) for row in candidates),
        "per_leg_disposition_count": len(mismatch_legs), "parent_leg_identity_preserved": all(len(row["D_quote_legs"]) == len(row["parent_candidate"].get("legs", [])) for row in candidates),
        "parent_source_paths": sorted({x.get("parent_option_chain_source") for x in mismatch_legs}),
        "missing_parent_source_paths": sorted({x.get("parent_option_chain_source") for x in mismatch_legs if x.get("parent_option_chain_source") and not Path(x["parent_option_chain_source"]).is_file()})}
    (PACKAGE / "D_source_dispositions_v100.json").write_text(json.dumps({"artifact_type": "d1_source_unavailable_per_leg_dispositions_v100",
        "candidate_rows": len(candidates), "candidate_count_with_D_source_identity_mismatch": report["D_source_unavailable"]["candidate_count"],
        "missing_D_quote_leg_dispositions": len(mismatch_legs), "every_parent_leg_retained": report["D_source_unavailable"]["parent_leg_identity_preserved"],
        "pre_normalization_candidate_rows_sha256": pre_normalization_sha, "normalized_candidate_rows_sha256": normalized_sha,
        "transformation_idempotent": all(len(row["D_quote_legs"]) == len(row["parent_candidate"].get("legs", [])) for row in candidates),
        "missing_original_parent_source_paths": [{"path": x, "exists": Path(x).is_file()} for x in report["D_source_unavailable"]["missing_parent_source_paths"]]}, indent=2) + "\n", encoding="utf-8")
    dispositions = json.loads((PACKAGE / "D_source_dispositions_v100.json").read_text(encoding="utf-8"))
    dispositions["missing_source_by_date"] = missing_source_by_date
    (PACKAGE / "D_source_dispositions_v100.json").write_text(json.dumps(dispositions, indent=2) + "\n", encoding="utf-8")
    (PACKAGE / "dimensional_sensitivity_v100.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"candidate_rows": len(candidates), "scenario_rows": len(scenarios),
                      "families": len({x["candidate_identity"]["strategy_family"] for x in candidates}),
                      "output": str(PACKAGE / "dimensional_sensitivity_v100.json")}, indent=2))


if __name__ == "__main__":
    main()
