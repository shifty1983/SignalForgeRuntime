from __future__ import annotations

"""Lossless current option-chain adapter for fresh Construction.

This module normalizes physical source-field aliases into OptionContract.
It does not decide whether a contract is desirable, liquid, executable, or
appropriate for the current Opportunity.

No filtering is performed except rejecting rows that cannot identify a unique
option contract mechanically.
"""

from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from math import isfinite
from typing import Any, Iterable, Mapping, Sequence

from .contracts_v1522 import OptionContract


ADAPTER_ID = "signalforge_option_chain_adapter_v1523"
ADAPTER_VERSION = "1.5.23a"


ALIASES = {
    "symbol": (
        "symbol", "underlying_symbol", "underlying", "root_symbol",
        "ticker", "underlier", "underlier_symbol", "underlying_ticker",
    ),
    "quote_date": (
        "quote_date", "date", "trade_date", "as_of_date", "asof_date",
        "pricing_date", "snapshot_date", "observation_date",
    ),
    "expiration": (
        "expiration", "expiration_date", "expiry", "expiry_date",
        "expiration_dt", "expiry_dt", "exp_date",
    ),
    "strike": (
        "strike", "strike_price", "strike_px",
    ),
    "option_type": (
        "option_type", "put_call", "call_put", "right", "cp_flag",
        "contract_type", "putcall", "callput", "option_right",
        "option_side", "type",
    ),
    "contract_id": (
        "contract_id", "option_symbol", "contract_symbol", "occ_symbol",
        "osi_symbol", "instrument_id",
    ),
    "bid": ("bid", "bid_price"),
    "ask": ("ask", "ask_price"),
    "delta": ("delta",),
    "implied_volatility": (
        "implied_volatility", "iv", "implied_vol", "impl_volatility",
    ),
    "open_interest": ("open_interest", "oi"),
    "volume": ("volume", "trade_volume"),
    "dte": ("dte", "days_to_expiration", "days_to_expiry"),
}


class OptionChainAdapterError(ValueError):
    pass


@dataclass(frozen=True)
class OptionChainAdapterSummary:
    input_row_count: int
    output_contract_count: int
    rejected_row_count: int
    symbol_count: int
    expiration_count: int
    call_count: int
    put_count: int
    source_contract_id_count: int
    derived_contract_id_count: int
    bid_coverage: float
    ask_coverage: float
    delta_coverage: float
    implied_volatility_coverage: float
    open_interest_coverage: float
    volume_coverage: float
    dte_coverage: float
    filter_logic_used: bool
    liquidity_filter_used: bool
    dte_filter_used: bool
    opportunity_filter_used: bool
    expectancy_filter_used: bool


def _lookup(row: Mapping[str, Any], semantic: str) -> Any:
    lower = {str(k).lower(): v for k, v in row.items()}
    for alias in ALIASES[semantic]:
        if alias.lower() in lower:
            return lower[alias.lower()]
    return None


