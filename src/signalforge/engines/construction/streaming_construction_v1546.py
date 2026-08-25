from __future__ import annotations

"""Streaming Construction runtime v1.5.46.

This module is additive.  It does not replace or alter the frozen v1.5.25
materializing builder.  It exposes the same proven family generators lazily
and adds an exact, original-order iron-condor shard planner.

Trading semantics are unchanged:
- no strategy-family eligibility
- no historical expectancy filtering
- no Opportunity gating
- no Execution filtering
- no Portfolio filtering
"""

from dataclasses import replace
from itertools import combinations
from bisect import bisect_right
from typing import Any, Iterable, Mapping, Sequence

from .contracts_v1522 import (
    ConstructionPolicy,
    OptionContract,
    RuleCompliantStructure,
    StructureFamilyDefinition,
)
from .family_registry_v1525 import family_registry
from .rule_compliant_universe_v1522 import (
    ConstructionInputError,
    _generate as _generate_v1522,
)
from .complete_rule_compliant_universe_v1525 import (
    V1522_GENERATOR_IDS,
    _generate_v1525,
    _group_contracts,
    _structure,
    _leg,
)

ENGINE_ID = "signalforge_streaming_rule_compliant_construction_v1546"
ENGINE_VERSION = "1.5.46"
IRON_CONDOR_FAMILY_ID = "iron_condor"


