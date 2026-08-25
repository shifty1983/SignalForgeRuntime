from __future__ import annotations

"""Direct historical sufficient-stat outcome kernel v1.5.38.

Exact evaluation semantics of v1.5.29/v1.5.35, but returns only the primitive
fields consumed by the streaming Expectancy accumulator.  It deliberately does
not allocate StructureOutcomeEvidence or per-leg evidence/provenance objects.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Mapping

from .outcome_labeler_v1529 import OptionQuoteKey

ENGINE_ID = "signalforge_direct_historical_sufficient_stats_outcome_kernel_v1538"
ENGINE_VERSION = "1.5.38"


@dataclass(frozen=True, slots=True)
class UnitResolution:
    entry_ok: bool
    exit_ok: bool
    entry_cashflow: float | None
    exit_cashflow: float | None
    exit_date: date | None


def _expiration(value: Any) -> date:
    return date.fromisoformat(str(value)[:10])


def _intrinsic(option_type: str, strike: float, underlying: float) -> float:
    if option_type == "call":
        return max(underlying - strike, 0.0)
    if option_type == "put":
        return max(strike - underlying, 0.0)
    raise ValueError(option_type)


class DirectHistoricalSufficientStatsOutcomeKernel:
    engine_id = ENGINE_ID
    version = ENGINE_VERSION

    def __init__(self, store):
        self.store = store
        self._entry = {}
        self._target_exit = {}
        self._expiration = {}
        self.cache_hits = 0
        self.cache_misses = 0

    def _entry_unit(self, key, side, entry_date, policy):
        ck=(key,side,entry_date,policy.entry_long_price,policy.entry_short_price,
            policy.contract_multiplier)
        cached=self._entry.get(ck)
        if cached is not None:
            self.cache_hits+=1
            return cached
        obs=self.store.exact_quote(key,entry_date)
        if obs is None:
            value=(False,None)
        else:
            field=policy.entry_long_price if side=="long" else policy.entry_short_price
            price=getattr(obs,field)
            if price is None:
                value=(False,None)
            else:
                magnitude=float(price)*policy.contract_multiplier
                value=(True,-magnitude if side=="long" else magnitude)
        self._entry[ck]=value
        self.cache_misses+=1
        return value

    def _expiration_unit(self,key,side,expiration,policy):
        ck=(key,side,expiration,policy.future_quote_tolerance_calendar_days,
            policy.contract_multiplier)
        cached=self._expiration.get(ck)
        if cached is not None:
            self.cache_hits+=1
            return cached
        latest=expiration+timedelta(days=policy.future_quote_tolerance_calendar_days)
        resolved=self.store.first_underlying_on_or_after(key.symbol,expiration,latest)
        if resolved is None:
            value=(False,None,None)
        else:
            exit_date,underlying=resolved
            px=_intrinsic(key.option_type,float(key.strike),float(underlying))
            magnitude=px*policy.contract_multiplier
            value=(True,magnitude if side=="long" else -magnitude,exit_date)
        self._expiration[ck]=value
        self.cache_misses+=1
        return value

    def _target_unit(self,key,side,target,expiration,policy):
        latest=min(
            expiration,
            target+timedelta(days=policy.future_quote_tolerance_calendar_days),
        )
        ck=(key,side,target,latest,policy.exit_long_price,policy.exit_short_price,
            policy.contract_multiplier)
        cached=self._target_exit.get(ck)
        if cached is not None:
            self.cache_hits+=1
            return cached
        obs=self.store.first_quote_on_or_after(key,target,latest)
        if obs is None:
            value=(False,None,None)
        else:
            field=policy.exit_long_price if side=="long" else policy.exit_short_price
            price=getattr(obs,field)
            if price is None:
                value=(False,None,None)
            else:
                magnitude=float(price)*policy.contract_multiplier
                value=(True,magnitude if side=="long" else -magnitude,obs.quote_date)
        self._target_exit[ck]=value
        self.cache_misses+=1
        return value

    def evaluate(self,candidate,policy):
        entry_date=candidate.as_of.date()
        target=entry_date+timedelta(days=policy.horizon_days)
        entry_total=0.0
        exit_total=0.0
        exit_dates=[]
        complete=True

        for leg in candidate.legs:
            expiration=_expiration(leg.expiration)
            key=OptionQuoteKey(
                str(candidate.symbol).upper(),
                expiration,
                str(leg.option_type).lower(),
                float(leg.strike),
            )
            entry_ok,entry_cf=self._entry_unit(
                key,leg.side,entry_date,policy
            )
            if not entry_ok:
                complete=False
            else:
                entry_total+=entry_cf*int(leg.quantity)

            if expiration <= target:
                if policy.expiration_fallback!="intrinsic_value_from_underlying":
                    exit_ok=False; exit_cf=None; exit_date=None
                else:
                    exit_ok,exit_cf,exit_date=self._expiration_unit(
                        key,leg.side,expiration,policy
                    )
            else:
                exit_ok,exit_cf,exit_date=self._target_unit(
                    key,leg.side,target,expiration,policy
                )

            if not exit_ok:
                complete=False
            else:
                exit_total+=exit_cf*int(leg.quantity)
                exit_dates.append(exit_date)

        if not complete:
            return {
                "target_date":target.isoformat(),
                "realized_exit_date":max(exit_dates).isoformat() if exit_dates else None,
                "realized_pnl":None,
                "return_on_debit":None,
                "positive_outcome":None,
            }

        pnl=entry_total+exit_total
        debit=-entry_total if entry_total<0 else None
        return {
            "target_date":target.isoformat(),
            "realized_exit_date":max(exit_dates).isoformat(),
            "realized_pnl":pnl,
            "return_on_debit":pnl/debit if debit and debit>0 else None,
            "positive_outcome":pnl>0.0,
        }

    def cache_stats(self):
        return {
            "entry_cache_size":len(self._entry),
            "target_exit_cache_size":len(self._target_exit),
            "expiration_cache_size":len(self._expiration),
            "cache_hits":self.cache_hits,
            "cache_misses":self.cache_misses,
        }
