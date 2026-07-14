# SignalForge Daily Core Decision Workflow v2

## Purpose

This workflow turns the committed current-decision core engines into one daily,
forward-safe, paper-review-only pipeline. The workflow owns ordering, input
validation, artifact writing, and closure status. It does not own trading policy
and does not submit orders.

The workflow calls the existing core owners for:

1. current dated execution context;
2. current option behavior;
3. regime/asset/options alignment;
4. strategy-family eligibility;
5. strategy candidates and contract-leg selection;
6. walk-forward expectancy and grouped ranked selection;
7. current selected-trade sequencing;
8. account/open-position state validation;
9. current risk-budget sizing;
10. execution translation; and
11. the manual paper-review handoff.

## Dynamic daily option universe

The configured analytical universe remains 194 underlyings. Option decisions use
only the symbols with usable exact-date option-contract features. For the verified
2026-07-10 run, that set contained 123 symbols and 71 symbols were explicitly
skipped.

Partial option coverage is ready. Every unavailable configured symbol receives:

```text
eligibility_state: option_data_unavailable
skip_reason: no_exact_date_option_contract_features
```

The workflow never carries an older option state forward. It blocks when the
exact-date option set is empty, when an option-available symbol lacks exact-date
asset behavior, or when a downstream core engine reports a real blocker.

## Final states

A completed run ends in exactly one of:

```text
paper_review_candidates_available
valid_no_trade
blocked
```

All outputs preserve these boundaries:

```text
requires_manual_approval: true
paper_execution_supported: true
live_execution_supported: false
order_submission_allowed: false
```

No paper or live order is created. Entry, exit, maintenance, and defense remain
manual review activities.

## Required inputs

The workflow requires:

- a regime artifact with a dated weekly/current regime row;
- exact-date asset-behavior rows or a dated asset-behavior artifact;
- the canonical option-contract execution feature JSONL;
- historical outcome/training rows for walk-forward expectancy;
- an account-state JSON contract dated on or after the decision date;
- `config/universes.yaml`; and
- `config/options_execution/base_strategy_execution_map_v1.json`.

The option feature, universe, and base-map paths have defaults in
`config/daily_core_decision_v2.json`. Other inputs may be discovered when there
is one unambiguous best match, or passed explicitly.

## PowerShell commands

Set the repository and Python path:

```powershell
cd C:\Users\02011715\Documents\SignalForgeRuntime
$env:PYTHONPATH = (Resolve-Path "src").Path
```

Run unit tests and the ownership/safety audit:

```powershell
python -m pytest `
    tests\test_grouped_ranked_selection.py `
    tests\test_daily_core_option_coverage.py `
    tests\test_daily_core_no_trade_chain.py `
    tests\test_daily_core_synthetic_run.py `
    -q

python tools\audit_daily_core_decision_orchestrator.py
```

Prepare a dated run without executing the decision engines:

```powershell
.\tools\run_signalforge_daily_core.ps1 `
    prepare `
    -DecisionDate "2026-07-10" `
    -RegimeSource "<dated-regime-artifact.json>" `
    -AssetBehaviorSource "<dated-asset-behavior-artifact-or-rows>" `
    -ExpectancyTrainingRows "<historical-outcome-training-rows.jsonl>" `
    -AccountState "<account-state.json>"
```

Run after the prepare report is ready:

```powershell
.\tools\run_signalforge_daily_core.ps1 `
    run `
    -DecisionDate "2026-07-10" `
    -RegimeSource "<dated-regime-artifact.json>" `
    -AssetBehaviorSource "<dated-asset-behavior-artifact-or-rows>" `
    -ExpectancyTrainingRows "<historical-outcome-training-rows.jsonl>" `
    -AccountState "<account-state.json>"
```

Inspect the latest closure:

```powershell
.\tools\run_signalforge_daily_core.ps1 status
```

## Output layout

Each run writes under:

```text
artifacts/daily_core_decision/<run_id>/
```

The closure file is:

```text
signalforge_daily_core_decision_closure.json
```

`artifacts/daily_core_decision/latest_run.json` points to the latest prepare or
completed run. Generated artifacts are not source-controlled.