class StreamingRuleCompliantConstructionEngine:
    """Lazy facade over the frozen v1.5.22/v1.5.25 family grammars."""

    def __init__(
        self,
        registry: Mapping[str, StructureFamilyDefinition] | None = None,
    ):
        self._registry = dict(registry or family_registry())

    @property
    def registered_family_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._registry))

    def _validated(
        self,
        *,
        symbol: str,
        contracts: Sequence[OptionContract],
        policy: ConstructionPolicy,
    ):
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

        return normalized_symbol, tuple(valid_contracts), allowed

    def _family_allowed(
        self,
        family: StructureFamilyDefinition,
        policy: ConstructionPolicy,
    ) -> bool:
        if family.characteristics.leg_count > policy.max_legs:
            return False
        if (
            family.characteristics.max_loss_profile == "unbounded"
            and not policy.allow_unbounded_risk
        ):
            return False
        return True

    def family_execution_order(
        self,
        *,
        allowed_family_ids: Sequence[str] | None = None,
    ) -> tuple[str, ...]:
        allowed = (
            set(self._registry)
            if allowed_family_ids is None
            else set(allowed_family_ids)
        )
        v1522 = sorted(
            family_id
            for family_id in allowed
            if self._registry[family_id].generator_id in V1522_GENERATOR_IDS
        )
        v1525 = sorted(allowed - set(v1522))
        return tuple(v1522 + v1525)

    def iter_family_candidates(
        self,
        *,
        as_of,
        symbol: str,
        contracts: Sequence[OptionContract],
        opportunity: Any,
        policy: ConstructionPolicy,
        family_id: str,
    ) -> Iterable[RuleCompliantStructure]:
        normalized_symbol, valid_contracts, allowed = self._validated(
            symbol=symbol,
            contracts=contracts,
            policy=policy,
        )
        if family_id not in self._registry:
            raise ConstructionInputError(f"unknown family_id={family_id}")
        if family_id not in allowed:
            return

        family = self._registry[family_id]
        if not self._family_allowed(family, policy):
            return

        if family.generator_id in V1522_GENERATOR_IDS:
            yield from _generate_v1522(
                family,
                valid_contracts,
                as_of=as_of,
                symbol=normalized_symbol,
                opportunity=opportunity,
            )
        else:
            yield from _generate_v1525(
                family,
                valid_contracts,
                as_of=as_of,
                symbol=normalized_symbol,
                opportunity=opportunity,
            )

    def iter_candidates(
        self,
        *,
        as_of,
        symbol: str,
        contracts: Sequence[OptionContract],
        opportunity: Any,
        policy: ConstructionPolicy,
    ) -> Iterable[RuleCompliantStructure]:
        _, _, allowed = self._validated(
            symbol=symbol,
            contracts=contracts,
            policy=policy,
        )
        for family_id in self.family_execution_order(
            allowed_family_ids=tuple(allowed)
        ):
            yield from self.iter_family_candidates(
                as_of=as_of,
                symbol=symbol,
                contracts=contracts,
                opportunity=opportunity,
                policy=policy,
                family_id=family_id,
            )

    def iron_condor_shard_plan(
        self,
        *,
        symbol: str,
        contracts: Sequence[OptionContract],
        policy: ConstructionPolicy,
        target_candidates: int = 300_000,
    ) -> tuple[dict, ...]:
        """Return exact contiguous shards in frozen v1.5.25 generator order.

        Each anchor is one (expiration, long-put index, short-put index) outer
        loop block.  The block candidate count is C(valid calls above the short
        put, 2).  Consecutive anchors are grouped until approximately target.
        """
        if target_candidates <= 0:
            raise ConstructionInputError("target_candidates must be positive")

        normalized_symbol, valid_contracts, allowed = self._validated(
            symbol=symbol,
            contracts=contracts,
            policy=policy,
        )
        if IRON_CONDOR_FAMILY_ID not in allowed:
            return ()

        family = self._registry[IRON_CONDOR_FAMILY_ID]
        if not self._family_allowed(family, policy):
            return ()

        by_expiry_type, _, _ = _group_contracts(valid_contracts)
        expiries = sorted({c.expiration for c in valid_contracts})

        anchors = []
        ordinal = 0
        for expiry in expiries:
            puts = tuple(by_expiry_type.get((expiry, "put"), ()))
            calls = tuple(by_expiry_type.get((expiry, "call"), ()))
            call_strikes = [c.strike for c in calls]
            for i in range(len(puts) - 1):
                for j in range(i + 1, len(puts)):
                    short_put = puts[j]
                    first = bisect_right(call_strikes, short_put.strike)
                    n_calls = len(calls) - first
                    candidate_count = (n_calls * (n_calls - 1)) // 2
                    if candidate_count <= 0:
                        continue
                    anchors.append(
                        {
                            "ordinal": ordinal,
                            "expiration": str(expiry)[:10],
                            "long_put_index": i,
                            "short_put_index": j,
                            "first_valid_call_index": first,
                            "candidate_count": candidate_count,
                        }
                    )
                    ordinal += 1

        shards = []
        current = []
        count = 0
        shard_index = 0
        for anchor in anchors:
            n = int(anchor["candidate_count"])
            if current and count + n > target_candidates:
                shards.append(
                    {
                        "shard_index": shard_index,
                        "candidate_count": count,
                        "anchors": tuple(current),
                    }
                )
                shard_index += 1
                current = []
                count = 0

            current.append(anchor)
            count += n
            if count >= target_candidates:
                shards.append(
                    {
                        "shard_index": shard_index,
                        "candidate_count": count,
                        "anchors": tuple(current),
                    }
                )
                shard_index += 1
                current = []
                count = 0

        if current:
            shards.append(
                {
                    "shard_index": shard_index,
                    "candidate_count": count,
                    "anchors": tuple(current),
                }
            )

        return tuple(shards)

    def iter_iron_condor_shard(
        self,
        *,
        as_of,
        symbol: str,
        contracts: Sequence[OptionContract],
        opportunity: Any,
        policy: ConstructionPolicy,
        shard: Mapping[str, Any],
    ) -> Iterable[RuleCompliantStructure]:
        normalized_symbol, valid_contracts, allowed = self._validated(
            symbol=symbol,
            contracts=contracts,
            policy=policy,
        )
        if IRON_CONDOR_FAMILY_ID not in allowed:
            return

        family = self._registry[IRON_CONDOR_FAMILY_ID]
        if not self._family_allowed(family, policy):
            return

        by_expiry_type, _, _ = _group_contracts(valid_contracts)

        for anchor in shard["anchors"]:
            expiry_s = str(anchor["expiration"])[:10]
            # Contract expirations in v1.5.22 are strings in historical replay,
            # but compare through their canonical YYYY-MM-DD representation.
            expiry_values = sorted({
                c.expiration
                for c in valid_contracts
                if str(c.expiration)[:10] == expiry_s
            })
            if len(expiry_values) != 1:
                raise ConstructionInputError(
                    f"unable to resolve expiration shard {expiry_s}"
                )
            expiry = expiry_values[0]
            puts = tuple(by_expiry_type.get((expiry, "put"), ()))
            calls = tuple(by_expiry_type.get((expiry, "call"), ()))

            i = int(anchor["long_put_index"])
            j = int(anchor["short_put_index"])
            first = int(anchor["first_valid_call_index"])

            long_put = puts[i]
            short_put = puts[j]

            for short_call, long_call in combinations(calls[first:], 2):
                yield _structure(
                    as_of=as_of,
                    symbol=normalized_symbol,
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
