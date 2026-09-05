# Diagonal Distinct-Strike Frozen-Grammar Reconciliation

Status: **COMPLETE_ACCEPTED**

Decision: `DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_RECONCILED_DOCUMENTED_COMPLETE_ACCEPTED`

Overall Construction/Search remains **ACTIVE_UPDATE**.

## Proven mismatch

v1437 produced 496/512 frozen parity. The only 16 mismatches were 8 call diagonals and 8 put diagonals. Every sampled failure used the same strike in the front and back expiry. The other 14 operators had 100% frozen parity.

## Corrected diagonal contract

Prior: `TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR`

Correct: `TWO_DISTINCT_STRIKES_REQUIRED`

A diagonal requires the same option right, front DTE < back DTE, different front/back strikes, short front, and long back. Calendars remain same-strike multi-time structures.

## Post-reconciliation frozen parity

- candidates: **512**
- valid: **512**
- invalid: **0**
- operator full parity: **16 / 16**
- equal-strike diagonals generated: **0**

Both frozen `_validated()` and frozen `iter_family_candidates()` were invoked for every synthetic candidate.

## Governance

This supersedes only the prior prospective diagonal strike-relation claim. Historical v1432/v1433/v1435 evidence remains preserved. All granular `04a...04k` records and statuses remain unchanged.

No live current-date universe or 193-request generation was used.

## Next gate

`RUN_ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY`
