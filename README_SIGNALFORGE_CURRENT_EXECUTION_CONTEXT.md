# SignalForge Current Execution Context

This patch closes the dated execution-context ownership gap that remained after execution translation was promoted to the core engine.

## Core ownership

The new symbol/date metric owner is:

```text
src/signalforge/options_execution/symbol_date_execution_metrics.py
```

It supports:

```text
historical_replay
current_decision
```

The current execution-context facade is:

```text
src/signalforge/options_execution/current_execution_context.py
```

It contains no strategy-selection or execution policy logic. It calls the existing core functions in this order:

```text
canonical option-contract execution features
→ symbol/date execution metrics
→ rolling symbol execution metrics
→ metric-driven execution overlay
→ v2.1 contract-quality overlay
→ strategy-structure availability
→ resolved strategy execution rules
```

## Current-decision safeguards

- Requires exact option-contract rows for the decision date.
- Does not carry a prior date forward.
- Excludes rows later than the decision date.
- Ignores outcome and realized-P&L fields.
- Uses a bounded support window only for rolling execution context.
- Produces resolved rules only for the exact decision date.
- Preserves manual approval.
- Supports paper review only.
- Does not authorize or submit orders.

## Default current settings

```text
lookback calendar days: 180
rolling observation window: 60
```

The 180-day source window provides enough room for 60 observed market sessions while tolerating holidays and missing symbol dates.

## CLI

```powershell
python -m signalforge.options_execution.current_execution_context_cli `
    --decision-date "YYYY-MM-DD" `
    --output-dir artifacts\current_execution_context\YYYY-MM-DD
```

The CLI defaults to the canonical option-contract feature path and configured base strategy map.
