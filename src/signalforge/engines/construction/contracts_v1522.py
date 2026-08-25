from __future__ import annotations

"""Fresh Construction-layer contracts for the post-v1.5.20 architecture.

These contracts deliberately do not depend on the legacy strategy-family
eligibility path.  A strategy family is an attribute/grammar of a constructed
candidate, not an upstream eligibility decision.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class OptionContract:
    symbol: str
    expiration: str
    strike: float
    option_type: str
    contract_id: str
    bid: float | None = None
    ask: float | None = None
    delta: float | None = None
    implied_volatility: float | None = None
    open_interest: float | None = None
    volume: float | None = None
    dte: int | None = None
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ConstructionLeg:
    contract_id: str
    option_type: str
    side: str
    quantity: int
    expiration: str
    strike: float


@dataclass(frozen=True)
class FamilyCharacteristics:
    directional_bias: str
    volatility_bias: str
    convexity_profile: str
    max_loss_profile: str
    leg_count: int
    same_expiration_required: bool
    same_strike_required: bool = False


@dataclass(frozen=True)
class StructureFamilyDefinition:
    family_id: str
    characteristics: FamilyCharacteristics
    generator_id: str
    description: str = ""


@dataclass(frozen=True)
class ConstructionPolicy:
    """Only explicit construction/portfolio rules live here.

    This is intentionally not a regime map and not a strategy preference map.

    `allowed_family_ids=None` means every registered family is in the search
    universe.  `allow_unbounded_risk` is required from the caller so the engine
    never invents a naked-risk policy.
    """

    allow_unbounded_risk: bool
    allowed_family_ids: frozenset[str] | None = None
    max_legs: int = 4
    require_positive_strike: bool = True
    require_unique_contracts: bool = True


@dataclass(frozen=True)
class RuleCompliantStructure:
    candidate_id: str
    as_of: datetime
    symbol: str
    family_id: str
    legs: Sequence[ConstructionLeg]
    family_characteristics: FamilyCharacteristics
    opportunity_snapshot: Mapping[str, Any]
    construction_evidence: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ConstructionUniverse:
    as_of: datetime
    symbol: str
    candidates: Sequence[RuleCompliantStructure]
    registered_family_ids: Sequence[str]
    searched_family_ids: Sequence[str]
    excluded_family_ids: Sequence[str]
    exclusion_reasons: Mapping[str, str]
    provenance: Mapping[str, Any] = field(default_factory=dict)
