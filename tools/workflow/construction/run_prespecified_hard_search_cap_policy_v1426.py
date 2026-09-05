
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

VERSION = "1.0.426"

V1422_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_profile_full_v1120_and_bind_search_dimensions_v1422/"
    "profile_full_v1120_and_bind_search_dimensions_result_v1422.json"
)
V1422_PROFILE_REL = Path(
    "artifacts/current_run/"
    "06_profile_full_v1120_and_bind_search_dimensions_v1422/"
    "full_v1120_search_dimension_profile_v1422.json"
)
V1422_DIMENSION_REL = Path(
    "artifacts/current_run/"
    "06_profile_full_v1120_and_bind_search_dimensions_v1422/"
    "forecast_conditioned_search_dimension_contract_v1422.json"
)
V1425_REL = Path(
    "artifacts/current_run/"
    "06_construction_search_rebuild_foundation_closure_v1425/"
    "construction_search_rebuild_foundation_closure_result_v1425.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_prespecified_hard_search_cap_policy_v1426"
)

HORIZONS = [5, 10, 20, 40, 60]
REQUEST_COUNT = 193
RIGHT_COUNT = 2

# Deterministic cap derivations from the accepted v1422 distributions.
#
# Expiries:
#   two actual expiry anchors per Forecast horizon (nearest <= and nearest >=),
#   deduplicated across five horizons => absolute maximum 10.
#
# Strike anchors:
#   v1422 p25 strikes per symbol/expiration/right = 25.
#   Use the largest EVEN integer <= p25 so the pool can remain balanced around
#   spot / move / delta anchors without introducing an arbitrary odd slot.
#
# Multi-time expiry pairs:
#   one best ordered actual expiry pair for each ordered Forecast horizon pair.
#   Five horizons yield C(5,2) = 10 possible horizon pairs.
#
# Candidate budgets:
#   operator hard ceiling = 64
#   request hard ceiling = 512
#   global ceiling = request_count * request ceiling = 98,816
#
# These are SEARCH budgets, not final economic ranking thresholds.
MAX_EXPIRY_ANCHORS_PER_HORIZON = 2
MAX_UNIQUE_EXPIRIES_PER_REQUEST = len(HORIZONS) * MAX_EXPIRY_ANCHORS_PER_HORIZON
MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST = math.comb(len(HORIZONS), 2)

MAX_PARTNER_STRIKES_PER_ANCHOR = 4
MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST = 64
MAX_CANDIDATES_PER_REQUEST = 512
MAX_CANDIDATES_GLOBAL = REQUEST_COUNT * MAX_CANDIDATES_PER_REQUEST


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except Exception:
        return None
    return number if math.isfinite(number) else None


