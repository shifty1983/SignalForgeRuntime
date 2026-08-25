from __future__ import annotations

"""Opportunity ↔ Structure decision-surface contract v1.5.52.

This layer joins economic opportunity to structure-ranking evidence.

It deliberately does NOT:
- create a cross-symbol Opportunity score
- define portfolio weights
- select a candidate
- filter candidates
- define a liquidity threshold
- combine Expectancy and Execution with hand-picked weights

The complete 4,997,050 candidate-horizon ranking surface remains authoritative
in the v1.5.51 SQLite store. v1.5.52 stores only 615 Opportunity groups plus
compact diagnostics and a deterministic external-join contract.
"""

ENGINE_ID = "signalforge_opportunity_structure_surface_v1552"
ENGINE_VERSION = "1.5.52c"

HORIZONS = (5, 10, 20, 40, 60)

# Runtime consumers attach the v1.5.51 ranking DB as `ranking`.
CANDIDATE_SURFACE_SQL = """
SELECT
    o.symbol,
    o.horizon_days,
    o.opportunity_payload_json,
    er.candidate_id,
    er.family_id,
    er.probability_positive,
    er.mean_pnl,
    er.fine_labeled_support,
    er.expectancy_rank,
    er.structure_count,
    xr.executable_at_quoted_touch,
    xr.execution_cost_fraction_gross_mid,
    xr.worst_leg_relative_spread,
    xr.minimum_leg_open_interest,
    xr.minimum_leg_volume,
    xr.execution_rank
FROM opportunity_groups AS o
JOIN ranking.expectancy_ranks AS er
  ON er.symbol = o.symbol
 AND er.horizon_days = o.horizon_days
JOIN ranking.execution_ranks AS xr
  ON xr.candidate_id = er.candidate_id
"""

# No ORDER BY here is interpreted as a score. This is only a deterministic
# inspection order for consumers.
CANDIDATE_SURFACE_INSPECTION_ORDER = (
    "symbol ASC, horizon_days ASC, expectancy_rank ASC, candidate_id ASC"
)