def _text(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s if s else None


def _float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if isfinite(x) else None


def _int(value: Any) -> int | None:
    x = _float(value)
    return None if x is None else int(x)


def _date_text(value: Any) -> str | None:
    s = _text(value)
    if s is None:
        return None
    # ISO date or datetime forms.
    candidate = s[:10]
    try:
        date.fromisoformat(candidate)
        return candidate
    except Exception:
        pass

    # Common compact source form.
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 8:
        candidate = f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
        try:
            date.fromisoformat(candidate)
            return candidate
        except Exception:
            return None
    return None


def _option_type(value: Any) -> str | None:
    s = _text(value)
    if s is None:
        return None
    low = s.lower()
    if low in {"c", "call", "calls"}:
        return "call"
    if low in {"p", "put", "puts"}:
        return "put"
    return None


def _derived_contract_id(
    symbol: str,
    expiration: str,
    option_type: str,
    strike: float,
) -> str:
    payload = f"{symbol}|{expiration}|{option_type}|{strike:.8f}"
    digest = sha256(payload.encode("utf-8")).hexdigest()[:20]
    return f"derived:{symbol}:{expiration}:{option_type}:{strike:.8f}:{digest}"


def iter_payload_rows(payload: Any) -> Iterable[Mapping[str, Any]]:
    """Yield physical contract rows from common option-chain container shapes."""
    if payload is None:
        return

    # pandas-like object, without importing pandas.
    to_dict = getattr(payload, "to_dict", None)
    if callable(to_dict):
        try:
            records = to_dict("records")
        except Exception:
            records = None
        if isinstance(records, Sequence):
            for row in records:
                if isinstance(row, Mapping):
                    yield row
            return

    if isinstance(payload, Mapping):
        # A single contract row.
        if (
            _lookup(payload, "expiration") is not None
            and _lookup(payload, "strike") is not None
            and _lookup(payload, "option_type") is not None
        ):
            yield payload
            return

        # Common wrappers.
        for key in (
            "contracts", "rows", "option_chain", "chain", "data",
            "options", "records",
        ):
            child = payload.get(key)
            if isinstance(child, Sequence) and not isinstance(child, (str, bytes)):
                for row in child:
                    if isinstance(row, Mapping):
                        yield row
                return

        # contract-id -> row map.
        mapping_rows = [v for v in payload.values() if isinstance(v, Mapping)]
        if mapping_rows and len(mapping_rows) == len(payload):
            for row in mapping_rows:
                yield row
            return

        raise OptionChainAdapterError(
            "Mapping payload does not expose a recognized contract-row container."
        )

    if isinstance(payload, Sequence) and not isinstance(payload, (str, bytes)):
        for row in payload:
            if not isinstance(row, Mapping):
                raise OptionChainAdapterError(
                    f"Sequence contains non-mapping row: {type(row).__name__}"
                )
            yield row
        return

    raise OptionChainAdapterError(
        f"Unsupported option-chain payload type: {type(payload).__name__}"
    )


def adapt_option_chain(
    payload: Any,
    *,
    expected_symbol: str | None = None,
    expected_quote_date: str | None = None,
    fail_on_rejected_row: bool = True,
) -> tuple[tuple[OptionContract, ...], OptionChainAdapterSummary]:
    rows = list(iter_payload_rows(payload))
    contracts = []
    rejected = []
    seen_ids = set()
    source_id_count = 0
    derived_id_count = 0

    normalized_expected_symbol = (
        expected_symbol.strip().upper() if expected_symbol else None
    )

    for index, row in enumerate(rows):
        symbol_raw = _text(_lookup(row, "symbol"))
        expiration = _date_text(_lookup(row, "expiration"))
        strike = _float(_lookup(row, "strike"))
        option_type = _option_type(_lookup(row, "option_type"))
        quote_date = _date_text(_lookup(row, "quote_date"))

        symbol = (
            symbol_raw.upper()
            if symbol_raw
            else normalized_expected_symbol
        )

        reasons = []
        if not symbol:
            reasons.append("missing_symbol")
        if normalized_expected_symbol and symbol != normalized_expected_symbol:
            reasons.append("symbol_mismatch")
        if not expiration:
            reasons.append("missing_or_invalid_expiration")
        if strike is None:
            reasons.append("missing_or_invalid_strike")
        if option_type is None:
            reasons.append("missing_or_invalid_option_type")
        if expected_quote_date and quote_date and quote_date != expected_quote_date:
            reasons.append("quote_date_mismatch")

        if reasons:
            rejected.append({"row_index": index, "reasons": reasons})
            continue

        contract_id_raw = _text(_lookup(row, "contract_id"))
        if contract_id_raw:
            contract_id = contract_id_raw
            source_id_count += 1
        else:
            contract_id = _derived_contract_id(
                symbol, expiration, option_type, strike
            )
            derived_id_count += 1

        if contract_id in seen_ids:
            raise OptionChainAdapterError(
                f"Duplicate normalized contract_id={contract_id!r}"
            )
        seen_ids.add(contract_id)

        contracts.append(
            OptionContract(
                symbol=symbol,
                expiration=expiration,
                strike=strike,
                option_type=option_type,
                contract_id=contract_id,
                bid=_float(_lookup(row, "bid")),
                ask=_float(_lookup(row, "ask")),
                delta=_float(_lookup(row, "delta")),
                implied_volatility=_float(_lookup(row, "implied_volatility")),
                open_interest=_float(_lookup(row, "open_interest")),
                volume=_float(_lookup(row, "volume")),
                dte=_int(_lookup(row, "dte")),
                raw=dict(row),
            )
        )

    if rejected and fail_on_rejected_row:
        raise OptionChainAdapterError(
            f"Rejected {len(rejected)}/{len(rows)} physical rows; "
            f"sample={rejected[:10]}"
        )

    n = len(contracts)
    coverage = lambda attr: (
        sum(getattr(c, attr) is not None for c in contracts) / n
        if n else 0.0
    )

    summary = OptionChainAdapterSummary(
        input_row_count=len(rows),
        output_contract_count=n,
        rejected_row_count=len(rejected),
        symbol_count=len({c.symbol for c in contracts}),
        expiration_count=len({c.expiration for c in contracts}),
        call_count=sum(c.option_type == "call" for c in contracts),
        put_count=sum(c.option_type == "put" for c in contracts),
        source_contract_id_count=source_id_count,
        derived_contract_id_count=derived_id_count,
        bid_coverage=coverage("bid"),
        ask_coverage=coverage("ask"),
        delta_coverage=coverage("delta"),
        implied_volatility_coverage=coverage("implied_volatility"),
        open_interest_coverage=coverage("open_interest"),
        volume_coverage=coverage("volume"),
        dte_coverage=coverage("dte"),
        filter_logic_used=False,
        liquidity_filter_used=False,
        dte_filter_used=False,
        opportunity_filter_used=False,
        expectancy_filter_used=False,
    )
    return tuple(contracts), summary
