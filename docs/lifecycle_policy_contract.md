# SignalForge lifecycle-policy contract v1

## Purpose

Every historical entry produces at most one outcome for each explicit lifecycle policy. Alternative exits are separate policies, never duplicate observations inside one policy.

## Non-negotiable rules

1. The identity key is `(entry_id, policy_id)`.
2. Every finite positive, zero, and negative return is retained.
3. Exclusion is allowed only for technical invalidity or an undefined lifecycle.
4. Scheduled package closes require one common all-leg quote date.
5. Expiration-close proxies remain research-only and cannot be described as official settlement.
6. Calendar and diagonal multi-stage outcomes require explicit state-machine stages.
7. Rolls and assignments are prohibited unless a stage contract models them.
8. Outcome availability must be strictly before the decision being scored.
9. Lifecycle policies never share an expectancy sample.

## Initial policy catalog

- `scheduled_close_common_date.planning_25pct_fees.v1` — training-authorized contract for same-expiration scheduled closes.
- `hold_to_expiration_underlying_close_proxy.planning_entry_fees.v1` — research-only expiration-close proxy.
- `calendar_close_before_front_expiry_common_date.planning_25pct_fees.v1` — contract only; implementation pending.
- `diagonal_close_before_front_expiry_common_date.planning_25pct_fees.v1` — contract only; implementation pending.

The catalog is intentionally conservative. Additional policies must be versioned and validated before outcomes are generated.
