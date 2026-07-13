# SignalForge Option Behavior State Core Owner

This change promotes the remaining coarse option-behavior decision logic out of
backtesting and into one core engine:

```text
src/signalforge/engines/options_behavior/option_behavior_state.py
```

## Modes

- `historical_replay` emits all requested symbol/date states.
- `current_decision` emits only an exact decision date and never carries a prior
  option state forward.

Both modes use the same IV and liquidity classifications and the same policy
bridge from coarse option state to premium and strategy-family bias.

## Preserved behavior

The historical adapter still emits the original twelve-field JSONL row shape.
The strategy-family historical enrichment now delegates its coarse-state policy
mapping to the core owner.

## Conservative boundary

The source data and prior historical code establish coarse IV and liquidity
behavior. They do not establish production rules for skew, term structure,
gamma concentration, theta sensitivity, IV expansion, or volatility risk
premium. Those fields remain explicitly `*_not_provided`; this patch does not
invent new classifiers.

## Current CLI

```powershell
python -m signalforge.engines.options_behavior.option_behavior_state_cli `
    --option-contract-rows <canonical-option-jsonl> `
    --mode current_decision `
    --decision-date YYYY-MM-DD `
    --output-dir artifacts\option_behavior_state_current
```

## Safety

The builder ignores realized outcomes, does not submit orders, and requires
manual approval downstream.
