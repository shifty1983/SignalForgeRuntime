# SignalForge historical/current no-lookahead parity audit

This audit closes the validation boundary between historical replay and current
decision processing after the selected-strategy handoff.

It samples real historical selected-strategy rows and runs them through the same
core engines in both modes:

1. selected trade sequence;
2. position sizing;
3. execution translation.

Before the current-decision run, realized outcome and P&L fields are removed
recursively. The audit compares only fields that must be identical at decision
time: selected strategy identity, sequence order, risk budget, selected option
legs, execution rules, maximum loss, and contract quantity.

Realized return, realized P&L, equity after trade, and later historical
compounding are excluded from parity because they do not exist at decision time.

The audit also changes the historical realized return and confirms that execution
translation remains unchanged. It requires manual approval and confirms that live
order submission remains blocked.

## Default inputs

The audit first checks:

- `data/canonical/signalforge_pipeline/21_strategy_selection_pruned_core_plus_credit/signalforge_historical_strategy_selection_rows.jsonl`
- `artifacts/canonical_replay_validation/v21_restart_from_corrected_option_layer/10_resolved_execution_rules_v21/signalforge_resolved_strategy_execution_rules_v21.jsonl`
- `config/options_execution/base_strategy_execution_map_v1.json`

If a default is absent, it searches only the canonical pipeline and canonical
replay-validation roots for the exact expected filename.

## Run

```powershell
$env:PYTHONPATH = "src"
python tools\audit_historical_current_decision_parity.py
```

A ready audit has at least five real historical samples and all parity checks set
to `true`.

The output is written under:

`artifacts/historical_current_decision_parity_audit/`
