"""Canonical option-quote identity contract.

The canonical key is:

    underlying | quote_date | expiration | normalized_strike | right
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence


UNDERLYING_FIELDS = (
    "underlying_symbol",
    "underlying",
    "symbol",
    "asset_symbol",
    "ticker",
)

QUOTE_DATE_FIELDS = (
    "quote_date",
    "date",
    "decision_date",
    "as_of_date",
    "asof_date",
    "trade_date",
)

EXPIRATION_FIELDS = (
    "expiration",
    "expiration_date",
    "expiry",
    "expiry_date",
)

STRIKE_FIELDS = (
    "strike",
    "strike_price",
    "option_strike",
    "required_strike",
    "selected_strike",
)

RIGHT_FIELDS = (
    "option_right",
    "right",
    "put_call",
    "call_put",
    "option_type",
    "required_option_right",
    "selected_option_right",
)


def first_present(
    row: Mapping[str, Any],
    fields: Sequence[str],
) -> Any:
    for field in fields:
        value = row.get(field)

        if value is None:
            continue

        if isinstance(value, str):
            value = value.strip()

            if not value:
                continue

        return value

    return ""


def normalize_option_right(
    value: Any,
) -> str:
    text = str(
        value or ""
    ).strip().lower()

    if (
        text in {
            "c",
            "call",
            "optionright.call",
        }
        or text.endswith(".call")
    ):
        return "call"

    if (
        text in {
            "p",
            "put",
            "optionright.put",
        }
        or text.endswith(".put")
    ):
        return "put"

    return text


def normalize_option_strike(
    value: Any,
) -> str:
    text = str(
        value or ""
    ).strip()

    if not text:
        return ""

    try:
        decimal_value = Decimal(
            text
        )

    except (
        InvalidOperation,
        ValueError,
    ):
        return text

    if not decimal_value.is_finite():
        return text

    if decimal_value.is_zero():
        return "0"

    rendered = format(
        decimal_value.normalize(),
        "f",
    )

    if "." in rendered:
        rendered = rendered.rstrip(
            "0"
        ).rstrip(
            "."
        )

    return rendered


def option_quote_key_from_parts(
    symbol: Any,
    quote_date: Any,
    expiration: Any,
    strike: Any,
    right: Any,
) -> str:
    return "|".join([
        str(
            symbol or ""
        ).strip().upper(),
        str(
            quote_date or ""
        ).strip()[:10],
        str(
            expiration or ""
        ).strip()[:10],
        normalize_option_strike(
            strike
        ),
        normalize_option_right(
            right
        ),
    ])


def option_quote_key(
    row: Mapping[str, Any],
) -> str:
    return option_quote_key_from_parts(
        first_present(
            row,
            UNDERLYING_FIELDS,
        ),
        first_present(
            row,
            QUOTE_DATE_FIELDS,
        ),
        first_present(
            row,
            EXPIRATION_FIELDS,
        ),
        first_present(
            row,
            STRIKE_FIELDS,
        ),
        first_present(
            row,
            RIGHT_FIELDS,
        ),
    )


def option_quote_key_is_complete(
    value: str,
) -> bool:
    parts = str(
        value or ""
    ).split("|")

    return (
        len(parts) == 5
        and all(
            part.strip()
            for part in parts
        )
    )


__all__ = [
    "EXPIRATION_FIELDS",
    "QUOTE_DATE_FIELDS",
    "RIGHT_FIELDS",
    "STRIKE_FIELDS",
    "UNDERLYING_FIELDS",
    "first_present",
    "normalize_option_right",
    "normalize_option_strike",
    "option_quote_key",
    "option_quote_key_from_parts",
    "option_quote_key_is_complete",
]
