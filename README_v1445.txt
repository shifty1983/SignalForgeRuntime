SignalForge Opportunity characterization-context scheduler
workflow closure repair v1.0.445

Observed v1444 failure
----------------------
v1444 reached its evidence preflight and blocked only on:

    v1443_conditioned_operator_coverage_count_mismatch:None!=16

This indicates the closure expected a top-level convenience field named:

    conditioned_operator_coverage_count

while the accepted v1443 evidence exposes the same conditioned operator
coverage through another/nested representation.

Repair scope
------------
v1445 does not replace the v1444 closure logic.

It loads the installed:

    tools/workflow/construction/
    run_opportunity_context_scheduler_workflow_closure_v1444.py

and changes only how the v1443 conditioned operator coverage count is read.

Resolution order:
    exact top-level conditioned_operator_coverage_count
    nested conditioned operator coverage-count field
    nested conditioned per-operator count mapping length
    nested generic operator_coverage_count

Ambiguous conflicting evidence returns unresolved and the original v1444
16-operator requirement still blocks.

All other v1444 checks, hashes, governance assertions, workflow staging,
atomic promotion, rollback, and next-gate logic are preserved.

Version handling
----------------
The current closure version/path markers are bumped from v1444 / 1.0.444
to v1445 / 1.0.445.

The v1443 predecessor evidence is not changed.

No scheduler source is modified.
No candidate generation is run.
No Forecast, Opportunity, option universe, valuation, or Execution layer is
reopened.

Expected success
----------------
The same v1444 closure decision should pass with:

    conditioned_operator_coverage_count: 16
    blocker_count: 0
    workflow_mutation: True

and all original Opportunity-context scheduler governance preserved.

If a different blocker appears, reconcile only that exact blocker.
