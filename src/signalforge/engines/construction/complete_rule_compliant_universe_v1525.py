from __future__ import annotations

"""Complete rule-compliant Construction universe builder v1.5.25.

Adds the six payoff-grammar generators missing from v1.5.22:
- call diagonal
- put diagonal
- long call butterfly
- long put butterfly
- iron condor
- iron butterfly

All generators are purely mechanical.  They do not inspect regime, Opportunity
direction, historical expectancy, execution quality, or portfolio ranking.
"""

from collections import defaultdict
from dataclasses import replace
from hashlib import sha256
from itertools import combinations
from math import isclose
from typing import Any, Iterable, Mapping, Sequence

from .contracts_v1522 import (
    ConstructionLeg,
    ConstructionPolicy,
    ConstructionUniverse,
    OptionContract,
    RuleCompliantStructure,
    StructureFamilyDefinition,
)
from .family_registry_v1525 import family_registry
from .rule_compliant_universe_v1522 import (
    ConstructionInputError,
    RuleCompliantUniverseBuilder as V1522UniverseBuilder,
)


ENGINE_ID = "signalforge_complete_rule_compliant_construction_universe_v1525"
ENGINE_VERSION = "1.5.25"

V1522_GENERATOR_IDS = {
    "single_long_call",
    "single_long_put",
    "single_short_call",
    "single_short_put",
    "call_vertical_long_low_short_high",
    "call_vertical_short_low_long_high",
    "put_vertical_short_low_long_high",
    "put_vertical_long_low_short_high",
    "same_expiry_same_strike_long_call_put",
    "same_expiry_same_strike_short_call_put",
    "same_expiry_long_put_low_long_call_high",
    "same_expiry_short_put_low_short_call_high",
    "same_strike_short_near_long_far_call",
    "same_strike_short_near_long_far_put",
}

V1525_GENERATOR_IDS = {
    "different_strike_short_near_long_far_call",
    "different_strike_short_near_long_far_put",
    "same_expiry_call_butterfly_1_2_1",
    "same_expiry_put_butterfly_1_2_1",
    "same_expiry_put_credit_plus_call_credit",
    "same_expiry_short_straddle_long_wings",
}

ALL_IMPLEMENTED_GENERATOR_IDS = V1522_GENERATOR_IDS | V1525_GENERATOR_IDS


def _leg(contract: OptionContract, side: str, quantity: int = 1) -> ConstructionLeg:
    return ConstructionLeg(
        contract_id=contract.contract_id,
        option_type=contract.option_type,
        side=side,
        quantity=quantity,
        expiration=contract.expiration,
        strike=contract.strike,
    )


def _candidate_id(
    symbol: str,
    family_id: str,
    legs: Sequence[ConstructionLeg],
) -> str:
    payload = "|".join(
        [
            symbol,
            family_id,
            *[
                f"{leg.side}:{leg.quantity}:{leg.contract_id}"
                for leg in legs
            ],
        ]
    )
    return sha256(payload.encode("utf-8")).hexdigest()[:24]


def _opportunity_snapshot(opportunity: Any) -> Mapping[str, Any]:
    names = (
        "score",
        "directionality",
        "magnitude",
        "convexity_preference",
        "volatility_edge",
        "timing_urgency",
        "tail_asymmetry",
    )
    result = {name: getattr(opportunity, name, None) for name in names}
    features = getattr(opportunity, "features", None)
    if isinstance(features, Mapping):
        result["features"] = dict(features)
    provenance = getattr(opportunity, "provenance", None)
    if isinstance(provenance, Mapping):
        result["provenance"] = dict(provenance)
    return result


def _structure(
    *,
    as_of,
    symbol: str,
    family: StructureFamilyDefinition,
    legs: Sequence[ConstructionLeg],
    opportunity: Any,
    evidence: Mapping[str, Any],
) -> RuleCompliantStructure:
    return RuleCompliantStructure(
        candidate_id=_candidate_id(symbol, family.family_id, legs),
        as_of=as_of,
        symbol=symbol,
        family_id=family.family_id,
        legs=tuple(legs),
        family_characteristics=family.characteristics,
        opportunity_snapshot=_opportunity_snapshot(opportunity),
        construction_evidence=dict(evidence),
        provenance={
            "engine_id": ENGINE_ID,
            "engine_version": ENGINE_VERSION,
            "strategy_family_eligibility_used": False,
            "historical_expectancy_filter_used": False,
            "positive_negative_expectancy_gate_used": False,
            "opportunity_gate_used": False,
            "execution_filter_used": False,
            "portfolio_filter_used": False,
        },
    )


