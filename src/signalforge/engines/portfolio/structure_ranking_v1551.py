from __future__ import annotations

"""Portfolio structure-ranking basis v1.5.51.

This module defines deterministic ranking semantics only.

It deliberately does NOT define:
- a composite portfolio score
- a selection cutoff
- a maximum number of structures
- a capital-allocation rule
- an Opportunity score
- a liquidity rejection rule

Ranking level 1: structure expectancy within (symbol, horizon)
    primary:   hierarchical probability positive, descending
    secondary: hierarchical mean P&L, descending
    tertiary:  fine labeled support, descending
    tie:       candidate_id, ascending

Ranking level 2: execution quality within symbol
    primary:   quoted-touch executable, descending
    secondary: execution cost / gross-mid, ascending
    tertiary:  worst-leg relative spread, ascending
    then:      minimum leg OI, descending
    then:      minimum leg volume, descending
    tie:       candidate_id, ascending

These are kept separate. No hand-weighted combination is authorized here.
"""

ENGINE_ID = "signalforge_portfolio_structure_ranking_basis_v1551"
ENGINE_VERSION = "1.5.51"

EXPECTANCY_RANK_SQL = """
ROW_NUMBER() OVER (
    PARTITION BY symbol, horizon_days
    ORDER BY
        CASE WHEN probability_positive IS NULL THEN 1 ELSE 0 END ASC,
        probability_positive DESC,
        CASE WHEN mean_pnl IS NULL THEN 1 ELSE 0 END ASC,
        mean_pnl DESC,
        fine_labeled_support DESC,
        candidate_id ASC
)
"""

EXECUTION_RANK_SQL = """
ROW_NUMBER() OVER (
    PARTITION BY symbol
    ORDER BY
        executable_at_quoted_touch DESC,
        CASE WHEN execution_cost_fraction_gross_mid IS NULL THEN 1 ELSE 0 END ASC,
        execution_cost_fraction_gross_mid ASC,
        CASE WHEN worst_leg_relative_spread IS NULL THEN 1 ELSE 0 END ASC,
        worst_leg_relative_spread ASC,
        CASE WHEN minimum_leg_open_interest IS NULL THEN 1 ELSE 0 END ASC,
        minimum_leg_open_interest DESC,
        CASE WHEN minimum_leg_volume IS NULL THEN 1 ELSE 0 END ASC,
        minimum_leg_volume DESC,
        candidate_id ASC
)
"""
