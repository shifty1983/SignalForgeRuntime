# SignalForge canonical production-stage binding chain

Version: `1.0.445mftfiddaeccbambti`

| # | Stage | Status | Production owner | Invocation | Next consumer |
|---:|---|---|---|---|---|
| 1 | STATE | COMPLETE | `src\signalforge\engines\forecasting\history_from_daily_state.py` | `explicit_source_path` | FORECAST |
| 2 | FORECAST | COMPLETE | `src\signalforge\engines\portfolio_construction\existing_position_action_generator_v100.py` | `STRUCTURED_EXACT_STAGE_RECORD` | OPPORTUNITY |
| 3 | OPPORTUNITY | COMPLETE | `src\signalforge\engines\construction\bounded_candidate_generator.py` | `STRUCTURED_EXACT_STAGE_RECORD` | CONSTRUCTION |
| 4 | CONSTRUCTION | COMPLETE | `src\signalforge\engines\construction\bounded_candidate_generator.py` | `explicit_source_path` | VALUATION |
| 5 | VALUATION | COMPLETE | `src\signalforge\engines\portfolio_construction\existing_position_action_generator_v100.py` | `STRUCTURED_EXACT_STAGE_RECORD` | PARETO_RETENTION |
| 6 | PARETO_RETENTION | COMPLETE | `src/signalforge/engines/valuation/theoretical_pareto_candidate_retention_v100.py` | `ACCEPTED_STAGE_OWNER_BINDING` | HISTORICAL_EXPECTANCY_EVIDENCE |
| 7 | HISTORICAL_EXPECTANCY_EVIDENCE | COMPLETE | `src\signalforge\engines\expectancy\direct_stats_kernel_v1538.py` | `explicit_source_path` | EXECUTION_FILL |
| 8 | EXECUTION_FILL | COMPLETE | `src\signalforge\engines\execution\translation_rulebook.py` | `explicit_source_path` | INCUMBENT_ACTION_GENERATION |
| 9 | INCUMBENT_ACTION_GENERATION | COMPLETE | `src/signalforge/engines/portfolio_construction/existing_position_action_generator_v100.py` | `ACCEPTED_STAGE_OWNER_BINDING` | PORTFOLIO_REOPTIMIZATION |
| 10 | PORTFOLIO_REOPTIMIZATION | COMPLETE | `src\signalforge\engines\portfolio_construction\portfolio_reoptimization_v100.py` | `explicit_source_path` | ORDER_HANDOFF |
| 11 | ORDER_HANDOFF | COMPLETE | `src/signalforge/engines/order_handoff/entry_transition_exit_order_contract_v100.py` | `ACCEPTED_STAGE_OWNER_BINDING` |  |