def _group_contracts(contracts: Sequence[OptionContract]):
    by_expiry_type = defaultdict(list)
    by_expiry_strike = defaultdict(dict)
    by_type = defaultdict(list)
    for c in contracts:
        by_expiry_type[(c.expiration, c.option_type)].append(c)
        by_expiry_strike[(c.expiration, c.strike)][c.option_type] = c
        by_type[c.option_type].append(c)
    for vals in by_expiry_type.values():
        vals.sort(key=lambda c: c.strike)
    for vals in by_type.values():
        vals.sort(key=lambda c: (c.expiration, c.strike))
    return by_expiry_type, by_expiry_strike, by_type


def _equal_wings(low: float, mid: float, high: float) -> bool:
    left = mid - low
    right = high - mid
    if left <= 0 or right <= 0:
        return False
    return isclose(left, right, rel_tol=1e-9, abs_tol=1e-8)


def _generate_v1525(
    family: StructureFamilyDefinition,
    contracts: Sequence[OptionContract],
    *,
    as_of,
    symbol: str,
    opportunity: Any,
) -> Iterable[RuleCompliantStructure]:
    by_expiry_type, by_expiry_strike, by_type = _group_contracts(contracts)
    gid = family.generator_id

    if gid in {
        "different_strike_short_near_long_far_call",
        "different_strike_short_near_long_far_put",
    }:
        option_type = "call" if gid.endswith("_call") else "put"
        vals = by_type[option_type]
        for near in vals:
            for far in vals:
                if near.expiration >= far.expiration:
                    continue
                if near.strike == far.strike:
                    continue
                yield _structure(
                    as_of=as_of,
                    symbol=symbol,
                    family=family,
                    legs=[_leg(near, "short"), _leg(far, "long")],
                    opportunity=opportunity,
                    evidence={
                        "mechanical_rule": "different_strike_near_far_diagonal",
                        "near_expiration": near.expiration,
                        "far_expiration": far.expiration,
                        "near_strike": near.strike,
                        "far_strike": far.strike,
                    },
                )
        return

    if gid in {
        "same_expiry_call_butterfly_1_2_1",
        "same_expiry_put_butterfly_1_2_1",
    }:
        option_type = "call" if "_call_" in gid else "put"
        for (expiry, typ), vals in by_expiry_type.items():
            if typ != option_type:
                continue
            for low, mid, high in combinations(vals, 3):
                if not _equal_wings(low.strike, mid.strike, high.strike):
                    continue
                yield _structure(
                    as_of=as_of,
                    symbol=symbol,
                    family=family,
                    legs=[
                        _leg(low, "long", 1),
                        _leg(mid, "short", 2),
                        _leg(high, "long", 1),
                    ],
                    opportunity=opportunity,
                    evidence={
                        "mechanical_rule": "same_expiry_equal_width_butterfly_1_2_1",
                        "expiration": expiry,
                        "low_strike": low.strike,
                        "center_strike": mid.strike,
                        "high_strike": high.strike,
                    },
                )
        return

    if gid == "same_expiry_put_credit_plus_call_credit":
        expiries = sorted({c.expiration for c in contracts})
        for expiry in expiries:
            puts = by_expiry_type.get((expiry, "put"), ())
            calls = by_expiry_type.get((expiry, "call"), ())
            # long put wing < short put < short call < long call wing
            for long_put, short_put in combinations(puts, 2):
                for short_call, long_call in combinations(calls, 2):
                    if not (
                        long_put.strike
                        < short_put.strike
                        < short_call.strike
                        < long_call.strike
                    ):
                        continue
                    yield _structure(
                        as_of=as_of,
                        symbol=symbol,
                        family=family,
                        legs=[
                            _leg(long_put, "long"),
                            _leg(short_put, "short"),
                            _leg(short_call, "short"),
                            _leg(long_call, "long"),
                        ],
                        opportunity=opportunity,
                        evidence={
                            "mechanical_rule": "same_expiry_ordered_iron_condor",
                            "expiration": expiry,
                            "strikes": [
                                long_put.strike,
                                short_put.strike,
                                short_call.strike,
                                long_call.strike,
                            ],
                        },
                    )
        return

    if gid == "same_expiry_short_straddle_long_wings":
        expiries = sorted({c.expiration for c in contracts})
        for expiry in expiries:
            puts = by_expiry_type.get((expiry, "put"), ())
            calls = by_expiry_type.get((expiry, "call"), ())
            put_by_strike = {c.strike: c for c in puts}
            call_by_strike = {c.strike: c for c in calls}
            centers = sorted(set(put_by_strike) & set(call_by_strike))
            for center in centers:
                center_put = put_by_strike[center]
                center_call = call_by_strike[center]
                for put_wing in puts:
                    if put_wing.strike >= center:
                        continue
                    for call_wing in calls:
                        if call_wing.strike <= center:
                            continue
                        yield _structure(
                            as_of=as_of,
                            symbol=symbol,
                            family=family,
                            legs=[
                                _leg(put_wing, "long"),
                                _leg(center_put, "short"),
                                _leg(center_call, "short"),
                                _leg(call_wing, "long"),
                            ],
                            opportunity=opportunity,
                            evidence={
                                "mechanical_rule": "same_expiry_iron_butterfly",
                                "expiration": expiry,
                                "put_wing_strike": put_wing.strike,
                                "center_strike": center,
                                "call_wing_strike": call_wing.strike,
                            },
                        )
        return

    return


