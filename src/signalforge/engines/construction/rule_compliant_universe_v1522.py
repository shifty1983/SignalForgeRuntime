from __future__ import annotations

"""Rule-compliant Construction universe foundation.

Important:
- no legacy strategy-family eligibility input;
- no regime-to-strategy map;
- no historical expectancy filter;
- no positive/negative EV gate;
- no opportunity-fit gate;
- no execution/liquidity score;
- no portfolio ranking.

The engine enumerates mechanically valid structures inside all registered
families permitted by an explicit ConstructionPolicy.
"""

from collections import defaultdict
from datetime import datetime
from hashlib import sha256
from itertools import combinations
from typing import Any, Iterable, Mapping, Sequence

from .contracts_v1522 import (
    ConstructionLeg,
    ConstructionPolicy,
    ConstructionUniverse,
    OptionContract,
    RuleCompliantStructure,
    StructureFamilyDefinition,
)
from .family_registry_v1522 import family_registry


ENGINE_ID = "signalforge_rule_compliant_construction_universe_v1522"
ENGINE_VERSION = "1.5.22"


class ConstructionInputError(ValueError):
    pass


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


def _leg(contract: OptionContract, side: str, quantity: int = 1) -> ConstructionLeg:
    return ConstructionLeg(
        contract_id=contract.contract_id,
        option_type=contract.option_type,
        side=side,
        quantity=quantity,
        expiration=contract.expiration,
        strike=contract.strike,
    )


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
    as_of: datetime,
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
            "opportunity_gate_used": False,
        },
    )


def _same_expiry(groups: Mapping[tuple[str, str], Sequence[OptionContract]], symbol: str, expiry: str, option_type: str):
    return groups.get((expiry, option_type), ())


