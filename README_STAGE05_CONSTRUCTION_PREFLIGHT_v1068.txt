SignalForge Stage 05 Construction cardinality preflight v1.0.68

Purpose
-------
Bind the accepted current Stage 04 candidate basis to the existing frozen
StreamingRuleCompliantConstructionEngine v1.5.46 and measure the exact current
Construction workload before materializing the potentially large structure
universe.

Inputs
------
- 360 accepted Stage 04 candidate-basis rows
- 36 current candidate symbols
- current 2026-08-27 normalized option chains only
- existing option_chain_adapter_v1523a
- existing streaming_construction_v1546

No old Construction rows or checkpoints are used.

Semantics
---------
Stage 04 candidate strategy ids are used as Construction family ids only after
the runtime proves they exist in the installed Construction registry.

ConstructionPolicy:
- allow_unbounded_risk = false
- max_legs = 4
- require_positive_strike = true
- require_unique_contracts = true
- allowed_family_ids = current Stage 04 strategies for each symbol

The option-chain adapter is required to report all filtering flags false.

Performance
-----------
36 symbol jobs use 10 local processes.
Non-iron-condor families are streamed and counted without materializing lists.
Iron-condor cardinality is obtained from the exact v1.5.46 shard planner with
a 50,000-candidate target and only a bounded sample is serialized for size
estimation.

The preflight writes only small per-symbol plans and a summary under:
  artifacts/current_run/05_construction/preflight

It does not materialize the full Construction universe and does not mutate the
workflow tracker.

Execution-model boundary
------------------------
No fill or execution model is used in Stage 05.

After full Stage 05 Construction is eventually accepted, stop before Stage 06
Outcomes and build the execution/fill model first.
