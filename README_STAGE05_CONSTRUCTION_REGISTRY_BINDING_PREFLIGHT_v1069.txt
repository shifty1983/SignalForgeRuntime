SignalForge Stage 05 Construction registry-binding preflight v1.0.69

Repair
------
v1.0.68 assumed Stage 04 strategy IDs were identical to Construction registry
family IDs. The installed registry proves four strategy-level IDs use different
or more granular Construction grammar IDs.

Explicit binding:
  bear_put_debit_spread -> bear_put_debit_spread
  bull_call_debit_spread -> bull_call_debit_spread
  call_credit_spread -> bear_call_credit_spread
  put_credit_spread -> bull_put_credit_spread
  calendar_spread -> call_calendar + put_calendar
  diagonal_spread -> call_diagonal + put_diagonal
  iron_butterfly -> iron_butterfly
  iron_condor -> iron_condor
  long_call -> long_call
  long_put -> long_put

calendar_spread and diagonal_spread are generic call-or-put strategies; both
registered right-specific grammars are therefore enumerated. This is a
Construction contract binding, not an eligibility expansion.

The original Stage 04 strategy ID is preserved in the opportunity snapshot and
the preflight reports counts both by Stage 04 strategy and by Construction
registry family.

No old Construction data/checkpoints are used. No fill/execution model is used.
Tracker mutation remains none.
