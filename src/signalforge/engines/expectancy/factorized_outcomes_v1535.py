from __future__ import annotations

"""Factorized leg-outcome engine v1.5.35.

This is a semantics-preserving acceleration of v1.5.29.  Structure outcomes are
assembled from cached unit-leg outcomes.  No candidate is removed and no
historical evidence semantics change.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .contracts_v1528 import StructureOutcomeEvidence, StructureOutcomePolicy
from .outcome_labeler_v1529 import (
    OptionQuoteKey,
    QuoteHistoryStore,
)

ENGINE_ID = "signalforge_factorized_structure_outcome_labeler_v1535"
ENGINE_VERSION = "1.5.35"


@dataclass(frozen=True)
class UnitLegOutcome:
    status: str
    entry_cashflow_unit: float | None
    exit_cashflow_unit: float | None
    exit_date: date | None
    exit_mode: str | None
    entry_price: float | None
    exit_price: float | None
    underlying_price_at_settlement: float | None = None


def _parse_expiration(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


def _intrinsic(option_type: str, strike: float, underlying_price: float) -> float:
    if option_type == "call":
        return max(underlying_price - strike, 0.0)
    if option_type == "put":
        return max(strike - underlying_price, 0.0)
    raise ValueError(f"Unsupported option_type={option_type!r}")


def _entry_price(side: str, obs: Any, policy: StructureOutcomePolicy):
    if side == "long":
        return getattr(obs, policy.entry_long_price)
    if side == "short":
        return getattr(obs, policy.entry_short_price)
    raise ValueError(side)


def _exit_price(side: str, obs: Any, policy: StructureOutcomePolicy):
    if side == "long":
        return getattr(obs, policy.exit_long_price)
    if side == "short":
        return getattr(obs, policy.exit_short_price)
    raise ValueError(side)


class FactorizedStructureOutcomeLabeler:
    engine_id = ENGINE_ID
    version = ENGINE_VERSION

    def __init__(self, store: QuoteHistoryStore):
        self.store = store
        self._entry_cache = {}
        self._target_exit_cache = {}
        self._expiration_cache = {}
        self.leg_cache_hits = 0
        self.leg_cache_misses = 0
        self.expiration_reuse_hits = 0

    def _entry_unit(self, key, side, entry_date, policy):
        cache_key = (
            key, side, entry_date,
            policy.entry_long_price, policy.entry_short_price,
            policy.contract_multiplier,
        )
        if cache_key in self._entry_cache:
            self.leg_cache_hits += 1
            return self._entry_cache[cache_key]

        obs = self.store.exact_quote(key, entry_date)
        if obs is None:
            value = ("missing_entry_quote", None, None)
        else:
            price = _entry_price(side, obs, policy)
            if price is None:
                value = ("missing_required_entry_side", None, None)
            else:
                magnitude = float(price) * policy.contract_multiplier
                cashflow = -magnitude if side == "long" else magnitude
                value = ("ok", cashflow, float(price))
        self._entry_cache[cache_key] = value
        self.leg_cache_misses += 1
        return value

    def _expiration_unit(self, key, side, expiration, policy):
        cache_key = (
            key, side, expiration,
            policy.future_quote_tolerance_calendar_days,
            policy.contract_multiplier,
        )
        if cache_key in self._expiration_cache:
            self.expiration_reuse_hits += 1
            self.leg_cache_hits += 1
            return self._expiration_cache[cache_key]

        latest = expiration + timedelta(
            days=policy.future_quote_tolerance_calendar_days
        )
        resolved = self.store.first_underlying_on_or_after(
            key.symbol, expiration, latest
        )
        if resolved is None:
            value = UnitLegOutcome(
                "missing_expiration_underlying",
                None, None, None, None, None, None,
            )
        else:
            exit_date, underlying = resolved
            price = _intrinsic(
                key.option_type, float(key.strike), float(underlying)
            )
            magnitude = price * policy.contract_multiplier
            cashflow = magnitude if side == "long" else -magnitude
            value = UnitLegOutcome(
                "evaluable",
                None,
                cashflow,
                exit_date,
                "expiration_intrinsic",
                None,
                price,
                float(underlying),
            )

        self._expiration_cache[cache_key] = value
        self.leg_cache_misses += 1
        return value

    def _target_exit_unit(self, key, side, target, expiration, policy):
        latest = min(
            expiration,
            target + timedelta(
                days=policy.future_quote_tolerance_calendar_days
            ),
        )
        cache_key = (
            key, side, target, latest,
            policy.exit_long_price, policy.exit_short_price,
            policy.contract_multiplier,
        )
        if cache_key in self._target_exit_cache:
            self.leg_cache_hits += 1
            return self._target_exit_cache[cache_key]

        obs = self.store.first_quote_on_or_after(key, target, latest)
        if obs is None:
            value = UnitLegOutcome(
                "missing_future_quote",
                None, None, None, None, None, None,
            )
        else:
            price = _exit_price(side, obs, policy)
            if price is None:
                value = UnitLegOutcome(
                    "missing_required_exit_side",
                    None, None, None, None, None, None,
                )
            else:
                magnitude = float(price) * policy.contract_multiplier
                cashflow = magnitude if side == "long" else -magnitude
                value = UnitLegOutcome(
                    "evaluable",
                    None,
                    cashflow,
                    obs.quote_date,
                    "target_quote",
                    None,
                    float(price),
                )
        self._target_exit_cache[cache_key] = value
        self.leg_cache_misses += 1
        return value

    def label(self, candidate: Any, policy: StructureOutcomePolicy):
        if policy.horizon_days <= 0:
            raise ValueError("horizon_days must be positive")

        entry_date = candidate.as_of.date()
        target_date = entry_date + timedelta(days=policy.horizon_days)
        legs = tuple(candidate.legs)
        if not legs:
            raise ValueError("candidate must contain at least one leg")

        entry_total = 0.0
        exit_total = 0.0
        evaluable_legs = 0
        exit_dates = []
        leg_evidence = []
        failure_reasons = []

        for leg_index, leg in enumerate(legs):
            expiration = _parse_expiration(leg.expiration)
            key = OptionQuoteKey(
                symbol=str(candidate.symbol).upper(),
                expiration=expiration,
                option_type=str(leg.option_type).lower(),
                strike=float(leg.strike),
            )

            entry_status, entry_unit_cashflow, entry_price = self._entry_unit(
                key, leg.side, entry_date, policy
            )

            row = {
                "leg_index": leg_index,
                "contract_id": leg.contract_id,
                "side": leg.side,
                "quantity": int(leg.quantity),
                "expiration": expiration.isoformat(),
                "strike": float(leg.strike),
                "option_type": leg.option_type,
                "entry_quote_date": entry_date.isoformat(),
                "entry_price": entry_price,
                "exit_mode": None,
                "exit_date": None,
                "exit_price": None,
                "status": None,
            }

            if entry_status != "ok":
                row["status"] = entry_status
                failure_reasons.append(f"leg_{leg_index}:{entry_status}")
                leg_evidence.append(row)
                continue

            entry_total += entry_unit_cashflow * int(leg.quantity)

            if expiration <= target_date:
                if policy.expiration_fallback != "intrinsic_value_from_underlying":
                    status = "unsupported_expiration_fallback"
                    row["status"] = status
                    failure_reasons.append(f"leg_{leg_index}:{status}")
                    leg_evidence.append(row)
                    continue
                unit = self._expiration_unit(
                    key, leg.side, expiration, policy
                )
            else:
                unit = self._target_exit_unit(
                    key, leg.side, target_date, expiration, policy
                )

            if unit.status != "evaluable":
                row["status"] = unit.status
                failure_reasons.append(
                    f"leg_{leg_index}:{unit.status}"
                )
                leg_evidence.append(row)
                continue

            exit_total += unit.exit_cashflow_unit * int(leg.quantity)
            evaluable_legs += 1
            exit_dates.append(unit.exit_date)
            row.update({
                "exit_mode": unit.exit_mode,
                "exit_date": unit.exit_date.isoformat(),
                "exit_price": unit.exit_price,
                "status": "evaluable",
            })
            if unit.underlying_price_at_settlement is not None:
                row["underlying_price_at_settlement"] = (
                    unit.underlying_price_at_settlement
                )
            leg_evidence.append(row)

        complete = evaluable_legs == len(legs)
        candidate_key = (
            f"{candidate.candidate_id}:{entry_date.isoformat()}:"
            f"{policy.horizon_days}d"
        )

        if not complete:
            return StructureOutcomeEvidence(
                candidate_key=candidate_key,
                symbol=candidate.symbol,
                family_id=candidate.family_id,
                entry_date=entry_date,
                horizon_days=policy.horizon_days,
                target_date=target_date,
                realized_exit_date=max(exit_dates) if exit_dates else None,
                outcome_status="explicitly_unlabeled",
                gross_entry_cashflow=None,
                gross_exit_cashflow=None,
                realized_pnl=None,
                return_on_debit=None,
                return_on_defined_risk=None,
                positive_outcome=None,
                label_coverage=evaluable_legs / len(legs),
                features={
                    "failure_reasons": tuple(failure_reasons),
                    "leg_evidence": tuple(leg_evidence),
                },
                provenance={
                    "engine_id": self.engine_id,
                    "engine_version": self.version,
                    "evaluation_only_future_data": True,
                    "decision_context_visibility": False,
                    "candidate_removed_if_unlabeled": False,
                    "factorized_leg_outcomes": True,
                },
            )

        pnl = entry_total + exit_total
        debit = -entry_total if entry_total < 0 else None
        return_on_debit = pnl / debit if debit and debit > 0 else None

        modes = {row["exit_mode"] for row in leg_evidence}
        if modes == {"target_quote"}:
            status = "labeled_quote_native"
        elif modes == {"expiration_intrinsic"}:
            status = "labeled_expiration_intrinsic"
        else:
            status = "labeled_mixed_quote_and_expiration"

        return StructureOutcomeEvidence(
            candidate_key=candidate_key,
            symbol=candidate.symbol,
            family_id=candidate.family_id,
            entry_date=entry_date,
            horizon_days=policy.horizon_days,
            target_date=target_date,
            realized_exit_date=max(exit_dates),
            outcome_status=status,
            gross_entry_cashflow=entry_total,
            gross_exit_cashflow=exit_total,
            realized_pnl=pnl,
            return_on_debit=return_on_debit,
            return_on_defined_risk=None,
            positive_outcome=pnl > 0.0,
            label_coverage=1.0,
            features={
                "leg_evidence": tuple(leg_evidence),
                "net_entry_debit": debit,
                "net_entry_credit": (
                    entry_total if entry_total > 0 else None
                ),
                "return_on_defined_risk_deferred": True,
            },
            provenance={
                "engine_id": self.engine_id,
                "engine_version": self.version,
                "evaluation_only_future_data": True,
                "decision_context_visibility": False,
                "candidate_removed_if_unlabeled": False,
                "factorized_leg_outcomes": True,
            },
        )

    def cache_stats(self):
        return {
            "entry_cache_size": len(self._entry_cache),
            "target_exit_cache_size": len(self._target_exit_cache),
            "expiration_cache_size": len(self._expiration_cache),
            "leg_cache_hits": self.leg_cache_hits,
            "leg_cache_misses": self.leg_cache_misses,
            "expiration_reuse_hits": self.expiration_reuse_hits,
        }
