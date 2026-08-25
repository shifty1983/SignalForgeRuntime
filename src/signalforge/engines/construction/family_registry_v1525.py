from __future__ import annotations

"""Complete v1.5.25 family registry.

This reuses the fresh v1.5.22 payoff grammars and corrects one structural
semantic: a standard long butterfly has three distinct option series with
the center series quantity=2.  `leg_count` means distinct option series, not
contract-unit count.
"""

from dataclasses import replace
from typing import Mapping

from .contracts_v1522 import StructureFamilyDefinition
from .family_registry_v1522 import family_registry as _v1522_registry


def family_registry() -> Mapping[str, StructureFamilyDefinition]:
    registry = dict(_v1522_registry())
    for family_id in ("long_call_butterfly", "long_put_butterfly"):
        family = registry[family_id]
        registry[family_id] = replace(
            family,
            characteristics=replace(
                family.characteristics,
                leg_count=3,
            ),
        )
    return registry
