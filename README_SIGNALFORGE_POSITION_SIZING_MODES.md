# SignalForge Position Sizing Modes

The canonical core engine at
`src/signalforge/engines/portfolio_construction/position_sizing.py`
now supports two modes:

- `historical_replay`: preserves the existing realized-return, compounding, and
  historical artifact behavior.
- `current_decision`: accepts unresolved selected trades and allocates a maximum
  risk budget using current account equity, open risk, portfolio heat, symbol
  overlap, pending-order overlap, and new-position limits.

Current mode intentionally stops at a risk-dollar authorization target. Contract
quantity remains deferred to execution translation because quantity depends on
the selected structure's executable maximum loss, broker buying-power treatment,
and live quote state.

Current mode never reads realized returns, never compounds unresolved trades,
never authorizes an order, and requires explicit account-state inputs.

Run the audit:

```powershell
python tools\audit_position_sizing_modes.py
```

Expected readiness:

```text
is_ready: true
blocker_count: 0
historical_default_matches_explicit: true
historical_realized_return_required: true
current_unresolved_selected_trade_ready: true
current_no_trade_is_valid: true
portfolio_heat_is_enforced: true
current_account_state_is_required: true
current_selection_leakage_is_blocked: true
contract_quantity_deferred_to_execution_translation: true
```
