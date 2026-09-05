"""Exact adapter from bounded Construction candidates to frozen v1.5.46 grammar.

The frozen surface has two distinct roles:
1. StreamingRuleCompliantConstructionEngine._validated validates the OptionContract
   input set and family policy.
2. iter_family_candidates runs the exact frozen v1.5.22/v1.5.25 family generator.

A prospective candidate is accepted only when:
- its leg-only OptionContract universe passes _validated,
- its family is allowed,
- iter_family_candidates emits an exact canonical leg multiset match.

No historical expectancy, Strategy Family Eligibility, Opportunity gating,
Execution filtering, or Portfolio filtering is introduced here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Mapping, Sequence

from .contracts_v1522 import ConstructionPolicy, OptionContract
from .streaming_construction_v1546 import (
    StreamingRuleCompliantConstructionEngine,
)

ADAPTER_VERSION = "1.0.437"


@dataclass(frozen=True)
class FrozenGrammarValidationResult:
    is_valid: bool
    operator_id: str
    candidate_key: str
    input_contract_count: int
    validated_contract_count: int
    allowed_family_count: int
    frozen_emitted_count: int
    exact_signature_match_count: int
    input_validator_invoked: bool
    frozen_generator_invoked: bool
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _leg_signature(
    *,
    contract_id: str,
    option_type: str,
    side: str,
    quantity: int,
    expiration: str,
    strike: float,
) -> tuple[str, str, str, int, str, float]:
    return (
        str(contract_id),
        str(option_type).lower(),
        str(side).lower(),
        int(quantity),
        str(expiration)[:10],
        round(float(strike), 8),
    )


def candidate_signature(
    candidate: Mapping[str, Any],
) -> tuple[tuple[str, str, str, int, str, float], ...]:
    legs = candidate.get("legs") or ()

    return tuple(sorted(
        _leg_signature(
            contract_id=str(leg["contract_id"]),
            option_type=str(
                leg.get("right")
                or leg.get("option_type")
                or ""
            ),
            side=str(leg["side"]),
            quantity=int(leg.get("quantity", 1)),
            expiration=str(leg["expiration"]),
            strike=float(leg["strike"]),
        )
        for leg in legs
    ))


def frozen_structure_signature(
    structure: Any,
) -> tuple[tuple[str, str, str, int, str, float], ...]:
    return tuple(sorted(
        _leg_signature(
            contract_id=str(leg.contract_id),
            option_type=str(leg.option_type),
            side=str(leg.side),
            quantity=int(leg.quantity),
            expiration=str(leg.expiration),
            strike=float(leg.strike),
        )
        for leg in structure.legs
    ))


def candidate_leg_contracts(
    candidate: Mapping[str, Any],
) -> tuple[OptionContract, ...]:
    symbol = str(candidate.get("symbol") or "").strip().upper()

    if not symbol:
        raise ValueError("candidate symbol missing")

    contracts = []

    for leg in candidate.get("legs") or ():
        option_type = str(
            leg.get("right")
            or leg.get("option_type")
            or ""
        ).strip().lower()

        contract = OptionContract(
            symbol=symbol,
            expiration=str(leg["expiration"])[:10],
            strike=float(leg["strike"]),
            option_type=option_type,
            contract_id=str(leg["contract_id"]),
            bid=None,
            ask=None,
            delta=None,
            implied_volatility=None,
            open_interest=None,
            volume=None,
            dte=(
                int(leg["dte"])
                if leg.get("dte") is not None
                else None
            ),
            raw={},
        )
        contracts.append(contract)

    ids = [c.contract_id for c in contracts]

    if len(ids) != len(set(ids)):
        raise ValueError(
            "candidate legs contain duplicate contract IDs"
        )

    return tuple(contracts)


def policy_for_operator(
    operator_id: str,
) -> ConstructionPolicy:
    return ConstructionPolicy(
        allow_unbounded_risk=False,
        allowed_family_ids=frozenset({operator_id}),
        max_legs=4,
        require_positive_strike=True,
        require_unique_contracts=True,
    )


def validate_candidate_against_frozen_v1546(
    candidate: Mapping[str, Any],
    *,
    engine: StreamingRuleCompliantConstructionEngine | None = None,
) -> FrozenGrammarValidationResult:
    operator_id = str(candidate.get("operator_id") or "")
    candidate_key = str(candidate.get("candidate_key") or "")
    symbol = str(candidate.get("symbol") or "").strip().upper()
    decision_date = str(candidate.get("decision_date") or "")[:10]

    if not operator_id:
        raise ValueError("candidate operator_id missing")
    if not symbol:
        raise ValueError("candidate symbol missing")
    if not decision_date:
        raise ValueError("candidate decision_date missing")

    contracts = candidate_leg_contracts(candidate)
    policy = policy_for_operator(operator_id)
    engine = engine or StreamingRuleCompliantConstructionEngine()

    # Explicitly invoke the exact frozen input-contract validator.
    normalized_symbol, valid_contracts, allowed = engine._validated(
        symbol=symbol,
        contracts=contracts,
        policy=policy,
    )

    if normalized_symbol != symbol:
        return FrozenGrammarValidationResult(
            is_valid=False,
            operator_id=operator_id,
            candidate_key=candidate_key,
            input_contract_count=len(contracts),
            validated_contract_count=len(valid_contracts),
            allowed_family_count=len(allowed),
            frozen_emitted_count=0,
            exact_signature_match_count=0,
            input_validator_invoked=True,
            frozen_generator_invoked=False,
            reason="normalized_symbol_mismatch",
        )

    if operator_id not in allowed:
        return FrozenGrammarValidationResult(
            is_valid=False,
            operator_id=operator_id,
            candidate_key=candidate_key,
            input_contract_count=len(contracts),
            validated_contract_count=len(valid_contracts),
            allowed_family_count=len(allowed),
            frozen_emitted_count=0,
            exact_signature_match_count=0,
            input_validator_invoked=True,
            frozen_generator_invoked=False,
            reason="operator_not_allowed_by_frozen_policy_surface",
        )

    target_signature = candidate_signature(candidate)

    as_of = datetime.fromisoformat(
        decision_date + "T00:00:00"
    )

    emitted = tuple(
        engine.iter_family_candidates(
            as_of=as_of,
            symbol=symbol,
            contracts=valid_contracts,
            opportunity={},
            policy=policy,
            family_id=operator_id,
        )
    )

    matches = [
        structure
        for structure in emitted
        if str(structure.family_id) == operator_id
        and frozen_structure_signature(structure)
        == target_signature
    ]

    return FrozenGrammarValidationResult(
        is_valid=len(matches) > 0,
        operator_id=operator_id,
        candidate_key=candidate_key,
        input_contract_count=len(contracts),
        validated_contract_count=len(valid_contracts),
        allowed_family_count=len(allowed),
        frozen_emitted_count=len(emitted),
        exact_signature_match_count=len(matches),
        input_validator_invoked=True,
        frozen_generator_invoked=True,
        reason=None if matches else "candidate_not_emitted_by_frozen_family_grammar",
    )


def validate_adapter_contract() -> tuple[str, ...]:
    blockers = []

    engine = StreamingRuleCompliantConstructionEngine()

    if not callable(getattr(engine, "_validated", None)):
        blockers.append("frozen_input_validator_missing")

    if not callable(
        getattr(engine, "iter_family_candidates", None)
    ):
        blockers.append("frozen_family_generator_missing")

    return tuple(blockers)
