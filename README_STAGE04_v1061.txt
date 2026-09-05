SignalForge Stage 04 current feature-native eligibility v1.0.61

Reuses the existing backtest-era feature-native eligibility system unchanged.

Current inputs only:
- current staged Market history
- current accepted regime date map
- current 01D universe membership
- current normalized Theta v1576 2026Q3 streams
- accepted Stage 03 Opportunity as upstream gate/lineage

Existing cores:
- build_signalforge_asset_multi_horizon_behavior
- build_signalforge_rich_option_behavior
- evaluate_signalforge_feature_native_strategy_map
- build_signalforge_feature_native_strategy_family_eligibility

Preserved policy:
- economic_score_hard_gate = false
- execution_feasibility_hard_gate = true
- defined_risk_only_is_constraint_not_family = true
- legacy_candidate_generation_used = false

The existing feature-native maps consume asset/option/regime domains. They do
not consume Forecast or Opportunity fields. Stage 03 is validated and carried
as lineage; no new Opportunity-to-map rule is invented.

Only 2026Q3 normalized option files are scanned, filtered to 2026-08-27. Ten
local workers process 193 independent symbols. Per-symbol shards are resumable.
No historical eligibility/output rows are reused and the tracker is not mutated.
