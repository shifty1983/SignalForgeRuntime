SignalForge Stage 04 tracker topology acceptance v1.0.67

Observed manifest shape
-----------------------
active_workflow.accepted_through = 03_opportunity_v1519
active_workflow.next_gate        = RUN_04_STRATEGY_FAMILY_ELIGIBILITY
stages.04_construction           = blocked

That proves the active workflow had already advanced to the new eligibility
sequence while the manifest's stages registry was still one position behind.

Repair
------
The acceptance writer performs a bounded manifest topology migration:

  old stages.04_construction -> stages.05_construction
  old downstream numbered stage keys 05..08 -> 06..09
  insert stages.04_strategy_family_eligibility = accepted
  set stages.05_construction = next

It also records Stage 04 acceptance under active_workflow.accepted and the
top-level accepted registry, then advances:

  accepted_through = 04_strategy_family_eligibility
  next_gate        = RUN_05_CONSTRUCTION

workflow_contract.json and workflow_ledger.md are updated in the same atomic
acceptance operation.

The Stage 04 physical outputs are revalidated first:
193 symbols, 10 strategies, 1,930 evaluations, 193 family rows,
360 candidate rows, 36 symbols with candidates, 0 duplicate candidate keys,
and 193 ready option states.

No State, Forecast, Opportunity, eligibility output, option shard, or core
engine is modified.
