from __future__ import annotations

"""Chronology-safe historical structure outcome labeling.

Future quotes are evaluation evidence only. This engine does not participate in
decision-time State, Forecast, Opportunity, Construction, Execution, or Portfolio
logic.

The labeler preserves incomplete outcomes explicitly instead of dropping them.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping, Protocol, Sequence

from .contracts_v1528 import StructureOutcomeEvidence, StructureOutcomePolicy


ENGINE_ID = "signalforge_structure_outcome_labeler_v1529"
ENGINE_VERSION = "1.5.29"


@dataclass(frozen=True, order=True)
class OptionQuoteKey:
    symbol: str
    expiration: date
    option_type: str
    strike: float


@dataclass(frozen=True)
class OptionQuoteObservation:
    quote_date: date
    bid: float | None = None
    ask: float | None = None
    underlying_price: float | None = None


class QuoteHistoryStore(Protocol):
    def exact_quote(
        self,
        key: OptionQuoteKey,
        quote_date: date,
    ) -> OptionQuoteObservation | None:
        ...

    def first_quote_on_or_after(
        self,
        key: OptionQuoteKey,
        target_date: date,
        latest_date: date,
    ) -> OptionQuoteObservation | None:
        ...

    def first_underlying_on_or_after(
        self,
        symbol: str,
        target_date: date,
        latest_date: date,
    ) -> tuple[date, float] | None:
        ...


class InMemoryQuoteHistoryStore:
    def __init__(
        self,
        observations: Mapping[OptionQuoteKey, Sequence[OptionQuoteObservation]],
        underlying: Mapping[tuple[str, date], float] | None = None,
    ):
        self._quotes: dict[OptionQuoteKey, tuple[OptionQuoteObservation, ...]] = {}
        self._quote_by_date: dict[tuple[OptionQuoteKey, date], OptionQuoteObservation] = {}

        for key, values in observations.items():
            ordered = tuple(sorted(values, key=lambda x: x.quote_date))
            self._quotes[key] = ordered
            for obs in ordered:
                self._quote_by_date[(key, obs.quote_date)] = obs

        self._underlying: dict[str, tuple[tuple[date, float], ...]] = {}
        grouped: dict[str, list[tuple[date, float]]] = {}
        for (symbol, d), value in (underlying or {}).items():
            grouped.setdefault(symbol.upper(), []).append((d, float(value)))
        for symbol, values in grouped.items():
            self._underlying[symbol] = tuple(sorted(values))

    def exact_quote(
        self,
        key: OptionQuoteKey,
        quote_date: date,
    ) -> OptionQuoteObservation | None:
        return self._quote_by_date.get((key, quote_date))

    def first_quote_on_or_after(
        self,
        key: OptionQuoteKey,
        target_date: date,
        latest_date: date,
    ) -> OptionQuoteObservation | None:
        for obs in self._quotes.get(key, ()):
            if obs.quote_date < target_date:
                continue
            if obs.quote_date > latest_date:
                break
            return obs
        return None

    def first_underlying_on_or_after(
        self,
        symbol: str,
        target_date: date,
        latest_date: date,
    ) -> tuple[date, float] | None:
        for d, value in self._underlying.get(symbol.upper(), ()):
            if d < target_date:
                continue
            if d > latest_date:
                break
            return d, value
        return None


def _parse_expiration(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


def _intrinsic(option_type: str, strike: float, underlying_price: float) -> float:
    if option_type == "call":
        return max(underlying_price - strike, 0.0)
    if option_type == "put":
        return max(strike - underlying_price, 0.0)
    raise ValueError(f"Unsupported option_type={option_type!r}")


def _entry_price(side: str, obs: OptionQuoteObservation, policy: StructureOutcomePolicy):
    if side == "long":
        return getattr(obs, policy.entry_long_price)
    if side == "short":
        return getattr(obs, policy.entry_short_price)
    raise ValueError(f"Unsupported side={side!r}")


def _exit_price(side: str, obs: OptionQuoteObservation, policy: StructureOutcomePolicy):
    if side == "long":
        return getattr(obs, policy.exit_long_price)
    if side == "short":
        return getattr(obs, policy.exit_short_price)
    raise ValueError(f"Unsupported side={side!r}")


def _entry_cashflow(side: str, price: float, quantity: int, multiplier: float) -> float:
    magnitude = float(price) * int(quantity) * multiplier
    return -magnitude if side == "long" else magnitude


def _exit_cashflow(side: str, price: float, quantity: int, multiplier: float) -> float:
    magnitude = float(price) * int(quantity) * multiplier
    return magnitude if side == "long" else -magnitude


class ChronologySafeStructureOutcomeLabeler:
    engine_id = ENGINE_ID
    version = ENGINE_VERSION

    def __init__(self, store: QuoteHistoryStore):
        self._store = store

    def label(
        self,
        candidate: Any,
        policy: StructureOutcomePolicy,
    ) -> StructureOutcomeEvidence:
        if policy.horizon_days <= 0:
            raise ValueError("horizon_days must be positive")
        if policy.future_quote_tolerance_calendar_days < 0:
            raise ValueError("future quote tolerance must be nonnegative")

        entry_date = candidate.as_of.date()
        target_date = entry_date + timedelta(days=policy.horizon_days)
        legs = tuple(candidate.legs)
        if not legs:
            raise ValueError("candidate must contain at least one leg")

        entry_total = 0.0
        exit_total = 0.0
        evaluable_legs = 0
        leg_evidence = []
        exit_dates = []
        failure_reasons = []

        for leg_index, leg in enumerate(legs):
            expiration = _parse_expiration(leg.expiration)
            key = OptionQuoteKey(
                symbol=str(candidate.symbol).upper(),
                expiration=expiration,
                option_type=str(leg.option_type).lower(),
                strike=float(leg.strike),
            )

            entry_obs = self._store.exact_quote(key, entry_date)
            entry_price = (
                _entry_price(leg.side, entry_obs, policy)
                if entry_obs is not None
                else None
            )

            leg_row = {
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

            if entry_obs is None:
                leg_row["status"] = "missing_entry_quote"
                failure_reasons.append(f"leg_{leg_index}:missing_entry_quote")
                leg_evidence.append(leg_row)
                continue

            if entry_price is None:
                leg_row["status"] = "missing_required_entry_side"
                failure_reasons.append(f"leg_{leg_index}:missing_required_entry_side")
                leg_evidence.append(leg_row)
                continue

            entry_total += _entry_cashflow(
                leg.side,
                entry_price,
                leg.quantity,
                policy.contract_multiplier,
            )

            exit_price = None
            exit_date = None
            exit_mode = None

            # At or beyond expiration, settlement is intrinsic rather than a
            # post-expiration option quote.
            if expiration <= target_date:
                if policy.expiration_fallback != "intrinsic_value_from_underlying":
                    leg_row["status"] = "unsupported_expiration_fallback"
                    failure_reasons.append(
                        f"leg_{leg_index}:unsupported_expiration_fallback"
                    )
                    leg_evidence.append(leg_row)
                    continue

                latest_underlying = expiration + timedelta(
                    days=policy.future_quote_tolerance_calendar_days
                )
                resolved = self._store.first_underlying_on_or_after(
                    candidate.symbol,
                    expiration,
                    latest_underlying,
                )
                if resolved is None:
                    leg_row["status"] = "missing_expiration_underlying"
                    failure_reasons.append(
                        f"leg_{leg_index}:missing_expiration_underlying"
                    )
                    leg_evidence.append(leg_row)
                    continue

                exit_date, underlying_price = resolved
                exit_price = _intrinsic(
                    leg.option_type,
                    float(leg.strike),
                    underlying_price,
                )
                exit_mode = "expiration_intrinsic"
                leg_row["underlying_price_at_settlement"] = underlying_price
            else:
                latest_quote_date = min(
                    expiration,
                    target_date + timedelta(
                        days=policy.future_quote_tolerance_calendar_days
                    ),
                )
                exit_obs = self._store.first_quote_on_or_after(
                    key,
                    target_date,
                    latest_quote_date,
                )
                if exit_obs is None:
                    leg_row["status"] = "missing_future_quote"
                    failure_reasons.append(f"leg_{leg_index}:missing_future_quote")
                    leg_evidence.append(leg_row)
                    continue

                exit_price = _exit_price(leg.side, exit_obs, policy)
                exit_date = exit_obs.quote_date
                exit_mode = "target_quote"
                if exit_price is None:
                    leg_row["status"] = "missing_required_exit_side"
                    failure_reasons.append(
                        f"leg_{leg_index}:missing_required_exit_side"
                    )
                    leg_evidence.append(leg_row)
                    continue

            exit_total += _exit_cashflow(
                leg.side,
                exit_price,
                leg.quantity,
                policy.contract_multiplier,
            )
            evaluable_legs += 1
            exit_dates.append(exit_date)
            leg_row.update({
                "exit_mode": exit_mode,
                "exit_date": exit_date.isoformat(),
                "exit_price": exit_price,
                "status": "evaluable",
            })
            leg_evidence.append(leg_row)

        complete = evaluable_legs == len(legs)
        label_coverage = evaluable_legs / len(legs)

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
                label_coverage=label_coverage,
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
                },
            )

        pnl = entry_total + exit_total
        debit = -entry_total if entry_total < 0 else None
        return_on_debit = pnl / debit if debit and debit > 0 else None

        exit_modes = {row["exit_mode"] for row in leg_evidence}
        if exit_modes == {"target_quote"}:
            outcome_status = "labeled_quote_native"
        elif exit_modes == {"expiration_intrinsic"}:
            outcome_status = "labeled_expiration_intrinsic"
        else:
            outcome_status = "labeled_mixed_quote_and_expiration"

        return StructureOutcomeEvidence(
            candidate_key=candidate_key,
            symbol=candidate.symbol,
            family_id=candidate.family_id,
            entry_date=entry_date,
            horizon_days=policy.horizon_days,
            target_date=target_date,
            realized_exit_date=max(exit_dates),
            outcome_status=outcome_status,
            gross_entry_cashflow=entry_total,
            gross_exit_cashflow=exit_total,
            realized_pnl=pnl,
            return_on_debit=return_on_debit,
            # Max-risk normalization is intentionally deferred to a dedicated
            # payoff-risk engine, especially for calendars/diagonals.
            return_on_defined_risk=None,
            positive_outcome=pnl > 0.0,
            label_coverage=1.0,
            features={
                "leg_evidence": tuple(leg_evidence),
                "net_entry_debit": debit,
                "net_entry_credit": entry_total if entry_total > 0 else None,
                "return_on_defined_risk_deferred": True,
            },
            provenance={
                "engine_id": self.engine_id,
                "engine_version": self.version,
                "evaluation_only_future_data": True,
                "decision_context_visibility": False,
                "candidate_removed_if_unlabeled": False,
            },
        )
