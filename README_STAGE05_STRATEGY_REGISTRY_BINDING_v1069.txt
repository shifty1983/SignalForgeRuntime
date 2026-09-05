SignalForge Stage 05 strategy-registry binding repair v1.0.69

Observed Stage 04 -> Construction naming mismatch
------------------------------------------------
call_credit_spread -> bear_call_credit_spread
put_credit_spread  -> bull_put_credit_spread

calendar_spread -> call_calendar + put_calendar
diagonal_spread -> call_diagonal + put_diagonal

Calendar and diagonal expand to both concrete right-specific grammars because
Stage 04 did not choose call versus put. Selecting only one here would add a
new directional/right-selection rule inside Construction.

No Construction registry, family grammar, Stage 04 artifact, tracker state, or
fill/execution model is modified.

The repaired runner reruns only the Stage 05 cardinality preflight.