def require_number(
    obj: dict[str, Any],
    path: tuple[str, ...],
    blockers: list[str],
) -> float | None:
    cur: Any = obj

    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            blockers.append(
                "missing_numeric_path:" + ".".join(path)
            )
            return None
        cur = cur[key]

    number = finite_number(cur)

    if number is None:
        blockers.append(
            "nonfinite_numeric_path:" + ".".join(path)
        )

    return number


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1422_result_path = repo / V1422_RESULT_REL
    v1422_profile_path = repo / V1422_PROFILE_REL
    v1422_dimension_path = repo / V1422_DIMENSION_REL
    v1425_path = repo / V1425_REL

    for label, path in (
        ("v1422 result", v1422_result_path),
        ("v1422 profile", v1422_profile_path),
        ("v1422 dimension contract", v1422_dimension_path),
        ("v1425 closure", v1425_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1422 = read_json(v1422_result_path)
    profile = read_json(v1422_profile_path)
    dimension = read_json(v1422_dimension_path)
    v1425 = read_json(v1425_path)

    blockers = []

    if v1425.get("is_ready") is not True:
        blockers.append("v1425_not_ready")
    if v1425.get("decision") != (
        "CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1425_decision_mismatch")
    if v1425.get("foundation_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1425_foundation_not_complete_accepted")
    if v1425.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        blockers.append("v1425_construction_not_active_update")
    if v1425.get("hard_numeric_search_caps_bound") is not False:
        blockers.append("v1425_hard_caps_already_bound")
    if v1425.get("structure_enumeration_authorized") is not False:
        blockers.append("v1425_structure_enumeration_authorized")
    if v1425.get("candidate_generation_authorized") is not False:
        blockers.append("v1425_candidate_generation_authorized")

    if v1422.get("is_ready") is not True:
        blockers.append("v1422_not_ready")
    if v1422.get("decision") != (
        "FULL_V1120_PROFILED_AND_FORECAST_CONDITIONED_SEARCH_DIMENSIONS_BOUND_ACCEPTED"
    ):
        blockers.append("v1422_decision_mismatch")
    if v1422.get("contract_count") != 168416:
        blockers.append("v1422_contract_count_not_168416")
    if v1422.get("symbol_count") != 193:
        blockers.append("v1422_symbol_count_not_193")
    if v1422.get("forecast_horizons") != HORIZONS:
        blockers.append("v1422_horizons_mismatch")
    if v1422.get("spot_coverage_fraction") != 1.0:
        blockers.append("v1422_spot_coverage_not_full")
    if v1422.get("delta_coverage_fraction") != 1.0:
        blockers.append("v1422_delta_coverage_not_full")
    if v1422.get("hard_numeric_caps_bound") is not False:
        blockers.append("v1422_hard_caps_already_bound")
    if v1422.get("structure_enumeration") is not False:
        blockers.append("v1422_structure_enumeration_not_false")
    if v1422.get("candidate_generation") is not False:
        blockers.append("v1422_candidate_generation_not_false")

    strikes_dist = v1422.get("strikes_per_symbol_expiration_right")
    expiries_dist = v1422.get("expirations_per_symbol")
    contracts_dist = v1422.get("contracts_per_symbol")

    if not isinstance(strikes_dist, dict):
        blockers.append("v1422_strike_distribution_missing")
        strikes_dist = {}
    if not isinstance(expiries_dist, dict):
        blockers.append("v1422_expiry_distribution_missing")
        expiries_dist = {}
    if not isinstance(contracts_dist, dict):
        blockers.append("v1422_contract_distribution_missing")
        contracts_dist = {}

    strike_p25 = finite_number(strikes_dist.get("p25"))
    expiry_p75 = finite_number(expiries_dist.get("p75"))
    contract_max = finite_number(contracts_dist.get("max"))

    if strike_p25 is None:
        blockers.append("v1422_strike_p25_missing")
    if expiry_p75 is None:
        blockers.append("v1422_expiry_p75_missing")
    if contract_max is None:
        blockers.append("v1422_contract_max_missing")

    if blockers:
        raise RuntimeError(
            "v1426 preflight blocked: " + "; ".join(blockers)
        )

    # Prespecified numeric derivation.
    max_strikes_per_right_expiry = int(
        2 * math.floor(strike_p25 / 2.0)
    )

    if max_strikes_per_right_expiry <= 0:
        raise RuntimeError(
            f"derived strike cap invalid: {max_strikes_per_right_expiry}"
        )

    # Accepted v1422 value should derive to 24 exactly.
    if max_strikes_per_right_expiry != 24:
        raise RuntimeError(
            "v1426 prespecified strike-cap derivation changed: "
            f"p25={strike_p25} -> {max_strikes_per_right_expiry}, expected 24"
        )

    if int(expiry_p75) != 10:
        raise RuntimeError(
            "v1426 accepted expiry distribution changed: "
            f"p75={expiry_p75}, expected 10"
        )

    max_leg_references_per_request = (
        MAX_UNIQUE_EXPIRIES_PER_REQUEST
        * RIGHT_COUNT
        * max_strikes_per_right_expiry
    )
    max_leg_references_global = (
        REQUEST_COUNT * max_leg_references_per_request
    )

    # Search coordinate priority is coverage-first, not final economic ranking.
    strike_anchor_coordinates = {
        "mandatory_coordinate_families": [
            "ATM_LOG_MONEYNESS_ZERO",
            "FORECAST_MOVE_UNIT_TARGETS",
            "ABS_DELTA_TARGETS",
        ],
        "forecast_move_unit_targets": [
            -2.0,
            -1.5,
            -1.0,
            -0.5,
            0.0,
            0.5,
            1.0,
            1.5,
            2.0,
        ],
        "absolute_delta_targets": [
            0.10,
            0.20,
            0.25,
            0.30,
            0.40,
            0.50,
        ],
        "directional_fields_may_reorder_priority": [
            "probability_up",
            "expected_return",
        ],
        "tail_fields_may_reorder_priority": [
            "upside_tail",
            "downside_tail",
            "drawdown_before_upside",
        ],
        "directional_fields_may_remove_call_or_put_side": False,
        "historical_expectancy_may_reorder_search": False,
    }

    expiry_policy = {
        "forecast_horizons_days": HORIZONS,
        "per_horizon_anchor_selection": {
            "same_or_earlier": 1,
            "same_or_later": 1,
        },
        "max_expiry_anchors_per_horizon":
            MAX_EXPIRY_ANCHORS_PER_HORIZON,
        "deduplicate_across_horizons": True,
        "max_unique_expiries_per_request":
            MAX_UNIQUE_EXPIRIES_PER_REQUEST,
        "derivation": (
            "2 actual expiry anchors per each of 5 Forecast horizons; "
            "10 also equals accepted v1422 p75 expirations per symbol"
        ),
        "if_same_expiry_fills_both_sides":
            "COUNT_ONCE",
        "tie_break": [
            "smaller_absolute_distance_to_forecast_horizon",
            "smaller_dte",
            "earlier_expiration_date",
        ],
    }

    multi_time_policy = {
        "ordered_expiry_requirement":
            "front_dte < back_dte",
        "forecast_horizon_pair_count":
            math.comb(len(HORIZONS), 2),
        "max_ordered_expiry_pairs_per_request":
            MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST,
        "derivation":
            "one best actual ordered expiry pair per ordered Forecast horizon pair",
        "pair_priority": [
            "minimum_sum_absolute_dte_distance_to_horizon_pair",
            "minimum_front_distance",
            "minimum_back_distance",
            "earlier_front_expiration",
            "earlier_back_expiration",
        ],
        "calendar_diagonal_multi_time_settlement":
            True,
    }

    strike_policy = {
        "max_strikes_per_right_per_expiry":
            max_strikes_per_right_expiry,
        "derivation": (
            "largest even integer <= accepted v1422 p25 "
            "strikes per symbol/expiration/right"
        ),
        "v1422_p25_strikes_per_right_expiry":
            strike_p25,
        "spot_coordinate":
            "LOG_STRIKE_OVER_SPOT",
        "forecast_move_coordinate":
            "LOG_MONEYNESS_DIVIDED_BY_PRODUCER_NATIVE_EXPECTED_ABSOLUTE_MOVE",
        "delta_coordinate":
            "ABS_DELTA",
        "coordinate_priority":
            strike_anchor_coordinates,
        "max_partner_strikes_per_anchor":
            MAX_PARTNER_STRIKES_PER_ANCHOR,
        "partner_selection":
            "NEAREST_VALID_OUTWARD_OR_INWARD_STRIKES_BY_OPERATOR_SEMANTICS",
        "all_pairwise_strike_combinations_authorized":
            False,
    }

    budget_policy = {
        "max_leg_references_per_request":
            max_leg_references_per_request,
        "max_leg_references_global":
            max_leg_references_global,
        "max_candidates_per_operator_per_request":
            MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,
        "max_candidates_per_request":
            MAX_CANDIDATES_PER_REQUEST,
        "max_candidates_global":
            MAX_CANDIDATES_GLOBAL,
        "operator_count_hard_cap":
            None,
        "operator_fairness":
            (
                "all accepted Construction-native operators may compete; "
                "no operator may exceed its per-request cap and the request-global "
                "budget is enforced by deterministic coverage-first scheduling"
            ),
        "budget_exhaustion_behavior":
            "STOP_GENERATION_DO_NOT_MATERIALIZE_OVERFLOW",
        "full_candidate_cartesian_generation_before_truncation":
            False,
    }

    selection_priority = {
        "role":
            "SEARCH_COVERAGE_PRIORITY_ONLY_NOT_ECONOMIC_RANKING",
        "ordered_keys": [
            "coverage_of_distinct_topology_operator",
            "coverage_of_distinct_forecast_horizon_or_horizon_pair",
            "coverage_of_call_and_put_right_when_operator_semantics_allow",
            "expiry_distance_to_forecast_anchor",
            "strike_distance_to_forecast_move_delta_atm_anchor_set",
            "stable_canonical_contract_or_structure_key",
        ],
        "forecast_conditioned":
            True,
        "opportunity_context_may_break_equal_search_priority":
            True,
        "opportunity_context_may_gate_strategy_family":
            False,
        "historical_expectancy_used":
            False,
        "final_live_ranking":
            False,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    policy = {
        "artifact_type":
            "signalforge_prespecified_hard_search_cap_policy",
        "runtime_version":
            VERSION,
        "status":
            "POLICY_LOCKED_ACCEPTED",
        "decision":
            "PRESPECIFIED_FORECAST_CONDITIONED_HARD_SEARCH_CAP_POLICY_LOCKED_ACCEPTED",
        "decision_date":
            "2026-08-27",
        "evidence_basis": {
            "v1422_result": {
                "path": str(v1422_result_path.resolve()),
                "sha256": sha256_file(v1422_result_path),
            },
            "v1422_profile": {
                "path": str(v1422_profile_path.resolve()),
                "sha256": sha256_file(v1422_profile_path),
            },
            "v1422_dimension_contract": {
                "path": str(v1422_dimension_path.resolve()),
                "sha256": sha256_file(v1422_dimension_path),
            },
            "v1425_foundation_closure": {
                "path": str(v1425_path.resolve()),
                "sha256": sha256_file(v1425_path),
            },
        },
        "observed_distribution_anchors": {
            "contracts_per_symbol":
                contracts_dist,
            "expirations_per_symbol":
                expiries_dist,
            "strikes_per_symbol_expiration_right":
                strikes_dist,
            "spot_coverage_fraction":
                v1422.get("spot_coverage_fraction"),
            "delta_coverage_fraction":
                v1422.get("delta_coverage_fraction"),
        },
        "expiry_policy":
            expiry_policy,
        "multi_time_expiry_policy":
            multi_time_policy,
        "strike_policy":
            strike_policy,
        "budget_policy":
            budget_policy,
        "search_priority_policy":
            selection_priority,
        "forecast_semantics": {
            "forecast_role":
                "QUANTITATIVE_AUTHORITY",
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT",
            "expected_absolute_move_semantics":
                "PRODUCER_NATIVE_NONNEGATIVE_EXPECTED_MOVE_MAGNITUDE_NOT_E_ABS_RETURN",
            "physical_forecast_surface":
                "SEPARATE_ADDITIVE_AUTHORITY",
            "descriptor_fields_repurposed_as_physical_surface":
                False,
        },
        "topology_governance": {
            "operator_semantics":
                "CONSTRUCTION_NATIVE_NOT_STRATEGY_FAMILY_ELIGIBILITY",
            "operator_registry_finalized":
                False,
            "operator_count_hard_cap":
                None,
            "per_operator_candidate_cap":
                MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,
            "all_viable_accepted_operators_may_compete":
                True,
            "structure_enumeration":
                False,
        },
        "hard_caps": {
            "max_expiry_anchors_per_horizon":
                MAX_EXPIRY_ANCHORS_PER_HORIZON,
            "max_unique_expiries_per_request":
                MAX_UNIQUE_EXPIRIES_PER_REQUEST,
            "max_ordered_expiry_pairs_per_request":
                MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST,
            "max_strikes_per_right_per_expiry":
                max_strikes_per_right_expiry,
            "max_partner_strikes_per_anchor":
                MAX_PARTNER_STRIKES_PER_ANCHOR,
            "max_leg_references_per_request":
                max_leg_references_per_request,
            "max_candidates_per_operator_per_request":
                MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,
            "max_candidates_per_request":
                MAX_CANDIDATES_PER_REQUEST,
            "max_candidates_global":
                MAX_CANDIDATES_GLOBAL,
        },
        "anti_explosion_guards": {
            "lazy_or_streaming_generation_required":
                True,
            "all_strike_pairs_forbidden":
                True,
            "all_expiry_pairs_forbidden":
                True,
            "full_cartesian_materialization_forbidden":
                True,
            "generate_then_truncate_forbidden":
                True,
            "stop_when_budget_exhausted":
                True,
        },
        "authority_exclusions": {
            "strategy_family_eligibility_authority":
                False,
            "strategy_family_selection_authority":
                False,
            "old_stage04_symbol_restriction_authorized":
                False,
            "old_104940_contract_population_authorized":
                False,
            "old_stage05_cartesian_workflow_authorized":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "historical_expectancy_positive_negative_filter":
                False,
        },
        "execution_state": {
            "hard_numeric_search_caps_bound":
                True,
            "cap_policy_documented_in_workflow_current":
                False,
            "topology_operator_registry_bound":
                False,
            "structure_enumeration_authorized":
                False,
            "candidate_generation_authorized":
                False,
            "forecast_conditioned_candidate_valuation_started":
                False,
            "execution_fill_advance_authorized":
                False,
        },
        "workflow_mutation":
            False,
        "next_gate":
            "DOCUMENT_CONSTRUCTION_SEARCH_HARD_CAP_POLICY_COMPLETE_ACCEPTED",
    }

    policy_path = (
        out_dir
        / "prespecified_forecast_conditioned_hard_search_cap_policy_v1426.json"
    )
    write_json(policy_path, policy)

    # Independent policy validation.
    validation_blockers = []

    if policy["hard_caps"]["max_unique_expiries_per_request"] != 10:
        validation_blockers.append("expiry_cap_not_10")
    if policy["hard_caps"]["max_ordered_expiry_pairs_per_request"] != 10:
        validation_blockers.append("expiry_pair_cap_not_10")
    if policy["hard_caps"]["max_strikes_per_right_per_expiry"] != 24:
        validation_blockers.append("strike_cap_not_24")
    if policy["hard_caps"]["max_partner_strikes_per_anchor"] != 4:
        validation_blockers.append("partner_strike_cap_not_4")
    if policy["hard_caps"]["max_leg_references_per_request"] != 480:
        validation_blockers.append("leg_reference_cap_not_480")
    if policy["hard_caps"]["max_candidates_per_operator_per_request"] != 64:
        validation_blockers.append("operator_candidate_cap_not_64")
    if policy["hard_caps"]["max_candidates_per_request"] != 512:
        validation_blockers.append("request_candidate_cap_not_512")
    if policy["hard_caps"]["max_candidates_global"] != 98816:
        validation_blockers.append("global_candidate_cap_not_98816")
    if policy["topology_governance"]["operator_registry_finalized"] is not False:
        validation_blockers.append("operator_registry_unexpectedly_finalized")
    if policy["execution_state"]["structure_enumeration_authorized"] is not False:
        validation_blockers.append("structure_enumeration_unexpectedly_authorized")
    if policy["execution_state"]["candidate_generation_authorized"] is not False:
        validation_blockers.append("candidate_generation_unexpectedly_authorized")
    if policy["workflow_mutation"] is not False:
        validation_blockers.append("workflow_mutation_not_false")

    ready = not validation_blockers

    result = {
        "artifact_type":
            "signalforge_prespecified_hard_search_cap_policy_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "PRESPECIFIED_FORECAST_CONDITIONED_HARD_SEARCH_CAP_POLICY_LOCKED_ACCEPTED"
            if ready
            else "PRESPECIFIED_HARD_SEARCH_CAP_POLICY_BLOCKED"
        ),
        "v1422_expirations_per_symbol_p75":
            expiry_p75,
        "v1422_strikes_per_expiration_right_p25":
            strike_p25,
        "max_expiry_anchors_per_horizon":
            MAX_EXPIRY_ANCHORS_PER_HORIZON,
        "max_unique_expiries_per_request":
            MAX_UNIQUE_EXPIRIES_PER_REQUEST,
        "max_ordered_expiry_pairs_per_request":
            MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST,
        "max_strikes_per_right_per_expiry":
            max_strikes_per_right_expiry,
        "max_partner_strikes_per_anchor":
            MAX_PARTNER_STRIKES_PER_ANCHOR,
        "max_leg_references_per_request":
            max_leg_references_per_request,
        "max_leg_references_global":
            max_leg_references_global,
        "max_candidates_per_operator_per_request":
            MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,
        "max_candidates_per_request":
            MAX_CANDIDATES_PER_REQUEST,
        "max_candidates_global":
            MAX_CANDIDATES_GLOBAL,
        "operator_count_hard_cap":
            None,
        "operator_registry_finalized":
            False,
        "search_priority_is_final_live_ranking":
            False,
        "historical_expectancy_used_for_search_priority":
            False,
        "hard_numeric_search_caps_bound":
            ready,
        "cap_policy_documented_in_workflow_current":
            False,
        "structure_enumeration":
            False,
        "candidate_generation":
            False,
        "full_cartesian_structure_materialization":
            False,
        "workflow_mutation":
            False,
        "policy":
            str(policy_path),
        "policy_sha256":
            sha256_file(policy_path),
        "blocker_count":
            len(validation_blockers),
        "blockers":
            validation_blockers,
        "next_gate": (
            "DOCUMENT_CONSTRUCTION_SEARCH_HARD_CAP_POLICY_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1426_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "prespecified_hard_search_cap_policy_result_v1426.json"
    )
    write_json(result_path, result)

    print(
        "--- Prespecified Forecast-conditioned hard search-cap policy "
        "v1.0.426 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"v1422_expirations_per_symbol_p75: "
        f"{expiry_p75}"
    )
    print(
        f"v1422_strikes_per_expiration_right_p25:"
        f"{strike_p25}"
    )
    print(
        f"max_expiry_anchors_per_horizon:   "
        f"{MAX_EXPIRY_ANCHORS_PER_HORIZON}"
    )
    print(
        f"max_unique_expiries_per_request:  "
        f"{MAX_UNIQUE_EXPIRIES_PER_REQUEST}"
    )
    print(
        f"max_ordered_expiry_pairs_per_request:"
        f"{MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST}"
    )
    print(
        f"max_strikes_per_right_per_expiry: "
        f"{max_strikes_per_right_expiry}"
    )
    print(
        f"max_partner_strikes_per_anchor:   "
        f"{MAX_PARTNER_STRIKES_PER_ANCHOR}"
    )
    print(
        f"max_leg_references_per_request:   "
        f"{max_leg_references_per_request}"
    )
    print(
        f"max_leg_references_global:        "
        f"{max_leg_references_global}"
    )
    print(
        f"max_candidates_per_operator_per_request:"
        f"{MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST}"
    )
    print(
        f"max_candidates_per_request:       "
        f"{MAX_CANDIDATES_PER_REQUEST}"
    )
    print(
        f"max_candidates_global:            "
        f"{MAX_CANDIDATES_GLOBAL}"
    )
    print("operator_count_hard_cap:          None")
    print("operator_registry_finalized:      False")
    print("search_priority_is_final_live_ranking:False")
    print("historical_expectancy_used_for_search_priority:False")
    print(
        f"hard_numeric_search_caps_bound:   "
        f"{ready}"
    )
    print("cap_policy_documented_in_workflow_current:False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("full_cartesian_structure_materialization:False")
    print("workflow_mutation:                False")
    print(
        f"blocker_count:                     "
        f"{len(validation_blockers)}"
    )

    print()
    print("--- cap derivations ---")
    print(
        "expiry cap: 2 anchors/horizon x 5 horizons = 10; "
        f"v1422 expiry p75={expiry_p75}"
    )
    print(
        "ordered expiry-pair cap: C(5 forecast horizons,2) = 10"
    )
    print(
        "strike cap: largest even integer <= v1422 p25 "
        f"({strike_p25}) = {max_strikes_per_right_expiry}"
    )
    print(
        "leg-reference cap/request: "
        f"10 expiries x 2 rights x {max_strikes_per_right_expiry} strikes "
        f"= {max_leg_references_per_request}"
    )
    print(
        "candidate global cap: "
        f"{REQUEST_COUNT} requests x {MAX_CANDIDATES_PER_REQUEST} "
        f"= {MAX_CANDIDATES_GLOBAL}"
    )

    print()
    print("--- generation governance ---")
    print("lazy_or_streaming_generation_required:True")
    print("all_strike_pairs_forbidden:       True")
    print("all_expiry_pairs_forbidden:       True")
    print("generate_then_truncate_forbidden: True")
    print("stop_when_budget_exhausted:       True")
    print("call_and_put_both_searchable:     True")
    print("Strategy Family Eligibility:      NO AUTHORITY")
    print("historical expectancy live filter:NO AUTHORITY")

    for blocker in validation_blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"policy:                            {policy_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
