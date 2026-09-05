SignalForge Opportunity strategy-family field semantic reconciliation
v1.0.405

Why v1404 blocked
-----------------
The closed Forecast and existing Opportunity are structurally aligned:

    Opportunity rows:               965
    Forecast join matched:          965
    Physical sidecar join matched:  965
    missing/extra keys:             0

The sole blocker was the presence of three key paths containing the phrase
strategy_family:

    features.state.features.matrix_metadata.strategy_family
    features.state.features.strategy_family_bias
    provenance.strategy_family_logic

A field name alone is insufficient evidence that Opportunity is exercising
live Strategy Family Eligibility or strategy-selection authority.

Purpose
-------
Profile ONLY those three flagged paths before deciding whether the existing
Opportunity can be reused.

The script:
    profiles presence/null/type/value distributions across all 965 rows
    prints the most common values
    searches values for eligibility/selection/construction terms
    searches Opportunity/core/workflow source for exact field-name references
    captures nearby source context for every reference
    distinguishes authority-like terms from passive context/provenance terms
    preserves the Opportunity artifact byte-for-byte

This package does NOT clear the v1404 blocker.
It does NOT rebuild Opportunity.
It does NOT mutate workflow/current.

Success
-------
    V1404_STRATEGY_FAMILY_FLAGGED_PATHS_SEMANTICALLY_PROFILED

Next
----
    INTERPRET_THREE_FLAGGED_OPPORTUNITY_STRATEGY_FAMILY_PATHS
