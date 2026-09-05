# SignalForge Codex Start Prompt

Work inside:

C:\Users\02011715\Documents\SignalForgeRuntime

Read and obey the repository-root AGENTS.md before doing anything else.

Then perform this sequence:

1. Read:
   workflow\current\workflow_ledger.md
   workflow\current\workflow_contract.json
   workflow\current\signalforge_current_workflow.json
   workflow\current\signalforge_current_stage_status.json
   workflow\current\signalforge_current_provenance_manifest.json
   workflow\current\CURRENT_WORKFLOW.lock.json

2. Read:
   artifacts\current_run\terminal_output\compact_result.txt
   artifacts\current_run\terminal_output\errors.txt
   artifacts\current_run\terminal_output\run_console.txt

3. Determine the latest physically accepted workflow checkpoint from local evidence.

4. Verify whether the expected current checkpoint is:

   EXPLICIT_SINGLE_DATE_HISTORICAL_FORECAST_ADAPTER_BOUND_AND_CANARY_OUTPUT_MATERIALIZED_ACCEPTED

   for decision date 2026-07-10, with:

   965 Forecast rows
   193 symbols
   5 horizons
   exact 193 x 5 grain
   production Forecast provenance proven
   no Forecast process reexecution

5. If local evidence confirms that checkpoint, the next bounded gate is:

   RUN_SINGLE_DATE_HISTORICAL_OPPORTUNITY_CANARY

6. Before implementing anything, inspect the existing production Opportunity owner(s)
   and all relevant accepted 2026-07-10 Opportunity evidence.

7. Do NOT launch a generic Opportunity wrapper.

8. Reuse an existing Opportunity artifact only if you can physically prove all:

   - decision date = 2026-07-10
   - exact 193 x 5 symbol/horizon grain
   - no duplicate symbol/horizon keys
   - no SFE live filter
   - no Historical Expectancy live filter
   - production Opportunity provenance
   - physical Forecast -> Opportunity provenance

9. If the Opportunity data is valid but Forecast-chain provenance is missing, stop and
   report only that provenance seam.

10. If no usable Opportunity output exists, identify the exact production Opportunity
    callable and bind only the explicit single-date inputs required to call it.

11. Do not proceed to Construction until Opportunity is closed, documented, and accepted.

12. Do not allocate a historical portfolio.
    Do not emit historical, paper, or live orders.

First response to me:

- state the latest accepted checkpoint you found
- state whether it matches the expected checkpoint above
- identify the exact production Opportunity owner(s)
- identify whether a reusable 2026-07-10 Opportunity artifact appears to exist
- propose exactly one bounded next action
- do not modify anything yet
