# SignalForge Account/Open-Position State Contract

This change introduces one validated account-state contract for forward/current
portfolio decisions. It is consumed by the existing core position-sizing engine
in `current_decision` mode.

The contract contains:

- account net liquidation value, buying power, and available funds;
- explicit open positions with known maximum-loss risk;
- explicit pending orders with reserved maximum-loss risk;
- derived open, pending, and total committed risk;
- open-position and pending-order symbol sets;
- risk totals by symbol, strategy, and regime where supplied;
- an as-of timestamp and source identity.

Unknown position or pending-order risk blocks readiness. Pending-order risk is
reserved before new risk budgets are allocated. The account-state contract never
submits or authorizes orders.

## Create a manual paper-account template

```powershell
python -m signalforge.engines.portfolio_construction.account_state_cli `
    --write-template `
    --output-dir artifacts\account_state\manual_input
```

Edit the generated input JSON, then validate it:

```powershell
python -m signalforge.engines.portfolio_construction.account_state_cli `
    --input artifacts\account_state\manual_input\signalforge_account_state_input_template.json `
    --output-dir artifacts\account_state\current
```

## Current-decision position sizing

Use the normalized account-state artifact:

```powershell
python -m signalforge.backtesting.portfolio_position_sizing_replay_cli `
    --selected-trade-sequence-rows <rows.jsonl> `
    --selected-trade-sequence-summary <summary.json> `
    --account-state artifacts\account_state\current\signalforge_account_state.json `
    --mode current_decision `
    --max-portfolio-heat-pct 0.10 `
    --max-new-positions 5 `
    --output-dir <output-directory>
```

Legacy scalar account-state arguments remain backward compatible but emit a
deprecation warning. The daily core workflow should use the validated account
state contract.
