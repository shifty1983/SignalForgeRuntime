from __future__ import annotations

import unittest

from signalforge.data.canonical_option_quote_identity import (
    normalize_option_right,
    normalize_option_strike,
    option_quote_key,
    option_quote_key_from_parts,
)


class CanonicalOptionQuoteIdentityTests(
    unittest.TestCase
):
    def test_strike_normalization(self) -> None:
        values = (
            81,
            81.0,
            "81",
            "81.0",
            "81.000",
        )

        self.assertEqual(
            {
                normalize_option_strike(
                    value
                )
                for value in values
            },
            {
                "81"
            },
        )

        self.assertEqual(
            normalize_option_strike(
                "81.5000"
            ),
            "81.5",
        )

        self.assertEqual(
            normalize_option_strike(
                100
            ),
            "100",
        )

    def test_right_normalization(self) -> None:
        for value in (
            "c",
            "C",
            "call",
            "CALL",
            "OptionRight.Call",
        ):
            self.assertEqual(
                normalize_option_right(
                    value
                ),
                "call",
            )

        for value in (
            "p",
            "P",
            "put",
            "PUT",
            "OptionRight.Put",
        ):
            self.assertEqual(
                normalize_option_right(
                    value
                ),
                "put",
            )

    def test_alias_fields(self) -> None:
        row = {
            "symbol": "xrt",
            "date": "2026-04-30T00:00:00",
            "expiry": "2026-05-15T00:00:00",
            "strike": 81.0,
            "right": "C",
        }

        self.assertEqual(
            option_quote_key(
                row
            ),
            (
                "XRT|2026-04-30|"
                "2026-05-15|81|call"
            ),
        )

    def test_parts_and_row_key_match(self) -> None:
        row = {
            "underlying_symbol": "XRT",
            "quote_date": "2026-04-30",
            "expiration": "2026-05-15",
            "strike": 81.0,
            "option_right": "call",
        }

        self.assertEqual(
            option_quote_key(
                row
            ),
            option_quote_key_from_parts(
                "XRT",
                "2026-04-30",
                "2026-05-15",
                81.0,
                "call",
            ),
        )

    def test_call_and_put_are_distinct(self) -> None:
        call_key = option_quote_key_from_parts(
            "XRT",
            "2026-04-30",
            "2026-05-15",
            81.0,
            "call",
        )

        put_key = option_quote_key_from_parts(
            "XRT",
            "2026-04-30",
            "2026-05-15",
            81.0,
            "put",
        )

        self.assertNotEqual(
            call_key,
            put_key,
        )


if __name__ == "__main__":
    unittest.main()
