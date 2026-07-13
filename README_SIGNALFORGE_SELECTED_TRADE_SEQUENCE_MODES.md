# SignalForge selected-trade-sequence mode refactor

This patch refactors the existing core selected-trade-sequence engine so one
implementation supports both historical replay and current unresolved decisions.

## Modes

- `historical_replay` is the backward-compatible default. It requires a realized
  return and keeps the existing v3.2.2 historical row shape.
- `current_decision` accepts unresolved selected trades, ignores realized-return
  payloads, rejects outcome-dependent or future-row selection, and treats a
  no-trade day as a valid ready result.

## Guardrails

The engine now blocks more than one decision for the same symbol and decision
 date, even when the strategies differ. Strategy choice remains owned by the
 strategy-selection engine; the sequence engine does not rerank or choose among
 duplicate selections.

## CLI

Historical behavior remains the default:

```powershell
python -m signalforge.backtesting.portfolio_selected_trade_sequence_cli `
    --selected-strategy-outcome-rows <rows.jsonl> `
    --selected-strategy-outcome-summary <summary.json> `
    --output-dir <output>
```

Current unresolved decisions use:

```powershell
python -m signalforge.backtesting.portfolio_selected_trade_sequence_cli `
    --strategy-selection-rows <rows.jsonl> `
    --strategy-selection-summary <summary.json> `
    --output-dir <output> `
    --mode current_decision
```

## Validation

```powershell
python -m pytest tests\test_selected_trade_sequence_modes.py -q
python tools\audit_selected_trade_sequence_modes.py
```
