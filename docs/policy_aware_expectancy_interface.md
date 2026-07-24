# SignalForge policy-aware expectancy interface v1

## Interface behavior

The estimator consumes one observation per `(entry_id, policy_id)`. It keeps every finite return regardless of sign and rejects only duplicates, unknown policies, non-finite values, or outcomes attached to an unimplemented contract-only policy.

For a scored entry, the estimator:

1. Filters to the same lifecycle `policy_id`.
2. Filters to outcomes available strictly before the scored decision date.
3. Searches a deterministic fallback ladder from narrow to broad scopes.
4. Uses shrinkage toward the next broader prior-only scope.
5. Returns sample count, raw mean, median, standard error, shrinkage weight, shrunk mean, and positive/zero/negative counts.

## What the interface does not do

- It does not require positive average return.
- It does not require profit factor above one.
- It does not remove losing trades.
- It does not mix scheduled-close and expiration-proxy outcomes.
- It does not authorize contract-only calendar or diagonal policies.
- It does not duplicate one entry across every observable exit date.

The reference estimator is an interface proof, not the final production calibration. The full rebuild must preserve these contracts while adding the feature scopes and reporting needed by SignalForge.
