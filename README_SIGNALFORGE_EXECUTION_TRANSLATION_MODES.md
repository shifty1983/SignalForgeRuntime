# SignalForge execution translation core

The Stage 26 execution-translation gap is owned by:

```text
src/signalforge/engines/execution/translation_rulebook.py
```

The engine supports two modes:

- `historical_replay`
- `current_decision`

Both modes use the same base strategy execution map and resolved v2.1 execution rules.
The current mode consumes forward-safe position-sizing risk budgets, validates the
selected option legs, computes defined maximum loss per contract, and converts the
risk budget into a contract quantity. It never uses realized outcomes.

The engine maps entry, liquidity, Greek, close, defense, and skip rules for all ten
configured strategies. It produces paper-review instructions only. It does not submit
orders, chase prices, automate close actions, or automate defense actions.

## Core CLI

```powershell
python -m signalforge.engines.execution.translation_rulebook_cli `
    --position-sizing-rows <rows.jsonl> `
    --position-sizing-summary <summary.json> `
    --resolved-execution-rules <rules.jsonl> `
    --base-strategy-map config\options_execution\base_strategy_execution_map_v1.json `
    --mode current_decision `
    --output-dir artifacts\execution_translation_current
```

## Audit

```powershell
python tools\audit_execution_translation_rulebook_modes.py
```

A ready audit requires all ten strategies to have close and defense mappings,
historical translation to be outcome-independent, current outcome leakage to be
blocked, current contract quantity to be derived from the risk budget, paper support
to remain enabled, and live support to remain blocked.