class CompleteRuleCompliantUniverseBuilder:
    """v1.5.25 complete 20-family mechanically valid universe builder."""

    def __init__(
        self,
        registry: Mapping[str, StructureFamilyDefinition] | None = None,
    ):
        self._registry = dict(registry or family_registry())

        unknown_generators = sorted(
            {
                family.generator_id
                for family in self._registry.values()
                if family.generator_id not in ALL_IMPLEMENTED_GENERATOR_IDS
            }
        )
        if unknown_generators:
            raise ConstructionInputError(
                f"Registry contains unimplemented generators: {unknown_generators}"
            )

    @property
    def registered_family_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._registry))

    def build(
        self,
        *,
        as_of,
        symbol: str,
        contracts: Sequence[OptionContract],
        opportunity: Any,
        policy: ConstructionPolicy,
    ) -> ConstructionUniverse:
        normalized_symbol = str(symbol).strip().upper()
        if not normalized_symbol:
            raise ConstructionInputError("symbol is required")

        valid_contracts = []
        seen_ids = set()
        for c in contracts:
            if c.symbol.upper() != normalized_symbol:
                continue
            if c.option_type not in {"call", "put"}:
                raise ConstructionInputError(
                    f"unsupported option_type={c.option_type!r}"
                )
            if policy.require_positive_strike and c.strike <= 0:
                continue
            if policy.require_unique_contracts:
                if c.contract_id in seen_ids:
                    raise ConstructionInputError(
                        f"duplicate contract_id={c.contract_id}"
                    )
                seen_ids.add(c.contract_id)
            valid_contracts.append(c)

        allowed = (
            set(self._registry)
            if policy.allowed_family_ids is None
            else set(policy.allowed_family_ids)
        )
        unknown = sorted(allowed - set(self._registry))
        if unknown:
            raise ConstructionInputError(
                f"unknown allowed family ids: {unknown}"
            )

        searched = []
        excluded = []
        exclusion_reasons = {}
        candidates = []

        # Let the proven v1.5.22 builder own its original 14 grammars.
        v1522_allowed = {
            family_id for family_id in allowed
            if self._registry[family_id].generator_id in V1522_GENERATOR_IDS
        }
        if v1522_allowed:
            base_registry = {
                family_id: self._registry[family_id]
                for family_id in v1522_allowed
            }
            base_policy = replace(
                policy,
                allowed_family_ids=frozenset(v1522_allowed),
            )
            base = V1522UniverseBuilder(registry=base_registry).build(
                as_of=as_of,
                symbol=normalized_symbol,
                contracts=valid_contracts,
                opportunity=opportunity,
                policy=base_policy,
            )
            searched.extend(base.searched_family_ids)
            excluded.extend(base.excluded_family_ids)
            exclusion_reasons.update(base.exclusion_reasons)
            candidates.extend(base.candidates)

        # Add only the six new grammars here.
        v1525_allowed = sorted(allowed - v1522_allowed)
        for family_id in v1525_allowed:
            family = self._registry[family_id]

            if family.characteristics.leg_count > policy.max_legs:
                excluded.append(family_id)
                exclusion_reasons[family_id] = "policy_max_legs"
                continue

            if (
                family.characteristics.max_loss_profile == "unbounded"
                and not policy.allow_unbounded_risk
            ):
                excluded.append(family_id)
                exclusion_reasons[family_id] = "policy_unbounded_risk_disabled"
                continue

            searched.append(family_id)
            candidates.extend(
                _generate_v1525(
                    family,
                    valid_contracts,
                    as_of=as_of,
                    symbol=normalized_symbol,
                    opportunity=opportunity,
                )
            )

        ids = [c.candidate_id for c in candidates]
        if len(ids) != len(set(ids)):
            raise ConstructionInputError("duplicate constructed candidate ids")

        return ConstructionUniverse(
            as_of=as_of,
            symbol=normalized_symbol,
            candidates=tuple(candidates),
            registered_family_ids=self.registered_family_ids,
            searched_family_ids=tuple(sorted(searched)),
            excluded_family_ids=tuple(sorted(excluded)),
            exclusion_reasons=exclusion_reasons,
            provenance={
                "engine_id": ENGINE_ID,
                "engine_version": ENGINE_VERSION,
                "legacy_strategy_family_eligibility_used": False,
                "historical_expectancy_filter_used": False,
                "positive_negative_expectancy_gate_used": False,
                "opportunity_gate_used": False,
                "execution_filter_used": False,
                "portfolio_filter_used": False,
                "all_registered_generators_implemented": True,
            },
        )
