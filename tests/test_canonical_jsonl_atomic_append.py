from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from signalforge.data.canonical_jsonl_atomic_append import (
    build_atomic_append_preflight,
    promote_from_preflight,
)


def write_jsonl(
    path: Path,
    rows: list[dict],
) -> bytes:
    content = "".join(
        json.dumps(
            row,
            sort_keys=True,
        )
        + "\n"
        for row in rows
    ).encode(
        "utf-8"
    )

    path.write_bytes(
        content
    )

    return content


def option_row(
    *,
    strike: float,
    right: str,
    option_symbol: str,
) -> dict:
    return {
        "underlying_symbol": "XRT",
        "quote_date": "2026-04-30",
        "expiration": "2026-05-15",
        "strike": strike,
        "right": right,
        "option_right": "",
        "option_symbol": option_symbol,
        "bid": 1.0,
        "ask": 1.2,
        "mid": 1.1,
    }


class CanonicalJsonlAtomicAppendTests(
    unittest.TestCase
):
    def test_atomic_append_and_idempotent_rerun(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(
                temp
            )

            canonical = (
                root
                / "canonical.jsonl"
            )

            delta = (
                root
                / "delta.jsonl"
            )

            original_bytes = write_jsonl(
                canonical,
                [
                    option_row(
                        strike=80.0,
                        right="call",
                        option_symbol="XRT-C-80",
                    ),
                    option_row(
                        strike=80.0,
                        right="put",
                        option_symbol="XRT-P-80",
                    ),
                ],
            )

            delta_bytes = write_jsonl(
                delta,
                [
                    option_row(
                        strike=81.0,
                        right="call",
                        option_symbol="XRT-C-81",
                    ),
                ],
            )

            preflight_dir = (
                root
                / "preflight"
            )

            preflight = (
                build_atomic_append_preflight(
                    canonical_jsonl=canonical,
                    append_delta_jsonl=delta,
                    output_dir=preflight_dir,
                )
            )

            self.assertTrue(
                preflight[
                    "is_ready"
                ]
            )

            self.assertEqual(
                preflight[
                    "readiness_state"
                ],
                "ready_to_promote",
            )

            promotion = promote_from_preflight(
                preflight_report=(
                    preflight[
                        "report_path"
                    ]
                ),
                output_dir=(
                    root
                    / "promotion"
                ),
            )

            self.assertTrue(
                promotion[
                    "is_ready"
                ]
            )

            self.assertEqual(
                promotion[
                    "promotion_action"
                ],
                "atomic_replace",
            )

            promoted_bytes = (
                canonical.read_bytes()
            )

            self.assertEqual(
                promoted_bytes,
                original_bytes
                + delta_bytes,
            )

            rerun = (
                build_atomic_append_preflight(
                    canonical_jsonl=canonical,
                    append_delta_jsonl=delta,
                    output_dir=(
                        root
                        / "rerun"
                    ),
                    allow_already_applied=True,
                )
            )

            self.assertTrue(
                rerun[
                    "is_ready"
                ]
            )

            self.assertEqual(
                rerun[
                    "readiness_state"
                ],
                "already_applied_ready",
            )

            no_op = promote_from_preflight(
                preflight_report=(
                    rerun[
                        "report_path"
                    ]
                ),
                output_dir=(
                    root
                    / "rerun_promotion"
                ),
            )

            self.assertTrue(
                no_op[
                    "is_ready"
                ]
            )

            self.assertEqual(
                no_op[
                    "promotion_action"
                ],
                "no_op_already_applied",
            )

    def test_partial_collision_is_rejected(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(
                temp
            )

            canonical = (
                root
                / "canonical.jsonl"
            )

            delta = (
                root
                / "delta.jsonl"
            )

            write_jsonl(
                canonical,
                [
                    option_row(
                        strike=80.0,
                        right="call",
                        option_symbol="XRT-C-80",
                    ),
                ],
            )

            write_jsonl(
                delta,
                [
                    option_row(
                        strike=80.0,
                        right="call",
                        option_symbol="XRT-C-80",
                    ),
                    option_row(
                        strike=81.0,
                        right="call",
                        option_symbol="XRT-C-81",
                    ),
                ],
            )

            report = (
                build_atomic_append_preflight(
                    canonical_jsonl=canonical,
                    append_delta_jsonl=delta,
                    output_dir=(
                        root
                        / "preflight"
                    ),
                    allow_already_applied=True,
                )
            )

            self.assertFalse(
                report[
                    "is_ready"
                ]
            )

            self.assertTrue(
                report[
                    "collision_state"
                ][
                    "partial_or_duplicate_collision"
                ]
            )

    def test_duplicate_delta_key_is_rejected(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(
                temp
            )

            canonical = (
                root
                / "canonical.jsonl"
            )

            delta = (
                root
                / "delta.jsonl"
            )

            write_jsonl(
                canonical,
                [
                    option_row(
                        strike=80.0,
                        right="call",
                        option_symbol="XRT-C-80",
                    ),
                ],
            )

            duplicate = option_row(
                strike=81.0,
                right="call",
                option_symbol="XRT-C-81",
            )

            write_jsonl(
                delta,
                [
                    duplicate,
                    dict(
                        duplicate
                    ),
                ],
            )

            report = (
                build_atomic_append_preflight(
                    canonical_jsonl=canonical,
                    append_delta_jsonl=delta,
                    output_dir=(
                        root
                        / "preflight"
                    ),
                )
            )

            self.assertFalse(
                report[
                    "is_ready"
                ]
            )

            self.assertEqual(
                report[
                    "append_delta"
                ][
                    "duplicate_key_count"
                ],
                1,
            )


if __name__ == "__main__":
    unittest.main()