def _generate(
    family: StructureFamilyDefinition,
    contracts: Sequence[OptionContract],
    *,
    as_of: datetime,
    symbol: str,
    opportunity: Any,
) -> Iterable[RuleCompliantStructure]:
    by_expiry_type: dict[tuple[str, str], list[OptionContract]] = defaultdict(list)
    by_expiry_strike: dict[tuple[str, float], dict[str, OptionContract]] = defaultdict(dict)
    by_type_strike: dict[tuple[str, float], list[OptionContract]] = defaultdict(list)

    for c in contracts:
        by_expiry_type[(c.expiration, c.option_type)].append(c)
        by_expiry_strike[(c.expiration, c.strike)][c.option_type] = c
        by_type_strike[(c.option_type, c.strike)].append(c)

    for vals in by_expiry_type.values():
        vals.sort(key=lambda c: c.strike)
    for vals in by_type_strike.values():
        vals.sort(key=lambda c: c.expiration)

    gid = family.generator_id

    if gid == "single_long_call":
        for c in contracts:
            if c.option_type == "call":
                yield _structure(as_of=as_of, symbol=symbol, family=family,
                                 legs=[_leg(c, "long")], opportunity=opportunity,
                                 evidence={"mechanical_rule": "single_call"})
        return

    if gid == "single_long_put":
        for c in contracts:
            if c.option_type == "put":
                yield _structure(as_of=as_of, symbol=symbol, family=family,
                                 legs=[_leg(c, "long")], opportunity=opportunity,
                                 evidence={"mechanical_rule": "single_put"})
        return

    if gid == "single_short_call":
        for c in contracts:
            if c.option_type == "call":
                yield _structure(as_of=as_of, symbol=symbol, family=family,
                                 legs=[_leg(c, "short")], opportunity=opportunity,
                                 evidence={"mechanical_rule": "single_call"})
        return

    if gid == "single_short_put":
        for c in contracts:
            if c.option_type == "put":
                yield _structure(as_of=as_of, symbol=symbol, family=family,
                                 legs=[_leg(c, "short")], opportunity=opportunity,
                                 evidence={"mechanical_rule": "single_put"})
        return

    if gid in {
        "call_vertical_long_low_short_high",
        "call_vertical_short_low_long_high",
        "put_vertical_short_low_long_high",
        "put_vertical_long_low_short_high",
    }:
        option_type = "call" if gid.startswith("call_") else "put"
        for (expiry, typ), vals in by_expiry_type.items():
            if typ != option_type:
                continue
            for low, high in combinations(vals, 2):
                if gid == "call_vertical_long_low_short_high":
                    legs = [_leg(low, "long"), _leg(high, "short")]
                elif gid == "call_vertical_short_low_long_high":
                    legs = [_leg(low, "short"), _leg(high, "long")]
                elif gid == "put_vertical_short_low_long_high":
                    legs = [_leg(low, "short"), _leg(high, "long")]
                else:
                    legs = [_leg(low, "long"), _leg(high, "short")]
                yield _structure(
                    as_of=as_of, symbol=symbol, family=family, legs=legs,
                    opportunity=opportunity,
                    evidence={
                        "mechanical_rule": "same_expiry_vertical",
                        "expiration": expiry,
                        "low_strike": low.strike,
                        "high_strike": high.strike,
                    },
                )
        return

    if gid in {
        "same_expiry_same_strike_long_call_put",
        "same_expiry_same_strike_short_call_put",
    }:
        side = "long" if "long_" in gid else "short"
        for (expiry, strike), pair in by_expiry_strike.items():
            if "call" in pair and "put" in pair:
                yield _structure(
                    as_of=as_of, symbol=symbol, family=family,
                    legs=[_leg(pair["call"], side), _leg(pair["put"], side)],
                    opportunity=opportunity,
                    evidence={
                        "mechanical_rule": "same_expiry_same_strike_call_put",
                        "expiration": expiry,
                        "strike": strike,
                    },
                )
        return

    if gid in {
        "same_expiry_long_put_low_long_call_high",
        "same_expiry_short_put_low_short_call_high",
    }:
        side = "long" if "long_" in gid else "short"
        expiries = sorted({c.expiration for c in contracts})
        for expiry in expiries:
            puts = list(_same_expiry(by_expiry_type, symbol, expiry, "put"))
            calls = list(_same_expiry(by_expiry_type, symbol, expiry, "call"))
            for p in puts:
                for c in calls:
                    if p.strike < c.strike:
                        yield _structure(
                            as_of=as_of, symbol=symbol, family=family,
                            legs=[_leg(p, side), _leg(c, side)],
                            opportunity=opportunity,
                            evidence={
                                "mechanical_rule": "same_expiry_put_below_call",
                                "expiration": expiry,
                            },
                        )
        return

    if gid in {
        "same_strike_short_near_long_far_call",
        "same_strike_short_near_long_far_put",
    }:
        typ = "call" if gid.endswith("_call") else "put"
        for (option_type, strike), vals in by_type_strike.items():
            if option_type != typ:
                continue
            for near, far in combinations(vals, 2):
                yield _structure(
                    as_of=as_of, symbol=symbol, family=family,
                    legs=[_leg(near, "short"), _leg(far, "long")],
                    opportunity=opportunity,
                    evidence={
                        "mechanical_rule": "same_strike_near_far_calendar",
                        "strike": strike,
                        "near_expiration": near.expiration,
                        "far_expiration": far.expiration,
                    },
                )
        return

    # Higher-order families are registered semantically now but intentionally
    # require dedicated bounded generators before they become enumerable.
    # The family remains in the registry and is reported as not-yet-generated.
    return


class RuleCompliantUniverseBuilder:
    def __init__(
        self,
        registry: Mapping[str, StructureFamilyDefinition] | None = None,
    ):
        self._registry = dict(registry or family_registry())

    @property
    def registered_family_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._registry))

    def build(
        self,
        *,
        as_of: datetime,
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

        for family_id in sorted(allowed):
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
            generated = list(
                _generate(
                    family,
                    valid_contracts,
                    as_of=as_of,
                    symbol=normalized_symbol,
                    opportunity=opportunity,
                )
            )
            candidates.extend(generated)

        # Candidate identity must be deterministic and unique.
        ids = [c.candidate_id for c in candidates]
        if len(ids) != len(set(ids)):
            raise ConstructionInputError("duplicate constructed candidate ids")

        return ConstructionUniverse(
            as_of=as_of,
            symbol=normalized_symbol,
            candidates=tuple(candidates),
            registered_family_ids=self.registered_family_ids,
            searched_family_ids=tuple(searched),
            excluded_family_ids=tuple(excluded),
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
            },
        )
